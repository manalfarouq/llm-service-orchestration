"""Vérification rapide de l'application lancée, par l'API de l'orchestrateur (faux LLM).

    python scripts/smoke_test.py propose          # pose la question et vérifie la proposition en attente
    python scripts/smoke_test.py decide           # valide cette proposition avec SMOKE_DECIDER_CODE
    python scripts/smoke_test.py inventory-down   # service stocks arrêté : réponse partielle

Redémarrer l'orchestrateur entre « propose » et « decide » prouve que les propositions sont conservées.
Attention : « decide » enregistre une vraie décision dans la base. Bibliothèque standard seulement.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

ORCHESTRATOR = os.getenv("ORCHESTRATOR_URL", "http://localhost:8000")
CATALOG = os.getenv("CATALOG_URL", "http://localhost:8003")
QUESTION = "Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ?"


def request(url: str, body: dict | None = None, code: str | None = None) -> tuple[int, dict | list]:
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {code}"} if code else {})}
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=90) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def check(condition: bool, label: str, detail: object = "") -> None:
    print(("OK     " if condition else "ÉCHEC  ") + label)
    if not condition:
        sys.exit(f"{detail}")


def wait_ready() -> None:
    for _ in range(60):
        try:
            if request(f"{ORCHESTRATOR}/health")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    sys.exit("L'orchestrateur ne répond pas.")


def propose() -> None:
    _, answer = request(f"{ORCHESTRATOR}/chat", {"message": QUESTION})
    check(answer["status"] == "ok" and len(answer["pending_actions"]) == 1, "une proposition est faite", answer)
    action_id = answer["pending_actions"][0]["action_id"]
    status, _ = request(f"{ORCHESTRATOR}/actions/{action_id}/decision", {"approved": True})
    check(status == 401, "sans code d'accès, la validation est refusée", status)


def decide() -> None:
    code = os.environ["SMOKE_DECIDER_CODE"]
    _, pending = request(f"{ORCHESTRATOR}/actions/pending")
    check(len(pending) >= 1, "la proposition est toujours en attente", pending)
    status, result = request(f"{ORCHESTRATOR}/actions/{pending[0]['action_id']}/decision", {"approved": True}, code)
    check(status == 200 and result["status"] == "executed", "avec le code d'accès, elle est validée", result)
    _, saved = request(f"{CATALOG}/decisions/{result['result']['decision_id']}")
    check(saved["decision_status"] == "approved" and saved["decided_by"] == result["decided_by"],
          "la décision est relue dans le catalogue, au bon nom", saved)


def inventory_down() -> None:
    _, answer = request(f"{ORCHESTRATOR}/chat", {"message": QUESTION})
    check(answer["status"] == "partial" and bool(answer["warnings"]), "stocks arrêtés : réponse partielle", answer)


if __name__ == "__main__":
    steps = {"propose": propose, "decide": decide, "inventory-down": inventory_down}
    if len(sys.argv) != 2 or sys.argv[1] not in steps:
        sys.exit(__doc__)
    wait_ready()
    steps[sys.argv[1]]()
