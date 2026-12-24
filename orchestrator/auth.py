"""Identité du responsable qui valide ou refuse une décision.

Chaque responsable a un code d'accès personnel, déclaré dans DECIDER_TOKENS (« nom:code,nom2:code2 »)
et envoyé par l'interface dans `Authorization: Bearer <code>`. Le nom enregistré avec la décision vient
du code, jamais du corps de la requête : personne ne peut signer au nom d'un autre.

Sans DECIDER_TOKENS, aucune décision n'est possible (sûr par défaut).
"""

import hmac
from typing import Annotated

from fastapi import Header, HTTPException

from orchestrator.config import settings


def require_decider(authorization: Annotated[str | None, Header()] = None) -> str:
    """Nom du responsable associé au code présenté ; 401 sinon."""
    scheme, _, code = (authorization or "").partition(" ")
    code = code.strip()
    decider = None
    if scheme.lower() == "bearer" and code:
        for name, expected in settings.decider_tokens.items():  # parcours complet : temps constant
            if hmac.compare_digest(code.encode(), expected.encode()):
                decider = name
    if decider is None:
        raise HTTPException(401, "code d'accès absent ou inconnu", headers={"WWW-Authenticate": "Bearer"})
    return decider
