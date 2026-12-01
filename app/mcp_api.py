from __future__ import annotations

import asyncio
import sys
import threading
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from mcp.client.stdio import StdioServerParameters

from app.mcp_workflow import (
    MCPClient,
    MCPToolError,
    build_mcp_graph,
    connect_mcp_stdio,
    resume_with_approval,
)
from app.security import AuthenticatedPrincipal


class MCPBackendConfigurationError(RuntimeError):
    pass


MCPClientFactory = Callable[[], MCPClient]


class _UserScopedStdioClient:
    def __init__(self, database_url: str, project_root: Path) -> None:
        self._database_url = database_url
        self._project_root = project_root

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> Any:
        raise MCPToolError("MCP calls require a server-derived user identity.")

    async def call_tool_as_user(
        self,
        name: str,
        arguments: dict[str, Any],
        user_id: str,
    ) -> Any:
        if not user_id:
            raise MCPToolError("MCP calls require a server-derived user identity.")
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mcp_server.server"],
            env={
                "MCP_USER_ID": user_id,
                "POSTGRES_URL": self._database_url,
            },
            cwd=str(self._project_root),
        )
        async with connect_mcp_stdio(parameters) as client:
            return await client.call_tool(name, arguments)


class MCPWorkflowService:
    """Run the guarded MCP graph and bind pending approvals to their requester."""

    def __init__(
        self,
        database_url: str,
        *,
        checkpointer: Any | None = None,
        approver_group: str = "GRP-SUP",
        project_root: Path | None = None,
        client_factory: MCPClientFactory | None = None,
    ) -> None:
        self._database_url = database_url
        self._checkpointer = checkpointer or MemorySaver()
        self._approver_group = approver_group
        self._project_root = project_root or Path(__file__).resolve().parents[1]
        self._client_factory = client_factory or self._new_stdio_client
        self._thread_owners: dict[str, str] = {}
        self._thread_locks: dict[str, asyncio.Lock] = {}
        self._thread_guard = threading.Lock()

    def _ensure_configured(self) -> None:
        if not self._database_url.strip():
            raise MCPBackendConfigurationError(
                "POSTGRES_URL is required for MCP history and tickets."
            )

    def _new_stdio_client(self) -> MCPClient:
        return _UserScopedStdioClient(
            self._database_url,
            self._project_root,
        )

    def _new_graph(self) -> Any:
        client = self._client_factory()
        return build_mcp_graph(client, self._checkpointer)

    @staticmethod
    def _config(thread_id: str) -> dict[str, dict[str, str]]:
        return {"configurable": {"thread_id": thread_id}}

    async def get_equipment_context(
        self,
        principal: AuthenticatedPrincipal,
        equipment_id: str,
    ) -> dict[str, Any]:
        self._ensure_configured()
        thread_id = f"history-{uuid.uuid4()}"
        result = await self._new_graph().ainvoke(
            {
                "equipment_id": equipment_id,
                "operations": ["get_equipment_history", "get_open_tickets"],
                "user_id": principal.user_id,
            },
            self._config(thread_id),
        )
        mcp_results = result.get("mcp_results", {})
        if not isinstance(mcp_results, Mapping):
            raise MCPToolError("MCP returned an invalid history response.")
        return {
            "equipment_id": equipment_id,
            "history": mcp_results.get("get_equipment_history", []),
            "open_tickets": mcp_results.get("get_open_tickets", []),
            "status": result.get("status", "completed"),
        }

    async def start_ticket_draft(
        self,
        principal: AuthenticatedPrincipal,
        draft: dict[str, str],
    ) -> dict[str, Any]:
        self._ensure_configured()
        thread_id = str(uuid.uuid4())
        result = await self._new_graph().ainvoke(
            {
                "equipment_id": draft["equipment_id"],
                "operations": [],
                "ticket_draft": draft,
                "user_id": principal.user_id,
            },
            self._config(thread_id),
        )
        approval = self._approval_interrupt(result)
        if approval is None:
            return {
                "status": result.get("status", "failed"),
                "thread_id": None,
            }
        with self._thread_guard:
            self._thread_owners[thread_id] = principal.user_id
        return {
            "status": "approval_required",
            "thread_id": thread_id,
            "draft": approval.get("ticket"),
            "message": approval.get("message"),
            "requester_id": principal.user_id,
        }

    async def approve_ticket_draft(
        self,
        principal: AuthenticatedPrincipal,
        thread_id: str,
        approved_content: dict[str, str],
        approved: bool,
    ) -> dict[str, Any]:
        self._ensure_configured()
        lock = self._lock_for_thread(thread_id)
        async with lock:
            self._authorize_thread_access(principal, thread_id)
            if approved and self._approver_group not in principal.groups:
                raise PermissionError(
                    "Only an authorized approver can approve a ticket."
                )
            result = await resume_with_approval(
                self._new_graph(),
                thread_id,
                approved_content,
                approved,
                approved_by_user_id=principal.user_id if approved else None,
            )
            approval = self._approval_interrupt(result)
            if approval is not None:
                return {
                    "status": "approval_required",
                    "thread_id": thread_id,
                    "draft": approval.get("ticket"),
                    "message": approval.get("message"),
                }

            status = result.get("status", "failed")
            if status in {
                "ticket_created",
                "approval_rejected",
                "approval_round_limit_exceeded",
                "mcp_call_limit_exceeded",
            }:
                with self._thread_guard:
                    self._thread_owners.pop(thread_id, None)
            return {
                "status": status,
                "ticket": result.get("ticket_result"),
            }

    async def get_pending_ticket(
        self,
        principal: AuthenticatedPrincipal,
        thread_id: str,
    ) -> dict[str, Any]:
        self._ensure_configured()
        lock = self._lock_for_thread(thread_id)
        async with lock:
            self._authorize_thread_access(principal, thread_id)
            snapshot = await self._new_graph().aget_state(self._config(thread_id))
            state = snapshot.values
            draft = state.get("ticket_draft")
            if (
                state.get("status") != "approval_required"
                or not isinstance(draft, Mapping)
            ):
                raise LookupError("Unknown or expired ticket approval.")
            return {
                "status": "approval_required",
                "thread_id": thread_id,
                "draft": dict(draft),
                "requester_id": state.get("ticket_requester_id"),
            }

    def _lock_for_thread(self, thread_id: str) -> asyncio.Lock:
        with self._thread_guard:
            return self._thread_locks.setdefault(thread_id, asyncio.Lock())

    def _authorize_thread_access(
        self,
        principal: AuthenticatedPrincipal,
        thread_id: str,
    ) -> None:
        with self._thread_guard:
            owner_id = self._thread_owners.get(thread_id)
        if owner_id is None:
            raise LookupError("Unknown or expired ticket approval.")
        if (
            owner_id != principal.user_id
            and self._approver_group not in principal.groups
        ):
            raise PermissionError("This ticket approval belongs to another user.")

    @staticmethod
    def _approval_interrupt(
        result: Mapping[str, Any],
    ) -> Mapping[str, Any] | None:
        interrupts = result.get("__interrupt__", ())
        if not isinstance(interrupts, (list, tuple)) or not interrupts:
            return None
        value = getattr(interrupts[0], "value", None)
        return value if isinstance(value, Mapping) else None
