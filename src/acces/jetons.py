"""Jetons signés à usage limité (identité MCP et approbation de ticket).

Les clés sont dérivées de APP_AUTH_SECRET avec un libellé par usage : un jeton émis
pour un usage est donc toujours refusé pour un autre.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from typing import Any

from src.acces.acl import Principal

USAGE_MCP = "identite-mcp-v1"
USAGE_APPROBATION = "approbation-ticket-v1"


class JetonInvalide(PermissionError):
    """Jeton absent, falsifié, expiré ou émis pour un autre usage."""


def _cle(usage: str) -> bytes:
    secret = os.getenv("APP_AUTH_SECRET", "").encode()
    if len(secret) < 32:
        raise RuntimeError("APP_AUTH_SECRET doit contenir au moins 32 octets.")
    return hmac.new(secret, usage.encode(), hashlib.sha256).digest()


def signer(usage: str, contenu: dict[str, Any], duree_s: int) -> str:
    corps = base64.urlsafe_b64encode(
        json.dumps(
            {**contenu, "exp": int(time.time()) + duree_s}, sort_keys=True
        ).encode()
    ).decode()
    signature = hmac.new(_cle(usage), corps.encode(), hashlib.sha256).hexdigest()
    return f"{corps}.{signature}"


def lire(usage: str, jeton: str) -> dict[str, Any]:
    corps, _, signature = (jeton or "").partition(".")
    attendue = hmac.new(_cle(usage), corps.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature.encode(), attendue.encode()):
        raise JetonInvalide("Jeton absent ou invalide.")
    contenu = json.loads(base64.urlsafe_b64decode(corps))
    if contenu["exp"] <= time.time():
        raise JetonInvalide("Jeton expiré.")
    return contenu


def jeton_identite(principal: Principal) -> str:
    return signer(
        USAGE_MCP,
        {"sub": principal.user_id, "groupes": sorted(principal.groups)},
        60,
    )


def principal_mcp(jeton: str) -> Principal:
    contenu = lire(USAGE_MCP, jeton)
    return Principal(contenu["sub"], frozenset(contenu["groupes"]))


def empreinte_ticket(equipment_id: str, title: str, description: str) -> str:
    contenu = json.dumps([equipment_id, title, description], ensure_ascii=False)
    return hashlib.sha256(contenu.encode()).hexdigest()


def jeton_approbation(
    user_id: str, equipment_id: str, title: str, description: str
) -> str:
    """À n'appeler qu'après l'approbation explicite de l'utilisateur."""
    return signer(
        USAGE_APPROBATION,
        {
            "sub": user_id,
            "empreinte": empreinte_ticket(equipment_id, title, description),
            "jti": uuid.uuid4().hex,
        },
        600,
    )
