"""Recette clavier, navigation et inspection sur les six configurations Chromium."""
import argparse

from browser import session
from playwright.sync_api import expect, sync_playwright


def check(browser, base, width, height, theme):
    context, page, _, errors = session(browser, base, dict(width=width, height=height), theme)
    try:
        def open_nav():
            if width <= 800:
                page.get_by_role("button", name="Ouvrir la navigation").click()

        def navigate(label):
            open_nav()
            page.get_by_role("navigation").get_by_role("link", name=label).click()

        if width <= 800:
            open_nav()
            expect(page.get_by_role("button", name="Fermer le menu")).to_be_focused()
            page.keyboard.press("Escape")
            expect(page.get_by_role("button", name="Ouvrir la navigation")).to_be_focused()
        else:
            page.get_by_title("Réduire la navigation").click()
            page.get_by_title("Étendre la navigation").click()
        open_nav()
        page.get_by_role("button", name="Mode clair" if theme == "dark" else "Mode sombre").click()
        page.reload()
        expect(page.locator("html")).to_have_attribute("data-theme", "light" if theme == "dark" else "dark")

        question = page.get_by_role("textbox", name="Votre question")
        question.fill("Quels produits dois-je examiner ?")
        question.press("Enter")
        expect(page.locator(".chat-trace")).to_be_visible()
        page.locator(".chat-trace summary").click()
        expect(page.locator(".chat-trace ol")).to_be_visible()

        navigate("Décisions")
        page.get_by_role("button", name="Refuser", exact=True).click()
        expect(page.get_by_label("Votre code d’accès")).to_be_focused()
        page.get_by_role("button", name="Annuler", exact=True).click()
        expect(page.get_by_role("button", name="Refuser", exact=True)).to_be_focused()
        page.get_by_role("button", name="Historique", exact=True).click()
        page.get_by_label("Statut").select_option("approved")
        expect(page.locator(".decision-table")).to_be_visible()
        page.get_by_role("button", name="Traitées en session").click()
        expect(page.locator(".decision-empty")).to_be_visible()

        navigate("Tableau de bord")
        page.get_by_label("Période", exact=True).select_option("3")
        page.get_by_label("Catégorie", exact=True).select_option("câbles")
        page.get_by_label("Produit", exact=True).select_option("P001")
        page.get_by_role("button", name="Marge brute", exact=True).click()
        page.locator(".db-chart-hits button").first.focus()
        expect(page.locator(".db-chart-readout")).to_contain_text("2026-09")
        page.locator(".db-details summary").click()
        expect(page.locator(".db-details table")).to_be_visible()
        page.locator(".db-alerts summary").first.click()
        expect(page.locator(".db-alerts details").first).to_have_attribute("open", "")

        navigate("Monitoring")
        if width <= 600:
            page.get_by_role("button", name="Vue graphique").click()
        page.get_by_role("button", name="Examiner Stocks", exact=True).click()
        expect(page.locator(".monitor-details h2")).to_have_text("Stocks")
        page.locator(".monitor-links").get_by_role("button", name="Vers PostgreSQL").click()
        expect(page.locator(".monitor-details")).to_contain_text("Sans sonde dédiée")
        page.get_by_role("button", name="Vue en liste").click()
        page.locator(".monitor-table").get_by_role("button", name="Ventes").click()
        expect(page.locator(".monitor-details h2")).to_have_text("Ventes")
        page.get_by_role("button", name="Actualiser").click()
        expect(page.get_by_role("button", name="Actualiser")).to_be_enabled()
        page.go_back()
        expect(page.locator("h1")).to_have_text("Tableau de bord")
        assert not errors, errors
    finally:
        context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:4179")
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width, height in ((1440, 900), (768, 1024), (375, 812)):
            for theme in ("dark", "light"):
                check(browser, args.url, width, height, theme)
                print(f"PASS {width} × {height} · {theme}", flush=True)
        browser.close()
