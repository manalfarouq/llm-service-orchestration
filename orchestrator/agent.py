"""Boucle LLM → contrôle → exécution.

1. Le LLM propose un ou plusieurs appels d'outils.
2. L'orchestrateur contrôle chaque appel : outil autorisé ? arguments valides ? limite d'appels ?
   proposition fondée sur les résultats des outils ?
3. Les appels acceptés sont exécutés (timeouts, reprises). Les décisions sont enregistrées dans le
   catalogue, en attente de validation humaine, à la fin de l'analyse seulement.
4. Les résultats sont renvoyés au LLM, qui continue ou rédige la réponse finale.

Pannes :
- service non critique (stocks, catalogue) : réponse partielle + avertissement ;
- service critique (ventes, analyse) : arrêt, message clair, rien d'inventé ;
- LLM indisponible : message d'erreur clair.
"""

import asyncio
import json
import time
import uuid
from typing import Any, Literal, Optional

from pydantic import BaseModel, ValidationError

from orchestrator import proposals
from orchestrator.config import settings
from orchestrator.evidence import Evidence
from orchestrator.executor import ServiceUnavailable, execute
from orchestrator.language import language_instruction
from orchestrator.llm import LLMUnavailable, assistant_message, get_llm
from orchestrator.proposals import PendingAction
from orchestrator.tools import TOOLS

SYSTEM_PROMPT = """Tu es l'assistant de gestion de stock et de catalogue d'un site e-commerce \
d'accessoires informatiques. Tu réponds de façon concise.

Langue : tu réponds en français, en anglais ou en arabe. L'orchestrateur indique la langue de \
réponse dans le message système qui suit (« Answer language: … ») : respecte-la pour toute la \
réponse (texte, en-têtes du tableau, motif (reason) de chaque record_decision). Ne traduis jamais \
les identifiants (P003, S152) ni les noms de produits renvoyés par les outils.

Règles :
- Tu n'as PAS accès à la base de données. Toute donnée vient des outils fournis.
- Recopie les identifiants exactement comme les outils les renvoient (P005, jamais P5).
- N'invente aucun chiffre ni aucune justification absente des résultats des outils \
(pas de « concurrence », « tendance du marché », etc.).
- N'appelle record_decision que pour un produit déjà renvoyé par un outil pendant cette demande, avec un \
remplaçant que find_replacements a proposé pour ce produit.
- Si un outil renvoie une erreur, dis-le clairement et n'invente pas la donnée manquante.
- Ne fais jamais d'addition sur une liste de produits : pour un total (chiffre d'affaires, marge, \
unités), recopie le champ `totals` renvoyé par get_sales_summary. Si un total vaut null (voir \
`missing_fields`), dis que cette donnée n'est pas disponible, sans l'estimer.

Pour une demande de retrait ou de remplacement de produits, fais EXACTEMENT 3 étapes d'outils :
1. find_underperforming_products (top_n = 3 sauf si le responsable demande un autre nombre) ;
2. une seule étape avec DEUX appels en parallèle : get_stock_levels(product_ids = tous les produits \
trouvés) et find_replacements(product_ids = tous les produits trouvés). Un seul appel à \
find_replacements, jamais un appel par produit ;
3. une seule étape avec un record_decision par produit, tous en parallèle : action "remove", ou \
action "replace" avec replacement_id. Ces décisions ne sont PAS exécutées : elles sont soumises \
au responsable, qui les valide ou les refuse dans l'interface. Ne lui demande donc pas la \
permission dans le texte.
Pour un seul produit donné, appelle find_replacements avec product_id, sans la procédure ci-dessus.

Réponse finale de cette procédure : un court tableau (produit, baisse des ventes, stock, \
remplacement proposé), puis une phrase indiquant que les décisions sont proposées et attendent sa \
validation (rien n'est enregistré avant).
Pour toute autre question : une réponse courte, avec un tableau seulement si plusieurs produits \
sont listés, et uniquement les colonnes utiles à la question."""


class TraceEntry(BaseModel):
    tool: str
    args: dict[str, Any]
    status: Literal["ok", "rejected", "failed", "pending_validation"]
    attempts: int = 0
    duration_ms: int = 0
    detail: Optional[str] = None


class ChatResponse(BaseModel):
    answer: str
    status: Literal["ok", "partial", "stopped", "error"]
    llm: str
    trace: list[TraceEntry] = []
    warnings: list[str] = []
    pending_actions: list[PendingAction] = []


def _tool_message(call_id: str, payload: dict) -> dict:
    return {"role": "tool", "tool_call_id": call_id, "content": json.dumps(payload, ensure_ascii=False)}


async def _run_tool(tool, args: dict) -> tuple[Any, int, Exception | None, int]:
    """Exécute un outil sans jamais lever : (résultat, essais, erreur, durée en ms)."""
    t0 = time.perf_counter()
    try:
        result, attempts = await execute(tool, args)
        return result, attempts, None, int((time.perf_counter() - t0) * 1000)
    except Exception as e:  # ServiceUnavailable ou erreur métier : traitées par l'appelant
        return None, 0, e, int((time.perf_counter() - t0) * 1000)


async def _save_proposals(pending: list[tuple[PendingAction, TraceEntry]], warnings: list[str]) -> list[PendingAction]:
    """Enregistre les propositions dans le catalogue ; seules celles qui y sont vraiment sont renvoyées."""
    problems = await asyncio.gather(*(proposals.submit(action) for action, _ in pending))
    saved = []
    for (action, entry), problem in zip(pending, problems):
        if problem is None:
            saved.append(action)
            continue
        entry.status, entry.detail = "failed", problem
        warnings.append(f"Proposition sur {action.args['product_id']} non enregistrée, à redemander : {problem}")
    return saved


async def run_chat(message: str) -> ChatResponse:
    trace: list[TraceEntry] = []
    warnings: list[str] = []
    pending: list[tuple[PendingAction, TraceEntry]] = []
    evidence = Evidence()
    llm_name = settings.llm_provider

    def abort(answer: str, status: Literal["error", "stopped"]) -> ChatResponse:
        for entry in trace:
            if entry.status == "pending_validation":
                entry.status = "rejected"
                entry.detail = "proposition annulée après interruption de l’analyse"
        return ChatResponse(answer=answer, status=status, llm=llm_name, trace=trace, warnings=warnings)

    try:
        llm = get_llm()
    except LLMUnavailable as e:
        return ChatResponse(answer=f"Le LLM est indisponible ({e}). Réessayez plus tard.",
                            status="error", llm=llm_name)

    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "system", "content": language_instruction(message)},
                            {"role": "user", "content": message}]
    calls_done = 0

    for _ in range(settings.max_llm_steps):
        try:
            step = await llm.next_step(messages)
        except LLMUnavailable as e:
            return abort(f"Le LLM est indisponible ({e}). Aucune analyse n'a été faite.", "error")

        if not step.tool_calls:  # réponse finale
            saved = await _save_proposals(pending, warnings)
            status = "partial" if warnings else "ok"
            return ChatResponse(answer=step.text or "", status=status, llm=llm_name,
                                trace=trace, warnings=warnings, pending_actions=saved)

        messages.append(assistant_message(step))

        # 1) Contrôle de chaque appel, dans l'ordre demandé par le LLM.
        #    Chaque appel occupe une place (slot) : le suivi et les messages gardent l'ordre du LLM.
        slots: list[dict] = []
        calls_done += len(step.tool_calls)
        if calls_done > settings.max_tool_calls:
            trace.extend(TraceEntry(tool=call.name, args=call.args, status="rejected",
                                    detail="lot annulé : limite d’appels atteinte")
                         for call in step.tool_calls)
            return abort("Analyse arrêtée : trop d'appels d'outils pour une seule demande.", "stopped")

        for call in step.tool_calls:
            # --- Contrôle 2 : outil autorisé
            tool = TOOLS.get(call.name)
            if tool is None:
                slots.append({"entry": TraceEntry(tool=call.name, args=call.args, status="rejected",
                                                  detail="outil non autorisé"),
                              "message": _tool_message(call.id, {"error": f"outil '{call.name}' non autorisé"})})
                continue

            # --- Contrôle 3 : arguments valides
            try:
                args = tool.args_model(**call.args).model_dump(exclude_none=True)
            except (ValidationError, TypeError) as e:
                detail = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}"
                                   for err in e.errors()) if isinstance(e, ValidationError) else str(e)
                slots.append({"entry": TraceEntry(tool=call.name, args=call.args, status="rejected",
                                                  detail=f"arguments invalides ({detail})"),
                              "message": _tool_message(call.id, {"error": f"arguments invalides : {detail}"})})
                continue

            # --- Validation humaine pour les actions qui modifient des données
            if tool.requires_validation:
                # --- Contrôle 4 : proposition fondée sur les résultats de cette demande
                problem = evidence.problem(args["product_id"], args.get("replacement_id"))
                if problem:
                    slots.append({"entry": TraceEntry(tool=tool.name, args=args, status="rejected", detail=problem),
                                  "message": _tool_message(call.id, {"error": problem})})
                    continue
                action = PendingAction(action_id=uuid.uuid4().hex[:12], tool=tool.name, args=args)
                entry = TraceEntry(tool=tool.name, args=args, status="pending_validation")
                pending.append((action, entry))
                slots.append({"entry": entry,
                              "message": _tool_message(call.id, {"status": "pending_validation",
                                                                 "action_id": action.action_id})})
                continue

            slots.append({"call": call, "tool": tool, "args": args})  # à exécuter

        # 2) Exécution EN PARALLÈLE des appels acceptés (ex. stocks + remplaçants de 3 produits) :
        #    la durée de l'étape est celle de l'appel le plus lent, pas la somme des appels.
        todo = [slot for slot in slots if "tool" in slot]
        outcomes = await asyncio.gather(*(_run_tool(slot["tool"], slot["args"]) for slot in todo))
        for slot, outcome in zip(todo, outcomes):
            slot["outcome"] = outcome

        # 3) Résultats remis dans l'ordre du LLM ; une panne d'un service critique arrête l'analyse.
        stop: ServiceUnavailable | None = None
        for slot in slots:
            if "tool" not in slot:
                trace.append(slot["entry"])
                messages.append(slot["message"])
                continue
            call, tool, args = slot["call"], slot["tool"], slot["args"]
            result, attempts, error, ms = slot["outcome"]
            if error is None:
                trace.append(TraceEntry(tool=tool.name, args=args, status="ok", attempts=attempts, duration_ms=ms))
                messages.append(_tool_message(call.id, result))
                evidence.add(tool.name, result)
                if isinstance(result, dict) and result.get("stock_available") is False:
                    warnings.append("Service « inventory » indisponible : analyse faite sans les niveaux de stock.")
            elif isinstance(error, ServiceUnavailable):
                trace.append(TraceEntry(tool=tool.name, args=args, status="failed",
                                        attempts=error.attempts, duration_ms=ms, detail=error.detail))
                if tool.critical:
                    stop = stop or error
                else:
                    warnings.append(f"Service « {error.service} » indisponible : réponse partielle.")
                    messages.append(_tool_message(call.id, {"error": f"service {error.service} indisponible"}))
            else:  # erreur métier du service (ex. 404)
                trace.append(TraceEntry(tool=tool.name, args=args, status="failed", duration_ms=ms,
                                        detail=str(error)))
                messages.append(_tool_message(call.id, {"error": str(error)}))
        if stop is not None:
            return abort(f"Analyse impossible : le service « {stop.service} » ne répond pas "
                         f"(après {stop.attempts} tentatives). Aucune donnée n'a été inventée. "
                         "Réessayez dans quelques instants.", "stopped")

    return abort("Analyse arrêtée : nombre maximal d'étapes atteint.", "stopped")
