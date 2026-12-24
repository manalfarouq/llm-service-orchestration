"""Propositions en attente de validation humaine, conservées par le catalogue.

L'orchestrateur ne garde rien en mémoire : une proposition est une décision au statut « pending » dans
le catalogue. Elle survit donc à un redémarrage et est visible de toutes les instances.
Son identifiant (action_id) est la clé d'idempotence envoyée à la création : une reprise ne crée pas
de doublon.
"""

from typing import Any

import httpx
from pydantic import BaseModel

from orchestrator.config import settings
from orchestrator.executor import ServiceUnavailable, execute
from orchestrator.tools import TOOLS, Tool

ARGS = ("product_id", "action", "replacement_id", "reason")


def _catalog_tool(name: str, method: str, path: str) -> Tool:
    """Appel interne au catalogue : hors de TOOLS, donc impossible à demander pour le LLM."""
    return Tool(name, "", "catalog", method, path, BaseModel, critical=False)


LIST = _catalog_tool("list_decisions", "GET", "/decisions")
APPROVE = _catalog_tool("approve_decision", "POST", "/decisions/{decision_id}/approve")
REFUSE = _catalog_tool("refuse_decision", "POST", "/decisions/{decision_id}/refuse")


class PendingAction(BaseModel):
    action_id: str
    tool: str
    args: dict[str, Any]


def _headers(idempotency_key: str | None = None) -> dict[str, str]:
    """En-têtes du contrat sécurisé du catalogue (docs/partie3/api.md)."""
    headers = {"Authorization": f"Bearer {settings.catalog_token}"} if settings.catalog_token else {}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def _error_detail(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail", resp.text)
    except ValueError:
        detail = resp.text
    return str(detail)[:300]


def _action(row: dict) -> PendingAction:
    return PendingAction(action_id=row["idempotency_key"], tool="record_decision",
                         args={k: row[k] for k in ARGS if row.get(k) is not None})


async def _find(**filters) -> list[dict]:
    """Décisions créées par l'orchestrateur ; celles des autres clients du catalogue sont ignorées."""
    result, _ = await execute(LIST, filters)
    return [row for row in result["items"] if row["source"] == "orchestrator" and row["idempotency_key"]]


async def submit(action: PendingAction) -> str | None:
    """Enregistre la proposition dans le catalogue. Renvoie la raison de l'échec, ou None."""
    try:
        await execute(TOOLS[action.tool], {**action.args, "decision": "pending"}, headers=_headers(action.action_id))
    except ServiceUnavailable as e:
        return str(e)
    except httpx.HTTPStatusError as e:
        return f"refus du catalogue (HTTP {e.response.status_code}) : {_error_detail(e.response)}"
    return None


async def pending() -> list[PendingAction]:
    return [_action(row) for row in await _find(status="pending", limit=500)]


async def decide(action_id: str, approved: bool, decided_by: str) -> dict:
    """Validation humaine : fait passer la proposition à « approved » ou « refused ».

    - `decided_by` vient du code d'accès du responsable (auth.py), jamais du LLM ni de la requête.
    - Un double clic du même responsable renvoie la décision déjà prise ; un autre verdict ou un autre
      responsable reçoit un conflit (409).
    - Si le catalogue refuse ou est en panne, la proposition y reste en attente.
    """
    action = None
    try:
        rows = await _find(idempotency_key=action_id)
        if not rows:
            return {"status": "not_found"}
        action = _action(rows[0]).model_dump()
        result, _ = await execute(APPROVE if approved else REFUSE,
                                  {"decision_id": rows[0]["decision_id"], "decided_by": decided_by},
                                  headers=_headers())
    except ServiceUnavailable as e:
        return {"status": "failed", "detail": str(e), "action": action}
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        return {"status": "failed", "catalog_status": code, "action": action,
                "detail": f"Le catalogue a refusé la demande (HTTP {code}) : {_error_detail(e.response)}"}
    return {"status": "executed" if approved else "refused", "decided_by": decided_by,
            "result": result, "action": action}
