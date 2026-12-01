from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from mcp_server.server import (
    ApprovalRequiredError,
    IdempotencyConflictError,
    MCPAuthorizationError,
    MCPServer,
)


ROOT = Path(__file__).resolve().parents[1]


class MCPServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "mcp.sqlite"
        connection = sqlite3.connect(self.database_path)
        connection.executescript(
            (ROOT / "data" / "mcp_seed.sql").read_text(encoding="utf-8")
        )
        connection.executescript(
            """
            ALTER TABLE mcp_tickets ADD COLUMN description TEXT NOT NULL DEFAULT '';
            ALTER TABLE mcp_tickets ADD COLUMN idempotency_key TEXT;
            ALTER TABLE mcp_tickets ADD COLUMN content_hash TEXT;
            CREATE UNIQUE INDEX uq_mcp_tickets_idempotency_key
                ON mcp_tickets (idempotency_key);
            CREATE TABLE mcp_ticket_approvals (
                approval_id TEXT PRIMARY KEY,
                equipment_id TEXT NOT NULL,
                intervention_id TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                approved_by_user_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        connection.commit()
        connection.close()
        self.server = MCPServer(
            connection_factory=lambda: sqlite3.connect(self.database_path)
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_history_returns_data_only_for_authorized_family(self) -> None:
        history = self.server.get_equipment_history("USR-01", "EQ-001")
        self.assertTrue(history)
        self.assertTrue(all(item["equipment_id"] == "EQ-001" for item in history))
        with self.assertRaises(MCPAuthorizationError):
            self.server.get_equipment_history("USR-03", "EQ-001")

    def test_open_ticket_query_enforces_server_side_permission(self) -> None:
        tickets = self.server.get_open_tickets("USR-01", "EQ-001")
        self.assertTrue(all(ticket["status"] in {"draft", "pending_approval"} for ticket in tickets))
        with self.assertRaises(MCPAuthorizationError):
            self.server.get_open_tickets("USR-03", "EQ-001")

    def test_ticket_creation_requires_exact_prior_approval(self) -> None:
        arguments = {
            "user_id": "USR-01",
            "equipment_id": "EQ-001",
            "intervention_id": "INT-002",
            "title": "Brouillon de test",
            "description": "Description exacte approuvée.",
            "approval_id": "approval-test-1",
            "idempotency_key": "idempotency-test-1",
        }
        with self.assertRaises(ApprovalRequiredError):
            self.server.create_ticket(**arguments)
        connection = sqlite3.connect(self.database_path)
        count = connection.execute(
            "SELECT COUNT(*) FROM mcp_tickets WHERE idempotency_key = ?",
            (arguments["idempotency_key"],),
        ).fetchone()[0]
        connection.close()
        self.assertEqual(count, 0)

        self.server.record_ticket_approval(
            "USR-06",
            arguments["equipment_id"],
            arguments["intervention_id"],
            arguments["title"],
            arguments["description"],
            arguments["approval_id"],
        )
        changed_arguments = {
            **arguments,
            "description": "Contenu modifié après approbation.",
        }
        with self.assertRaises(ApprovalRequiredError):
            self.server.create_ticket(**changed_arguments)
        created = self.server.create_ticket(**arguments)
        self.assertEqual(created["status"], "approved")
        self.assertEqual(created["approved_by_user_id"], "USR-06")

    def test_idempotency_returns_existing_ticket_and_rejects_changed_content(self) -> None:
        arguments = {
            "user_id": "USR-01",
            "equipment_id": "EQ-001",
            "intervention_id": "INT-002",
            "title": "Ticket idempotent",
            "description": "Contenu approuvé.",
            "approval_id": "approval-test-2",
            "idempotency_key": "idempotency-test-2",
        }
        self.server.record_ticket_approval(
            "USR-06",
            arguments["equipment_id"],
            arguments["intervention_id"],
            arguments["title"],
            arguments["description"],
            arguments["approval_id"],
        )
        first = self.server.create_ticket(**arguments)
        second = self.server.create_ticket(**arguments)
        self.assertEqual(first["ticket_id"], second["ticket_id"])

        with self.assertRaises(IdempotencyConflictError):
            self.server.create_ticket(
                **{**arguments, "title": "Ticket différent"}
            )

        connection = sqlite3.connect(self.database_path)
        count = connection.execute(
            "SELECT COUNT(*) FROM mcp_tickets WHERE idempotency_key = ?",
            (arguments["idempotency_key"],),
        ).fetchone()[0]
        connection.close()
        self.assertEqual(count, 1)

    def test_approval_and_ticket_creation_enforce_authorization(self) -> None:
        with self.assertRaises(MCPAuthorizationError):
            self.server.record_ticket_approval(
                "USR-01",
                "EQ-001",
                "INT-002",
                "Ticket",
                "Description",
                "approval-forbidden",
            )
        with self.assertRaises(MCPAuthorizationError):
            self.server.create_ticket(
                "USR-03",
                "EQ-001",
                "INT-002",
                "Ticket",
                "Description",
                "approval-forbidden",
                "key-forbidden",
            )

    def test_registered_tools_do_not_accept_user_identity_from_arguments(self) -> None:
        from mcp_server.server import create_mcp_app

        mcp = create_mcp_app(self.server, lambda _context: "USR-01")
        tools = mcp._tool_manager.list_tools()
        self.assertEqual(
            {tool.name for tool in tools},
            {
                "get_equipment_history",
                "get_open_tickets",
                "approve_ticket_draft",
                "create_ticket",
            },
        )
        for tool in tools:
            self.assertNotIn("user_id", tool.parameters["properties"])


if __name__ == "__main__":
    unittest.main()
