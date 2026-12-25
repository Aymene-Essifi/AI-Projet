"""Client MCP synchrone, limité aux trois outils autorisés."""

from __future__ import annotations

import json
import os
from datetime import timedelta
from typing import Any

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from src.acces.acl import Principal
from src.acces.jetons import jeton_identite

OUTILS = {"get_equipment_history", "get_open_tickets", "create_ticket"}


class OutilIndisponible(RuntimeError):
    """Le serveur MCP ne répond pas."""


class OutilRefuse(RuntimeError):
    """Le serveur MCP a répondu par un refus."""


class ClientMCP:
    def __init__(self, url: str | None = None, delai_s: float = 10) -> None:
        self.url = url or os.getenv("MCP_URL") or "http://127.0.0.1:8765/mcp"
        self.delai_s = delai_s

    def appeler(self, outil: str, arguments: dict[str, Any], principal: Principal) -> Any:
        if outil not in OUTILS:
            raise ValueError(f"Outil MCP non autorisé : {outil}.")
        entetes = {"Authorization": f"Bearer {jeton_identite(principal)}"}

        async def executer() -> Any:
            with anyio.fail_after(self.delai_s):
                async with streamablehttp_client(self.url, headers=entetes) as flux:
                    async with ClientSession(
                        flux[0],
                        flux[1],
                        read_timeout_seconds=timedelta(seconds=self.delai_s),
                    ) as session:
                        await session.initialize()
                        return await session.call_tool(outil, arguments)

        try:
            resultat = anyio.run(executer)
        except Exception as exc:  # réseau, délai et protocole : même conséquence
            raise OutilIndisponible("Le serveur MCP est indisponible.") from exc
        if resultat.isError:
            raise OutilRefuse(
                " ".join(getattr(bloc, "text", "") for bloc in resultat.content)[:300]
            )
        contenu = resultat.structuredContent
        if contenu is None:
            return json.loads(resultat.content[0].text)
        return contenu["result"] if set(contenu) == {"result"} else contenu
