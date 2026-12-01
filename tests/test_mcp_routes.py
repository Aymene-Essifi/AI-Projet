from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.auth import hash_password
from app.main import create_app
from app.mcp_api import MCPWorkflowService
from app.retrieval import RetrievalIndex
from app.settings import Settings


class RouteFakeMCPClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> Any:
        raise AssertionError("MCP calls must include an authenticated identity.")

    async def call_tool_as_user(
        self,
        name: str,
        arguments: dict[str, Any],
        user_id: str,
    ) -> Any:
        self.calls.append((name, user_id, arguments))
        if name == "get_equipment_history":
            return [{"equipment_id": "EQ-001", "intervention_id": "INT-001"}]
        if name == "get_open_tickets":
            return []
        if name == "create_ticket":
            return {"ticket_id": "TKT-ROUTE", "status": "approved"}
        return {"status": "ok"}


class MCPRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        client = RouteFakeMCPClient()
        self.mcp_client = client
        workflow = MCPWorkflowService(
            "postgresql://unused-for-fake-client",
            client_factory=lambda: client,
        )
        users = [
            {
                "user_id": "USR-01",
                "password_hash": hash_password(
                    "technician-password",
                    iterations=100_000,
                ),
                "groups": ["GRP-PMP"],
            },
            {
                "user_id": "USR-06",
                "password_hash": hash_password(
                    "approver-password",
                    iterations=100_000,
                ),
                "groups": ["GRP-SUP"],
            },
        ]
        configuration = Settings(
            app_env="test",
            app_auth_secret="route-test-auth-secret-over-32-bytes",
            demo_users_json=json.dumps(users),
            postgres_url="postgresql://unused-for-fake-client",
            vlm_api_base_url="",
            vlm_model="",
            vlm_api_key="",
            vlm_max_image_bytes=None,
            vlm_max_context_chars=None,
            vlm_max_output_tokens=None,
        )
        index_path = Path(self.temporary_directory.name) / "route.sqlite"
        self.application = create_app(
            RetrievalIndex(index_path),
            configuration=configuration,
            mcp_workflow=workflow,
        )
        self.technician = TestClient(self.application)
        self.approver = TestClient(self.application)
        self._login(self.technician, "USR-01", "technician-password")
        self._login(self.approver, "USR-06", "approver-password")

    def tearDown(self) -> None:
        self.technician.close()
        self.approver.close()
        self.temporary_directory.cleanup()

    @staticmethod
    def _login(client: TestClient, user_id: str, password: str) -> None:
        response = client.post(
            "/auth/login",
            json={"user_id": user_id, "password": password},
        )
        if response.status_code != 200:
            raise AssertionError(response.text)

    def test_equipment_history_is_retrieved_as_logged_in_user(self) -> None:
        response = self.technician.get("/mcp/equipment/EQ-001")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["history"][0]["intervention_id"], "INT-001")
        self.assertEqual(
            [user_id for _, user_id, _ in self.mcp_client.calls],
            ["USR-01", "USR-01"],
        )

    def test_ticket_requires_supervisor_approval_before_creation(self) -> None:
        draft = {
            "equipment_id": "EQ-001",
            "intervention_id": "INT-001",
            "title": "Brouillon web",
            "description": "Description synthétique.",
        }
        pending = self.technician.post("/mcp/ticket-drafts", json=draft)

        self.assertEqual(pending.status_code, 200)
        self.assertEqual(pending.json()["status"], "approval_required")
        thread_id = pending.json()["thread_id"]
        loaded = self.approver.get(f"/mcp/ticket-drafts/{thread_id}")
        self.assertEqual(loaded.status_code, 200)
        self.assertEqual(loaded.json()["draft"], draft)
        approval_path = f"/mcp/ticket-drafts/{thread_id}/approval"
        approval_payload = {
            "approved": True,
            "approved_content": draft,
        }

        denied = self.technician.post(approval_path, json=approval_payload)
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.mcp_client.calls, [])

        completed = self.approver.post(approval_path, json=approval_payload)
        self.assertEqual(completed.status_code, 200)
        self.assertEqual(completed.json()["status"], "ticket_created")
        self.assertEqual(
            completed.json()["ticket"]["ticket_id"],
            "TKT-ROUTE",
        )
        self.assertEqual(
            [(name, user_id) for name, user_id, _ in self.mcp_client.calls],
            [
                ("approve_ticket_draft", "USR-06"),
                ("create_ticket", "USR-01"),
            ],
        )

    def test_ticket_routes_reject_extra_identity_fields(self) -> None:
        response = self.technician.post(
            "/mcp/ticket-drafts",
            json={
                "equipment_id": "EQ-001",
                "intervention_id": "INT-001",
                "title": "Brouillon",
                "description": "Description.",
                "user_id": "USR-06",
                "groups": ["GRP-SUP"],
            },
        )

        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
