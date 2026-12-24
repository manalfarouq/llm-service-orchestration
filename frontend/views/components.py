"""Composants partagés : carte de proposition (Valider / Refuser avec confirmation)."""

import time

import streamlit as st

from frontend import formatting as fmt
from frontend.client import ApiError, Unavailable, orchestrator, services
from frontend.config import settings


def _safe_get(service: str, path: str):
    if not settings.direct_read:
        return None
    try:
        return services.get(service, path)
    except ApiError:
        return None


def _describe_product(pid: str) -> tuple[str, str]:
    p = _safe_get("catalog", f"/catalog/products/{pid}")
    s = _safe_get("inventory", f"/stocks/{pid}")
    title = f"{pid} — {p['name']}" if p else pid
    details = []
    if p:
        details.append(f"{p['category']}, {fmt.money(p['unit_price'], p.get('currency') or settings_currency())}")
    if s:
        details.append(f"stock disponible {fmt.number(s['available'])} ({fmt.COVERAGE.get(s['coverage_status'], s['coverage_status'])})")
    return title, "  \n".join(details) or "Détails indisponibles"


def _describe_replacement(sid: str) -> tuple[str, str]:
    sp = _safe_get("catalog", f"/catalog/supplier-products/{sid}")
    if not sp:
        return sid, "Détails indisponibles"
    return (f"{sid} — {sp['name']}",
            f"{sp['supplier_name']}, {fmt.money(sp['price'], sp.get('currency') or settings_currency())}  \n"
            f"{fmt.AVAILABILITY.get(sp['availability'], sp['availability'])}, livraison en {sp['lead_time_days']} j")


def settings_currency() -> str | None:
    """Devise confirmée par le service ventes (tableau de bord) ; None tant qu'aucune donnée ne la confirme."""
    return st.session_state.get("currency")


def orchestrator_simulated(ttl: float = 15.0) -> bool | None:
    """True si l'orchestrateur annonce des services simulés (mocks) ; None si inconnu.
    Mis en cache quelques secondes dans la session pour éviter un appel à chaque interaction."""
    cached = st.session_state.get("_orchestrator_mode")
    if cached and time.monotonic() - cached[0] < ttl:
        return cached[1]
    value = read_orchestrator_mode()
    if value is not None:  # inconnu : jamais mis en cache, jamais traité comme « réel »
        st.session_state["_orchestrator_mode"] = (time.monotonic(), value)
    return value


def read_orchestrator_mode() -> bool | None:
    """Lecture directe de /health : seul un booléen explicite `mock_services` fait foi."""
    try:
        value = orchestrator.health().get("mock_services")
    except (ApiError, AttributeError):
        return None
    return value if isinstance(value, bool) else None


SIMULATED_DETAILS = "Détails réels non affichés en mode simulé (données fictives de l'orchestrateur)"
UNKNOWN_DETAILS = "Détails non affichés : mode de l'orchestrateur inconnu (réel ou simulé)"


MODE_CHANGED_DETAILS = "Détails non affichés : le mode de l'orchestrateur a changé depuis cette proposition"
PROVENANCE = {True: "simulée (données fictives)", False: "réelle", None: "inconnue"}


def _mode_label(simulated: bool) -> str:
    return "simulé" if simulated else "réel"


def decision_card(action: dict, key: str, origin: bool | None = None) -> None:
    """Affiche une proposition en attente et ses boutons de décision (une seule décision possible).

    origin : mode de l'orchestrateur à la création de la proposition (True = simulé, False = réel,
    None = inconnu). Les fiches réelles ne s'affichent que si origine ET mode actuel sont « réel » ;
    si l'origine ou le mode actuel est inconnu, ou si les deux diffèrent, plus aucune décision n'est possible :
    la compatibilité de mode de la décision ne peut pas être garantie."""
    args, aid = action.get("args", {}), action["action_id"]
    results = st.session_state.setdefault("decision_results", {})
    with st.container(border=True):
        verb = fmt.ACTION.get(args.get("action"), args.get("action", "?"))
        st.markdown(f"**{verb}**, proposition `{aid}`")
        simulated = orchestrator_simulated()
        st.caption(f"Provenance : {PROVENANCE[origin]}")
        mismatch = origin is not None and simulated is not None and origin != simulated
        # Données réelles affichées SEULEMENT si la proposition est née en mode réel ET que l'orchestrateur
        # confirme encore le mode réel : jamais à côté d'une proposition fictive, d'un mode inconnu
        # ou d'un mode changé depuis.
        if origin is False and simulated is False:
            placeholder = None
        elif mismatch:
            placeholder = MODE_CHANGED_DETAILS
        elif origin or simulated:
            placeholder = SIMULATED_DETAILS
        else:
            placeholder = UNKNOWN_DETAILS
        if placeholder:
            title, details = args.get("product_id", "?"), placeholder
        else:
            title, details = _describe_product(args.get("product_id", "?"))
        if args.get("action") == "replace" and args.get("replacement_id"):
            left, mid, right = st.columns([5, 1, 5], vertical_alignment="center")
            left.markdown(f"**{title}**  \n{details}")
            mid.markdown("<div style='text-align:center;font-size:1.6rem' aria-label='remplacé par'>→</div>",
                         unsafe_allow_html=True)
            r_title, r_details = (args["replacement_id"], placeholder) if placeholder \
                else _describe_replacement(args["replacement_id"])
            right.markdown(f"**{r_title}**  \n{r_details}")
        else:
            st.markdown(f"**{title}**  \n{details}")
        st.caption(f"Motif proposé : {args.get('reason', '—')}")

        reopened = st.session_state.setdefault("decision_reopened", {})
        if aid in reopened:
            reason = reopened.pop(aid)
            st.info("Cette proposition est de nouveau en attente côté orchestrateur : vous pouvez décider à nouveau."
                    + (f"  \nDernière tentative : {reason}" if reason else ""))
        if aid in results:
            res = results[aid]
            _show_result(res)
            if res["outcome"] in (RETRYABLE, UNCERTAIN) and st.button("Vérifier l'état", key=f"check_{key}"):
                checked = _recheck(aid, res)
                if checked is None:  # de nouveau en attente : actions rétablies
                    reopened[aid] = _last_reason(results.pop(aid))
                else:
                    results[aid] = {**checked, "action": action}
                st.rerun()
            return
        if mismatch or origin is None or simulated is None:
            st.session_state.pop(f"confirm_{key}", None)  # pas d'écran de confirmation périmé au déblocage
        if mismatch:
            st.warning(f"Proposition créée en mode {_mode_label(origin)}, orchestrateur maintenant en mode "
                       f"{_mode_label(simulated)} : décision impossible ici. Relancez une analyse.")
            return
        if origin is None or simulated is None:
            st.warning("Provenance de la proposition ou mode de l'orchestrateur inconnu : compatibilité non "
                       "garantie, décision impossible ici. Utilisez la proposition affichée dans la réponse de "
                       "l'Assistant de cette session, ou relancez une analyse.")
            return
        pending = st.session_state.get(f"confirm_{key}")
        if pending is None:
            c1, c2, _ = st.columns([1, 1, 3])
            if c1.button("Valider", key=f"approve_{key}", type="primary"):
                st.session_state[f"confirm_{key}"] = True
                st.rerun()
            if c2.button("Refuser", key=f"refuse_{key}"):
                st.session_state[f"confirm_{key}"] = False
                st.rerun()
        else:
            st.warning("Confirmer la validation de cette proposition ?" if pending
                       else "Confirmer le refus de cette proposition ?")
            code = st.text_input("Votre code d'accès", key=f"code_{key}", type="password", max_chars=200,
                                 value=st.session_state.get("access_code", "")).strip()
            if not code:
                st.caption("Indiquez votre code d'accès personnel : la décision est enregistrée à votre nom.")
            c1, c2, _ = st.columns([1, 1, 3])
            if c1.button("Confirmer", key=f"confirm_btn_{key}", type="primary", disabled=not code):
                st.session_state["access_code"] = code  # repris pour les décisions suivantes de la session
                live = read_orchestrator_mode()  # relu au clic : le cache de 15 s ne protège pas ce moment
                if live is None or live != origin:  # origin est connu ici ; inconnu ou différent : refus
                    if live is None:
                        st.session_state.pop("_orchestrator_mode", None)  # inconnu : jamais mis en cache
                    else:
                        st.session_state["_orchestrator_mode"] = (time.monotonic(), live)
                    st.session_state.pop(f"confirm_{key}", None)
                    st.rerun()
                results[aid] = {**_decide(aid, pending, code, args), "action": action,  # gardée pour l'affichage
                                "origin": origin}
                if results[aid].get("http_status") == 401:
                    st.session_state.pop("access_code")  # code refusé : ne pas le proposer à nouveau
                st.session_state.pop(f"confirm_{key}", None)
                st.rerun()
            if c2.button("Annuler", key=f"cancel_{key}"):
                st.session_state.pop(f"confirm_{key}", None)
                st.rerun()


# Issue d'une demande de décision (correctifs H6, revue Codex) :
#   FINAL     : résultat établi (décision relue dans le catalogue, refus explicite, validation simulée,
#               proposition inconnue de l'orchestrateur) : plus aucune action ;
#   RETRYABLE : l'orchestrateur a refusé la requête sans rien exécuter ;
#   UNCERTAIN : la décision a PU être enregistrée (délai, panne, 5xx, échec signalé après écriture,
#               succès non relu, proposition absente de la file) : jamais de succès affiché ; nouvelle
#               vérification toujours possible ; actions rétablies si la proposition revient en file.
#   BLOCKED   : conflit d'idempotence (HTTP 409) : une décision différente existe déjà sous cette clé ;
#               aucune nouvelle décision ni nouvelle vérification, même si l'orchestrateur remet la
#               proposition en file.
FINAL, RETRYABLE, UNCERTAIN, BLOCKED = "final", "retryable", "uncertain", "blocked"


def _matches(decision: dict, args: dict, expected_status: str = "approved") -> bool:
    """Vérifie le statut et la correspondance de la décision."""
    return decision.get("decision_status") == expected_status and all(
        decision.get(k) == args.get(k) for k in ("product_id", "action", "replacement_id")
    )


def _last_reason(res: dict) -> str | None:
    return res.get("detail") or ({"unknown": "résultat inconnu", "absent": "proposition absente de la file",
                                  "not_found": "proposition inconnue de l'orchestrateur"}.get(res.get("status")))


def _verify_in_catalog(decision_id, args: dict, expected_status: str = "approved") -> bool:
    """Preuve de persistance : la décision annoncée est relue dans le catalogue réel."""
    if not decision_id or not settings.direct_read:
        return False
    try:
        return _matches(services.get("catalog", f"/decisions/{int(decision_id)}"), args, expected_status)
    except (ApiError, ValueError, TypeError):
        return False


def _decide(action_id: str, approved: bool, access_code: str, args: dict | None = None) -> dict:
    try:
        res = orchestrator.decide(action_id, approved, access_code)
    except Unavailable as e:
        return {"status": "unknown", "outcome": UNCERTAIN, "detail": e.detail}
    except ApiError as e:
        if e.status == 409:  # conflit d'idempotence renvoyé directement : jamais « à réessayer »
            return {"status": "conflict", "outcome": BLOCKED, "detail": e.detail}
        if e.status == 404:  # l'orchestrateur peut la remettre en file après un échec : pas une preuve
            return {"status": "not_found", "outcome": UNCERTAIN}
        return {"status": "rejected", "outcome": RETRYABLE, "detail": e.detail, "http_status": e.status}
    status = res.get("status")
    if status == "executed":
        did = (res.get("result") or {}).get("decision_id")
        mode = read_orchestrator_mode()  # relu à cet instant, jamais pris dans un cache
        if mode is True:
            return {**res, "status": "executed_simulated", "outcome": FINAL}
        if mode is False and _verify_in_catalog(did, args or {}):
            return {**res, "status": "executed_verified", "outcome": FINAL}
        return {**res, "status": "executed_unverified", "outcome": UNCERTAIN, "execution_mode_mock": mode}
    if status == "refused":
        did = (res.get("result") or {}).get("decision_id")
        mode = read_orchestrator_mode()
        if mode is True:
            return {**res, "status": "refused_simulated", "outcome": FINAL}
        if mode is False and _verify_in_catalog(did, args or {}, "refused"):
            return {**res, "status": "refused_verified", "outcome": FINAL}
        return {**res, "status": "refused_unverified", "outcome": UNCERTAIN, "execution_mode_mock": mode}
    if status == "failed" and res.get("catalog_status") == 409:  # 409 du catalogue encapsulé
        return {**res, "status": "conflict", "outcome": BLOCKED}
    if status == "failed" and res.get("catalog_status"):  # refus HTTP du catalogue : rien n'a été écrit,
        return {**res, "status": "rejected", "outcome": RETRYABLE}  # la proposition reste en attente
    return {**res, "outcome": UNCERTAIN}  # « failed » sans réponse du catalogue : l'écriture a pu aboutir


def _recheck(action_id: str, previous: dict) -> dict | None:
    """Relit l'état réel d'une validation ou d'un refus."""
    try:
        pending_ids = {
            a["action_id"]
            for a in orchestrator.pending_actions()
        }
    except ApiError as e:
        return {**previous, "check_error": e.detail}

    if action_id in pending_ids:
        return None

    status = previous.get("status")

    expected_statuses = {
        "executed_unverified": "approved",
        "refused_unverified": "refused",
    }

    if status in expected_statuses:
        if previous.get("execution_mode_mock") is False:
            mode = read_orchestrator_mode()

            if mode is False and _verify_in_catalog(
                (previous.get("result") or {}).get("decision_id"),
                previous.get("action", {}).get("args", {}),
                expected_statuses[status],
            ):
                return {
                    **previous,
                    "status": status.replace("_unverified", "_verified"),
                    "outcome": FINAL,
                    "check_error": None,
                }

    keep = status if status in expected_statuses else "absent"

    return {
        **previous,
        "status": keep,
        "outcome": UNCERTAIN,
        "check_error": None,
    }


def reconcile_with_queue(pending_ids: set[str]) -> None:
    """Une proposition revenue dans la file n'est jamais bloquée par un ancien résultat incertain."""
    results = st.session_state.setdefault("decision_results", {})
    reopened = st.session_state.setdefault("decision_reopened", {})
    for aid in [a for a, r in results.items() if a in pending_ids and r.get("outcome") in (RETRYABLE, UNCERTAIN)]:
        reopened[aid] = _last_reason(results.pop(aid))


def _signature(res: dict) -> str:
    return f", au nom de {res['decided_by']}" if res.get("decided_by") else ""


def _show_result(res: dict) -> None:
    status = res.get("status")
    did = (res.get("result") or {}).get("decision_id")
    if status == "executed_verified":
        st.success(f"Décision validée et vérifiée dans le catalogue (n° {did}){_signature(res)}.")
    elif status == "executed_simulated":
        st.warning(f"Décision validée, mais l'orchestrateur utilise des services simulés : rien n'a été "
                   f"écrit dans le catalogue réel (n° fictif {did}).")
    elif status == "executed_unverified":
        st.warning(f"Décision acceptée par l'orchestrateur (n° {did}), mais non vérifiée dans le catalogue : "
                   "sa persistance n'est pas prouvée. Vérifiez l'état ou l'historique.")
    elif status == "refused_verified":
        st.info(f"Proposition refusée. Refus vérifié dans le catalogue (n° {did}){_signature(res)}.")
    elif status == "refused_simulated":
        st.warning("Proposition refusée en mode simulé : rien n'a été écrit dans le catalogue réel.")
    elif status == "refused_unverified":
        st.warning("Proposition refusée par l'orchestrateur, mais non vérifiée dans le catalogue. "
                   "Vérifiez l'état ou l'historique.")
    elif status == "conflict":
        st.error("Conflit (HTTP 409) : le catalogue a déjà une décision différente pour cette proposition "
                 f"({res.get('detail')}). Aucune nouvelle décision n'est possible ici : consultez l'historique "
                 "du catalogue.")
    elif status == "failed":
        st.warning(f"Résultat incertain : l'orchestrateur signale un échec ({res.get('detail')}), mais "
                   "l'écriture a pu aboutir avant l'erreur. Vérifiez l'état avant toute nouvelle tentative.")
    elif status == "rejected":
        st.error(f"Demande refusée par l'orchestrateur : {res.get('detail')}. Vérifiez l'état avant de réessayer.")
    elif status == "unknown":
        st.warning(f"Résultat inconnu : {res.get('detail')}. La décision a pu être enregistrée ou non. "
                   "Vérifiez l'état réel avant toute nouvelle tentative.")
    elif status == "absent":
        st.warning("Proposition absente de la file pour l'instant : l'orchestrateur peut être en train de la "
                   "traiter, l'avoir perdue ou redémarré. Ce n'est pas une preuve de décision : vérifiez à "
                   "nouveau ou consultez l'historique.")
    elif status == "not_found":
        st.warning("L'orchestrateur ne connaît plus cette proposition pour l'instant (elle peut être en cours de "
                   "traitement). Vérifiez à nouveau ou consultez l'historique.")
    else:
        st.warning(f"Résultat incertain (statut « {status} » non reconnu) : vérifiez l'état avant toute nouvelle "
                   "tentative.")
    if res.get("check_error"):
        st.error(f"Vérification impossible, orchestrateur toujours injoignable : {res['check_error']}.")