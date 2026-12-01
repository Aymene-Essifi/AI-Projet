from __future__ import annotations

import unittest
from typing import Any

from langgraph.types import Command

from app.mcp_workflow import build_mcp_graph


class FakeMCPClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> Any:
        self.calls.append((name, arguments))
        if name == "create_ticket":
            return {"ticket_id": "TKT-TEST", "status": "approved"}
        return {"result": "ok"}


class UserScopedFakeMCPClient(FakeMCPClient):
    def __init__(self) -> None:
        super().__init__()
        self.user_calls: list[tuple[str, str, dict[str, Any]]] = []

    async def call_tool_as_user(
        self,
        name: str,
        arguments: dict[str, Any],
        user_id: str,
    ) -> Any:
        self.user_calls.append((name, user_id, arguments))
        return await self.call_tool(name, arguments)


class MCPWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_ticket_is_not_created_before_exact_user_approval(self) -> None:
        client = FakeMCPClient()
        graph = build_mcp_graph(client)
        config = {"configurable": {"thread_id": "approval-required"}}
        draft = {
            "equipment_id": "EQ-001",
            "intervention_id": "INT-002",
            "title": "Brouillon synthétique",
            "description": "Contenu à valider.",
        }

        paused = await graph.ainvoke(
            {
                "equipment_id": "EQ-001",
                "operations": ["get_equipment_history"],
                "ticket_draft": draft,
                "user_id": "USR-06",
                "groups": ["GRP-SUP"],
            },
            config,
        )
        self.assertIn("__interrupt__", paused)
        self.assertEqual([name for name, _ in client.calls], ["get_equipment_history"])

        completed = await graph.ainvoke(
            Command(
                resume={
                    "approved": True,
                    "approved_content": draft,
                }
            ),
            config,
        )
        self.assertEqual(completed["status"], "ticket_created")
        self.assertEqual(completed["ticket_result"]["ticket_id"], "TKT-TEST")
        self.assertEqual(completed["mcp_calls"], 3)
        self.assertEqual(
            [name for name, _ in client.calls],
            [
                "get_equipment_history",
                "approve_ticket_draft",
                "create_ticket",
            ],
        )
        self.assertTrue(
            all(
                "user_id" not in arguments and "groups" not in arguments
                for _, arguments in client.calls
            )
        )
        approval_arguments = client.calls[1][1]
        create_arguments = client.calls[2][1]
        self.assertEqual(
            approval_arguments["approval_id"],
            create_arguments["approval_id"],
        )
        self.assertEqual(
            create_arguments["idempotency_key"],
            completed["idempotency_key"],
        )

    async def test_changed_ticket_content_requires_a_new_interrupt_and_approval(self) -> None:
        client = FakeMCPClient()
        graph = build_mcp_graph(client)
        config = {"configurable": {"thread_id": "changed-draft"}}
        original = {
            "equipment_id": "EQ-001",
            "intervention_id": "INT-002",
            "title": "Titre initial",
            "description": "Texte initial.",
        }
        changed = {**original, "description": "Texte modifié."}

        await graph.ainvoke(
            {
                "equipment_id": "EQ-001",
                "operations": [],
                "ticket_draft": original,
            },
            config,
        )
        paused_again = await graph.ainvoke(
            Command(
                resume={
                    "approved": True,
                    "approved_content": changed,
                }
            ),
            config,
        )
        self.assertIn("__interrupt__", paused_again)
        prompt = paused_again["__interrupt__"][0].value
        self.assertEqual(prompt["ticket"], changed)
        self.assertEqual(client.calls, [])

        completed = await graph.ainvoke(
            Command(
                resume={
                    "approved": True,
                    "approved_content": changed,
                }
            ),
            config,
        )
        self.assertEqual(completed["status"], "ticket_created")
        self.assertEqual(
            [name for name, _ in client.calls],
            ["approve_ticket_draft", "create_ticket"],
        )

    async def test_denial_does_not_call_ticket_tools(self) -> None:
        client = FakeMCPClient()
        graph = build_mcp_graph(client)
        config = {"configurable": {"thread_id": "approval-denied"}}
        draft = {
            "equipment_id": "EQ-001",
            "intervention_id": "INT-002",
            "title": "Brouillon",
            "description": "À refuser.",
        }
        await graph.ainvoke(
            {
                "equipment_id": "EQ-001",
                "operations": [],
                "ticket_draft": draft,
            },
            config,
        )
        rejected = await graph.ainvoke(
            Command(resume={"approved": False}),
            config,
        )
        self.assertEqual(rejected["status"], "approval_rejected")
        self.assertEqual(client.calls, [])

    async def test_graph_rejects_a_plan_that_would_exceed_three_mcp_calls(self) -> None:
        client = FakeMCPClient()
        graph = build_mcp_graph(client)
        draft = {
            "equipment_id": "EQ-001",
            "intervention_id": "INT-002",
            "title": "Brouillon",
            "description": "Plan trop coûteux.",
        }
        result = await graph.ainvoke(
            {
                "equipment_id": "EQ-001",
                "operations": [
                    "get_equipment_history",
                    "get_open_tickets",
                ],
                "ticket_draft": draft,
            },
            {"configurable": {"thread_id": "call-limit"}},
        )
        self.assertEqual(result["status"], "mcp_call_limit_exceeded")
        self.assertEqual(result["mcp_calls"], 0)
        self.assertEqual(client.calls, [])

    async def test_approval_and_ticket_creation_use_separate_server_identities(self) -> None:
        client = UserScopedFakeMCPClient()
        graph = build_mcp_graph(client)
        config = {"configurable": {"thread_id": "separate-approver"}}
        draft = {
            "equipment_id": "EQ-001",
            "intervention_id": "INT-002",
            "title": "Brouillon synthétique",
            "description": "Contenu à valider.",
        }

        await graph.ainvoke(
            {
                "equipment_id": "EQ-001",
                "operations": [],
                "ticket_draft": draft,
                "user_id": "USR-01",
            },
            config,
        )
        completed = await graph.ainvoke(
            Command(
                resume={
                    "approved": True,
                    "approved_content": draft,
                    "approved_by_user_id": "USR-06",
                }
            ),
            config,
        )

        self.assertEqual(completed["status"], "ticket_created")
        self.assertEqual(
            [(name, user_id) for name, user_id, _ in client.user_calls],
            [
                ("approve_ticket_draft", "USR-06"),
                ("create_ticket", "USR-01"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
