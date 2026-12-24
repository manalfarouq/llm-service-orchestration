"""Browser parity checks against existing Streamlit contract fixtures, with all API calls intercepted."""
import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.frontend.test_ui import FakeBackend, MONTHLY, ROUTES


def session(browser, base, viewport=None, theme="dark", fixed_time=False):
    backend = FakeBackend()
    context = browser.new_context(viewport=viewport or {"width": 1280, "height": 860}, locale="fr-FR", timezone_id="UTC")
    context.add_init_script(f"if (!localStorage.getItem('smartretail.theme')) localStorage.setItem('smartretail.theme', '{theme}')")
    page = context.new_page()
    if fixed_time:
        page.clock.set_fixed_time("2026-10-31T12:00:00Z")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def intercept(route):
        url = urlsplit(route.request.url)
        if url.path == "/api/config":
            return route.fulfill(json={"directRead": True})
        _, _, service, path = url.path.split("/", 3)
        service = "orch" if service == "orchestrator" else service
        request = httpx.Request(route.request.method, f"http://{service}/{path}?{url.query}",
                                content=route.request.post_data or "")
        try:
            response = backend(request)
        except httpx.TransportError:
            return route.fulfill(status=504, json={"detail": "Délai dépassé."})
        route.fulfill(status=response.status_code, json=response.json())

    page.route("**/api/**", intercept)
    page.goto(base, wait_until="networkidle")
    return context, page, backend, errors


def run(browser, base):
    for scenario in ("conflict", "http409", "timeout", "mismatch", "refused", "changed", "mock"):
        context, page, backend, errors = session(browser, base)
        mode = ROUTES["orch", "/health"]
        mode["mock_services"] = scenario == "mock"
        page.get_by_role("button", name="Produits à retirer").click()
        approving = scenario != "refused"
        choose = "Valider" if approving else "Refuser"
        page.get_by_role("button", name=choose, exact=True).click()
        page.get_by_label("Votre code d’accès").fill("Recette")
        if scenario == "changed":
            mode["mock_services"] = True
        if scenario in ("http409", "timeout"):
            backend.decision_fault = scenario
        if scenario == "conflict":
            backend.decision = {"status": "failed", "catalog_status": 409}
        if scenario in ("refused", "mismatch"):
            backend.decision = {"status": "refused" if not approving else "executed", "result": {"decision_id": 7}}
            ROUTES["catalog", "/decisions/7"]["decision_status"] = "refused"
        page.get_by_role("button", name="Confirmer la validation" if approving else "Confirmer le refus").click()
        if scenario == "changed":
            expect(page.get_by_text(re.compile("mode a changé"))).to_be_visible()
            assert len(backend.sent("orch", "POST")) == 1  # Chat only.
        else:
            outcome = {"timeout": "uncertain", "mismatch": "uncertain", "refused": "verified",
                       "mock": "simulated"}.get(scenario, "conflict")
            expect(page.locator(f'[data-outcome="{outcome}"]')).to_be_visible()
            if outcome == "conflict":
                page.goto(base + "/decisions", wait_until="networkidle")
                expect(page.locator('[data-outcome="conflict"]')).to_be_visible()
                expect(page.get_by_role("button", name="Valider", exact=True)).to_have_count(0)
            if scenario == "timeout":
                backend.pending = []
                page.get_by_role("button", name="Vérifier l’état").click()
                expect(page.get_by_text(re.compile("absente de la file"))).to_be_visible()
        assert not errors, errors
        context.close()
        mode["mock_services"] = False
        ROUTES["catalog", "/decisions/7"]["decision_status"] = "approved"

    for status in ("ok", "partial", "stopped", "error"):
        context, page, backend, errors = session(browser, base)
        backend.chat = {**backend.chat, "status": status, "warnings": []}
        page.get_by_role("button", name="Ventes et marge").click()
        expect(page.locator(".chat-trace")).to_be_visible()
        assert page.locator(".chat-trace").evaluate("e => e.open") == (status != "ok")
        assert not errors, errors
        context.close()

    context, page, backend, errors = session(browser, base)
    original = MONTHLY["items"]
    try:
        MONTHLY["items"] = [{**original[0], "gross_margin": 0}]
        backend.down.add("inventory")
        page.goto(base + "/dashboard")
        page.get_by_role("button", name="Marge brute").click()
        expect(page.get_by_role("img", name=re.compile("Marge brute par mois"))).to_be_visible()
        expect(page.locator(".db-warning").first).to_be_visible()
        MONTHLY["items"] = []
        page.get_by_role("button", name="Actualiser").click()
        expect(page.get_by_text(re.compile("Aucune vente sur les 12"))).to_be_visible()
        ROUTES["orch", "/health"]["mock_services"] = True
        before = len(backend.sent("sales"))
        page.get_by_role("button", name="Actualiser").click()
        expect(page.get_by_text(re.compile("Mode simulé"))).to_be_visible()
        assert len(backend.sent("sales")) == before
        page.set_viewport_size({"width": 375, "height": 812})
        page.get_by_role("button", name="Ouvrir la navigation").click()
        page.get_by_role("button", name="Mode clair").click()
        page.get_by_role("link", name="Monitoring").click()
        page.get_by_role("button", name="Vue graphique").click()
        page.get_by_role("button", name="Vue en liste").click()
        expect(page.get_by_role("button", name="PostgreSQL")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors
    finally:
        MONTHLY["items"] = original
        ROUTES["orch", "/health"]["mock_services"] = False
        context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:5173")
    parser.add_argument("--chrome", help="Path to an installed Chromium executable")
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chrome)
        try:
            run(browser, args.url.rstrip("/"))
            print("Parcours navigateur validés.")
        finally:
            browser.close()
