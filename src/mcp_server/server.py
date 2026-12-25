"""Serveur MCP de démonstration (HTTP). Lancement : python -m src.mcp_server.server"""

from __future__ import annotations

import logging
import os
from typing import Any

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from src.acces.acl import Principal
from src.acces.jetons import principal_mcp
from src.mcp_server.service import ServiceMaintenance

LOGGER = logging.getLogger("maintidoc.mcp")


def _principal(ctx: Context) -> Principal:
    """L'identité vient de l'en-tête signé par l'API, jamais d'un paramètre d'outil."""
    entete = ctx.request_context.request.headers.get("authorization", "")
    return principal_mcp(entete.removeprefix("Bearer "))


def creer_serveur(service: ServiceMaintenance) -> FastMCP:
    hotes = os.getenv("MCP_ALLOWED_HOSTS", "127.0.0.1:*,localhost:*,mcp:*").split(",")
    serveur = FastMCP(
        "maintidoc-maintenance",
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("MCP_PORT", "8765")),
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=hotes
        ),
    )

    def tracer(outil: str, ctx: Context, equipment_id: str, action: Any) -> Any:
        utilisateur = "inconnu"
        try:
            principal = _principal(ctx)
            utilisateur = principal.user_id
            resultat = action(principal)
        except PermissionError as exc:
            LOGGER.warning(
                "outil=%s utilisateur=%s equipement=%r refus=%s",
                outil, utilisateur, equipment_id[:32], type(exc).__name__,
            )
            raise
        LOGGER.info(
            "outil=%s utilisateur=%s equipement=%s ok", outil, utilisateur, equipment_id
        )
        return resultat

    @serveur.tool()
    def get_equipment_history(equipment_id: str, ctx: Context) -> list[dict[str, Any]]:
        """Interventions passées sur un équipement autorisé."""
        return tracer(
            "get_equipment_history", ctx, equipment_id,
            lambda principal: service.historique(principal, equipment_id),
        )

    @serveur.tool()
    def get_open_tickets(equipment_id: str, ctx: Context) -> list[dict[str, Any]]:
        """Tickets encore ouverts sur un équipement autorisé."""
        return tracer(
            "get_open_tickets", ctx, equipment_id,
            lambda principal: service.tickets_ouverts(principal, equipment_id),
        )

    @serveur.tool()
    def create_ticket(
        equipment_id: str,
        title: str,
        description: str,
        approval_token: str,
        ctx: Context,
    ) -> dict[str, Any]:
        """Crée un ticket dont le contenu exact a été approuvé par l'utilisateur."""
        return tracer(
            "create_ticket", ctx, equipment_id,
            lambda principal: service.creer_ticket(
                principal, equipment_id, title, description, approval_token
            ),
        )

    return serveur


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    service = ServiceMaintenance()
    service.initialiser()
    creer_serveur(service).run(transport="streamable-http")


if __name__ == "__main__":
    main()
