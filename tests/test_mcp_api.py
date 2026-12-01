from __future__ import annotations

import unittest
from typing import Any

from app.mcp_api import MCPWorkflowService
from app.security import AuthenticatedPrincipal


class FakeScopedMCPClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> Any:
        raise AssertionError("MCP calls must include a scoped user identity.")

    async def call_tool_as_user(
        self,
        name: str,
        arguments: dict[str, Any],
        user_id: str,
    ) -> Any:
        self.calls.append((name, user_id, arguments))
        if name == "get_equipment_history":
            return [{"intervention_id": "INT-001", "equipment_id": "EQ-001"}]
        if name == "get_open_tickets":
            return [{"ticket_id": "TKT-001", "status": "pending_approval"}]
        if name == "create_ticket":
            return {"ticket_id": "TKT-NEW", "status": "approved"}
        return {"status": "ok"}


class MCPWorkflowServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.client = FakeScopedMCPClient()
        self.service = MCPWorkflowService(
            "postgresql://unused-for-fake-client",
            client_factory=lambda: self.client,
        )
        self.technician = AuthenticatedPrincipal(
            "USR-01",
            frozenset({"GRP-PMP"}),
        )
        self.approver = AuthenticatedPrincipal(
            "USR-06",
            frozenset({"GRP-SUP"}),
        )
        self.draft = {
            "equipment_id": "EQ-001",
            "intervention_id": "INT-001",
            "title": "Brouillon de démonstration",
            "description": "Description synthétique à approuver.",
        }

    async def test_history_calls_are_scoped_to_authenticated_user(self) -> None:
        result = await self.service.get_equipment_context(
            self.technician,
            "EQ-001",
        )

        self.assertEqual(len(result["history"]), 1)
        self.assertEqual(len(result["open_tickets"]), 1)
        self.assertEqual(
            [user_id for _, user_id, _ in self.client.calls],
            ["USR-01", "USR-01"],
        )

    async def test_ticket_requires_approver_and_creates_as_requester(self) -> None:
        pending = await self.service.start_ticket_draft(
            self.technician,
            self.draft,
        )
        self.assertEqual(pending["status"], "approval_required")
        self.assertTrue(pending["thread_id"])
        loaded = await self.service.get_pending_ticket(
            self.approver,
            pending["thread_id"],
        )
        self.assertEqual(loaded["draft"], self.draft)

        with self.assertRaises(PermissionError):
            await self.service.approve_ticket_draft(
                self.technician,
                pending["thread_id"],
                self.draft,
                True,
            )
        with self.assertRaises(PermissionError):
            await self.service.approve_ticket_draft(
                AuthenticatedPrincipal("USR-02", frozenset({"GRP-PMP"})),
                pending["thread_id"],
                self.draft,
                True,
            )

        completed = await self.service.approve_ticket_draft(
            self.approver,
            pending["thread_id"],
            self.draft,
            True,
        )
        self.assertEqual(completed["status"], "ticket_created")
        self.assertEqual(completed["ticket"]["ticket_id"], "TKT-NEW")
        self.assertEqual(
            [(name, user_id) for name, user_id, _ in self.client.calls],
            [
                ("approve_ticket_draft", "USR-06"),
                ("create_ticket", "USR-01"),
            ],
        )

    async def test_unknown_thread_cannot_be_resumed(self) -> None:
        with self.assertRaises(LookupError):
            await self.service.approve_ticket_draft(
                self.approver,
                "unknown-thread",
                self.draft,
                True,
            )
        self.assertEqual(self.client.calls, [])

    async def test_missing_database_url_is_reported(self) -> None:
        service = MCPWorkflowService("")
        with self.assertRaisesRegex(RuntimeError, "POSTGRES_URL"):
            await service.get_equipment_context(self.technician, "EQ-001")


if __name__ == "__main__":
    unittest.main()
