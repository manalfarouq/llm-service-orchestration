"""Contrat réel entre l'orchestrateur actuel (proposals.py) et le catalogue (/decisions).

L'appel HTTP de l'orchestrateur n'est pas simulé : `execute()` envoie sa vraie requête (en-têtes,
corps, reprises), seulement routée vers l'application du catalogue par un transport ASGI en mémoire.
Aucun fichier de l'orchestrateur n'est modifié ; tout patch est restauré par monkeypatch.
"""

import asyncio
import json
import os
import subprocess
import sys

import httpx
import psycopg
import pytest

from orchestrator import executor, proposals
from orchestrator.config import settings as orch
from services.catalog.main import app
from tests.decisions.helpers import TOKEN

pytestmark = pytest.mark.db

ARGS = {"product_id": "P101", "action": "replace", "replacement_id": "S201",
        "reason": "Ventes en forte baisse et stock élevé"}


@pytest.fixture
def wired(reference_db, point_services_to, service_tokens, monkeypatch):
    with psycopg.connect(reference_db) as c:
        c.execute("TRUNCATE catalog.decision_events, catalog.decisions RESTART IDENTITY")
    point_services_to(reference_db)
    real_client = httpx.AsyncClient  # capturé AVANT le patch (executor.httpx est le module httpx)
    monkeypatch.setattr(executor.httpx, "AsyncClient", lambda **kw: real_client(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), **kw))
    monkeypatch.setattr(orch, "use_mock_services", False)
    monkeypatch.setattr(orch, "catalog_token", TOKEN)
    monkeypatch.setitem(orch.service_urls, "catalog", "http://catalog.test")
    monkeypatch.setattr(orch, "max_retries", 0)
    yield reference_db


def propose(action_id: str = "a1b2c3d4", **changes) -> str:
    """Fin d'analyse : la proposition est enregistrée « pending » dans le catalogue."""
    action = proposals.PendingAction(action_id=action_id, tool="record_decision", args={**ARGS, **changes})
    assert asyncio.run(proposals.submit(action)) is None
    return action_id


def submit(**changes) -> str | None:
    return asyncio.run(proposals.submit(proposals.PendingAction(
        action_id="a1b2c3d4", tool="record_decision", args={**ARGS, **changes})))


def decide(action_id: str, approved: bool, decided_by: str = "manal") -> dict:
    return asyncio.run(proposals.decide(action_id, approved, decided_by))


def pending() -> list[str]:
    return [a.action_id for a in asyncio.run(proposals.pending())]


def rows(url, sql="SELECT status, decided_by, source, recorded_by_client, idempotency_key "
                  "FROM catalog.decisions ORDER BY decision_id"):
    with psycopg.connect(url) as c:
        return c.execute(sql).fetchall()


def test_approval_is_recorded_with_the_orchestrator_identity_and_audit(wired):
    aid = propose()
    assert rows(wired) == [("pending", None, "orchestrator", "orchestrator", aid)]
    res = decide(aid, True)
    assert res["status"] == "executed" and res["decided_by"] == "manal" and res["result"]["decision_id"] == 1
    assert res["action"]["args"] == ARGS
    assert rows(wired) == [("approved", "manal", "orchestrator", "orchestrator", aid)]
    assert rows(wired, "SELECT from_status, to_status, actor, client FROM catalog.decision_events "
                       "ORDER BY event_id")[-1] == ("pending", "approved", "manal", "orchestrator")
    assert pending() == []


def test_refusal_is_recorded_and_audited(wired):
    aid = propose()
    res = decide(aid, False, "directeur")
    assert res["status"] == "refused" and res["result"]["decision_status"] == "refused"
    assert rows(wired) == [("refused", "directeur", "orchestrator", "orchestrator", aid)]
    assert rows(wired, "SELECT to_status, actor FROM catalog.decision_events "
                       "ORDER BY event_id")[-1] == ("refused", "directeur")


def test_proposals_survive_an_orchestrator_restart(wired):
    """Aucun état dans l'orchestrateur : un processus neuf relit la proposition et peut la valider."""
    aid = propose()
    script = (
        "import asyncio, httpx, json\n"
        "from orchestrator import executor, proposals\n"
        "from services.catalog.main import app\n"
        "real = httpx.AsyncClient\n"
        "executor.httpx.AsyncClient = lambda **kw: real(transport=httpx.ASGITransport(app=app), **kw)\n"
        "async def main():\n"
        "    found = [a.model_dump() for a in await proposals.pending()]\n"
        "    return found, await proposals.decide(found[0]['action_id'], True, 'manal')\n"
        "print(json.dumps(asyncio.run(main())))\n")
    env = {**os.environ, "CATALOG_DATABASE_URL": wired, "CATALOG_SERVICE_TOKENS": f"orchestrator:{TOKEN}",
           "CATALOG_TOKEN": TOKEN, "USE_MOCK_SERVICES": "false", "CATALOG_URL": "http://catalog.test"}
    out = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    found, res = json.loads(out.stdout)
    assert found == [{"action_id": aid, "tool": "record_decision", "args": ARGS}]
    assert res["status"] == "executed" and rows(wired)[0][:2] == ("approved", "manal")


def test_retry_with_the_same_action_id_is_an_idempotent_replay(wired):
    aid = propose()
    propose(aid)  # reprise de l'enregistrement : même action_id donc même Idempotency-Key
    first = decide(aid, True)
    replay = decide(aid, True)
    assert replay["status"] == "executed" and replay["result"]["idempotent_replay"] is True
    assert replay["result"]["decision_id"] == first["result"]["decision_id"]
    assert len(rows(wired)) == 1
    assert rows(wired, "SELECT count(*) FROM catalog.decision_events") == [(2,)]  # proposition, validation


@pytest.mark.parametrize("approved, who", [(True, "manal"), (False, "doha")])
def test_another_verdict_or_another_person_is_a_409(wired, approved, who):
    aid = propose()
    assert decide(aid, False)["status"] == "refused"
    res = decide(aid, approved, who)
    assert res["status"] == "failed" and res["catalog_status"] == 409
    assert rows(wired) == [("refused", "manal", "orchestrator", "orchestrator", aid)]
    assert rows(wired, "SELECT count(*) FROM catalog.decision_events") == [(2,)]


@pytest.mark.parametrize("token", ["mauvais-jeton-0123456789", ""])
def test_missing_or_invalid_token_is_a_401_and_nothing_is_written(wired, monkeypatch, token):
    aid = propose()
    monkeypatch.setattr(orch, "catalog_token", token)
    res = decide(aid, True)
    assert res["status"] == "failed" and res["catalog_status"] == 401
    assert "HTTP 401" in submit()
    assert pending() == [aid] and rows(wired)[0][0] == "pending" and len(rows(wired)) == 1


def test_missing_token_is_a_401_even_in_legacy_mode_with_the_secure_contract(wired, monkeypatch):
    from services.catalog.config import settings

    aid = propose()
    monkeypatch.setattr(settings, "legacy_orchestrator", True)
    monkeypatch.setattr(orch, "catalog_token", "")
    assert decide(aid, True)["catalog_status"] == 401 and rows(wired)[0][0] == "pending"


@pytest.mark.parametrize("changes, code", [({"product_id": "P999"}, 404), ({"replacement_id": "S999"}, 422)])
def test_unknown_references_are_rejected_without_writing(wired, changes, code):
    """Une référence inconnue est refusée dès la proposition : elle n'atteint jamais le responsable."""
    assert f"HTTP {code}" in submit(**changes)
    assert rows(wired) == [] and pending() == []


def test_unknown_action_is_not_found(wired):
    assert decide("inconnue", True) == {"status": "not_found"}


def test_decisions_of_other_clients_are_not_orchestrator_proposals(wired):
    aid = propose()
    with psycopg.connect(wired) as c:
        c.execute("UPDATE catalog.decisions SET source = 'legacy'")
    assert pending() == [] and decide(aid, True) == {"status": "not_found"}
