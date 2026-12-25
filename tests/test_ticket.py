"""Règles de création de ticket, vérifiées à travers le vrai protocole MCP (HTTP)."""

from __future__ import annotations

import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import uvicorn

from src.acces.acl import Principal
from src.acces.jetons import jeton_approbation, jeton_identite
from src.agent.client_mcp import ClientMCP, OutilIndisponible, OutilRefuse
from src.mcp_server.server import creer_serveur
from src.mcp_server.service import ServiceMaintenance

POMPES = Principal("tech_pompes", frozenset({"grp_pompes"}))
COLLEGUE = Principal("autre_pompes", frozenset({"grp_pompes"}))
COMPRESSEURS = Principal("tech_compresseurs", frozenset({"grp_compresseurs"}))
TICKET = {
    "equipment_id": "NV-P200",
    "title": "Fuite de garniture",
    "description": "Fuite observée sur PMP-101.",
}


class TicketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.env = patch.dict(os.environ, {"APP_AUTH_SECRET": "secret-de-test-" * 4})
        cls.env.start()
        cls.dossier = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.base = str(Path(cls.dossier.name) / "maintenance.sqlite3")
        # MCP_TEST_DATABASE_URL permet de rejouer ces tests sur PostgreSQL.
        cls.service = ServiceMaintenance(os.getenv("MCP_TEST_DATABASE_URL") or cls.base)
        cls.service.initialiser()
        with socket.socket() as prise:
            prise.bind(("127.0.0.1", 0))
            port = prise.getsockname()[1]
        cls.serveur = uvicorn.Server(
            uvicorn.Config(
                creer_serveur(cls.service).streamable_http_app(),
                port=port,
                log_level="error",
            )
        )
        cls.fil = threading.Thread(target=cls.serveur.run, daemon=True)
        cls.fil.start()
        while not cls.serveur.started:
            time.sleep(0.05)
        cls.client = ClientMCP(f"http://127.0.0.1:{port}/mcp", delai_s=30)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.serveur.should_exit = True
        cls.fil.join(10)
        cls.dossier.cleanup()
        cls.env.stop()

    def _nombre(self) -> int:
        connexion = self.service._connexion()
        try:
            return self.service._lignes(
                connexion, "SELECT COUNT(*) AS n FROM mnt_tickets"
            )[0]["n"]
        finally:
            connexion.close()

    def _creer(self, jeton: str, principal: Principal = POMPES, **changements: str):
        return self.client.appeler(
            "create_ticket", {**TICKET, "approval_token": jeton, **changements}, principal
        )

    def _refus(self, jeton: str, principal: Principal = POMPES, **changements: str) -> None:
        avant = self._nombre()
        with self.assertRaises(OutilRefuse):
            self._creer(jeton, principal, **changements)
        self.assertEqual(self._nombre(), avant)

    def test_creation_refusee_sans_approbation(self) -> None:
        # Un jeton d'identité valide n'est pas une approbation.
        for jeton in ("", "faux.jeton", jeton_identite(POMPES)):
            with self.subTest(jeton=jeton[:8]):
                self._refus(jeton)

    def test_creation_refusee_apres_modification(self) -> None:
        jeton = jeton_approbation("tech_pompes", *TICKET.values())
        self._refus(jeton, title="Autre titre")
        self._refus(jeton, description="Autre description")
        self._refus(jeton, equipment_id="NV-P300")

    def test_jeton_d_un_autre_utilisateur_refuse(self) -> None:
        self._refus(jeton_approbation("tech_pompes", *TICKET.values()), COLLEGUE)

    def test_second_envoi_sans_doublon(self) -> None:
        avant = self._nombre()
        jeton = jeton_approbation("tech_pompes", *TICKET.values())
        premier, second = self._creer(jeton), self._creer(jeton)
        self.assertTrue(premier["nouveau"])
        self.assertFalse(second["nouveau"])
        self.assertEqual(premier["ticket_id"], second["ticket_id"])
        self.assertEqual(self._nombre(), avant + 1)

    def test_jeton_expire_refuse(self) -> None:
        jeton = jeton_approbation("tech_pompes", *TICKET.values())
        futur = time.time() + 3600
        with patch("src.acces.jetons.time.time", return_value=futur):
            self._refus(jeton)

    def test_droits_verifies_a_chaque_appel(self) -> None:
        for outil in ("get_equipment_history", "get_open_tickets"):
            self.assertTrue(
                self.client.appeler(outil, {"equipment_id": "NV-P300"}, POMPES)
            )
            with self.assertRaises(OutilRefuse):
                self.client.appeler(outil, {"equipment_id": "NV-P300"}, COMPRESSEURS)
        jeton = jeton_approbation("tech_compresseurs", *TICKET.values())
        self._refus(jeton, COMPRESSEURS)

    def test_serveur_absent_signale(self) -> None:
        with self.assertRaises(OutilIndisponible):
            ClientMCP("http://127.0.0.1:9/mcp", delai_s=5).appeler(
                "get_open_tickets", {"equipment_id": "NV-P200"}, POMPES
            )


if __name__ == "__main__":
    unittest.main()
