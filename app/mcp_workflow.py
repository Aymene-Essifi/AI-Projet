from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any, Protocol, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

MAX_MCP_CALLS_PER_REQUEST = 3
MAX_APPROVAL_ROUNDS = 3
READ_TOOLS = {"get_equipment_history", "get_open_tickets"}
TICKET_FIELDS = {
    "equipment_id",
    "intervention_id",
    "title",
    "description",
}


class MCPClient(Protocol):
    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> Any: ...


class MCPToolError(RuntimeError):
    """Raised when an MCP server reports a tool-call failure."""


class MaintiDocGraphState(TypedDict, total=False):
    equipment_id: str
    operations: list[str]
    user_id: str
    ticket_draft: dict[str, str]
    ticket_requester_id: str
    approval_user_id: str
    approval_id: str
    idempotency_key: str
    approval_rounds: int
    approval_confirmed: bool
    mcp_calls: int
    mcp_results: dict[str, Any]
    ticket_result: dict[str, Any]
    status: str
    error: str


async def _call_tool_as_user(
    client: MCPClient,
    name: str,
    arguments: dict[str, Any],
    user_id: str | None,
) -> Any:
    call_tool_as_user = getattr(client, "call_tool_as_user", None)
    if user_id and callable(call_tool_as_user):
        return await call_tool_as_user(name, arguments, user_id)
    return await client.call_tool(name, arguments)


class ProtocolMCPClient:
    """Small async MCP client wrapper that preserves server errors."""

    def __init__(self, session: ClientSession) -> None:
        self._session = session

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> Any:
        result = await self._session.call_tool(name, arguments)
        if result.isError:
            details = "\n".join(
                item.text
                for item in result.content
                if getattr(item, "text", None)
            )
            raise MCPToolError(f"MCP tool {name!r} failed: {details}")

        structured = getattr(result, "structuredContent", None)
        if structured is not None:
            if isinstance(structured, Mapping) and set(structured) == {"result"}:
                return structured["result"]
            return structured

        text = "\n".join(
            item.text
            for item in result.content
            if getattr(item, "text", None)
        )
        if not text:
            return None
        try:
            decoded = json.loads(text)
        except json.JSONDecodeError:
            return text
        if isinstance(decoded, Mapping) and set(decoded) == {"result"}:
            return decoded["result"]
        return decoded


@asynccontextmanager
async def connect_mcp_stdio(
    parameters: StdioServerParameters,
) -> AsyncIterator[ProtocolMCPClient]:
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            yield ProtocolMCPClient(session)


def _normalize_ticket_draft(value: Any) -> dict[str, str]:
    if not isinstance(value, Mapping) or set(value) != TICKET_FIELDS:
        raise ValueError(
            "ticket_draft must contain exactly equipment_id, intervention_id, "
            "title, and description."
        )
    if not all(isinstance(value[field], str) and value[field] for field in TICKET_FIELDS):
        raise ValueError("Ticket fields must be non-empty strings.")
    return {field: value[field] for field in sorted(TICKET_FIELDS)}


def _new_approval_id() -> str:
    return str(uuid.uuid4())


def _new_idempotency_key() -> str:
    return str(uuid.uuid4())


def build_mcp_graph(
    client: MCPClient,
    checkpointer: Any | None = None,
) -> Any:
    """Build the bounded MCP workflow with a human approval interrupt."""

    async def gather_context(
        state: MaintiDocGraphState,
    ) -> dict[str, Any]:
        equipment_id = state.get("equipment_id", "")
        operations = state.get("operations", [])
        if not isinstance(equipment_id, str) or not equipment_id:
            raise ValueError("equipment_id is required.")
        if len(set(operations)) != len(operations):
            raise ValueError("Duplicate MCP operations are not allowed.")
        unknown = set(operations) - READ_TOOLS
        if unknown:
            raise ValueError(f"Unsupported MCP operations: {sorted(unknown)}.")
        draft = (
            _normalize_ticket_draft(state["ticket_draft"])
            if "ticket_draft" in state
            else None
        )
        planned_calls = len(operations) + (2 if draft is not None else 0)
        if planned_calls > MAX_MCP_CALLS_PER_REQUEST:
            return {
                "mcp_calls": 0,
                "mcp_results": {},
                "status": "mcp_call_limit_exceeded",
                "error": (
                    f"Request requires {planned_calls} MCP calls; "
                    f"the limit is {MAX_MCP_CALLS_PER_REQUEST}."
                ),
            }

        results: dict[str, Any] = {}
        calls = 0
        for operation in operations:
            if calls >= MAX_MCP_CALLS_PER_REQUEST:
                return {
                    "mcp_calls": calls,
                    "mcp_results": results,
                    "status": "mcp_call_limit_exceeded",
                }
            results[operation] = await _call_tool_as_user(
                client,
                operation,
                {"equipment_id": equipment_id},
                state.get("user_id"),
            )
            calls += 1

        update: dict[str, Any] = {
            "mcp_calls": calls,
            "mcp_results": results,
            "status": "approval_required" if draft is not None else "completed",
        }
        if draft is not None:
            update["ticket_draft"] = draft
            requester_id = state.get("user_id")
            if isinstance(requester_id, str) and requester_id:
                update["ticket_requester_id"] = requester_id
            update["approval_id"] = _new_approval_id()
            update["idempotency_key"] = _new_idempotency_key()
            update["approval_rounds"] = 0
        return update

    async def request_approval(
        state: MaintiDocGraphState,
    ) -> dict[str, Any]:
        draft = _normalize_ticket_draft(state["ticket_draft"])
        decision = interrupt(
            {
                "type": "ticket_approval",
                "ticket": draft,
                "message": "Vérifiez et approuvez ce contenu exact avant création.",
            }
        )
        if not isinstance(decision, Mapping) or decision.get("approved") is not True:
            return {"status": "approval_rejected", "approval_confirmed": False}

        approval_user_id = decision.get(
            "approved_by_user_id",
            state.get("approval_user_id", state.get("user_id")),
        )
        if approval_user_id is not None and (
            not isinstance(approval_user_id, str) or not approval_user_id
        ):
            raise ValueError("An authenticated approver ID is required.")
        approved_content = _normalize_ticket_draft(
            decision.get("approved_content")
        )
        if approved_content != draft:
            rounds = state.get("approval_rounds", 0) + 1
            if rounds >= MAX_APPROVAL_ROUNDS:
                return {
                    "status": "approval_round_limit_exceeded",
                    "approval_confirmed": False,
                }
            return {
                "ticket_draft": approved_content,
                "approval_id": _new_approval_id(),
                "idempotency_key": _new_idempotency_key(),
                "approval_rounds": rounds,
                "approval_confirmed": False,
                "status": "approval_required",
            }
        update = {
            "approval_confirmed": True,
            "status": "approved",
        }
        if isinstance(approval_user_id, str):
            update["approval_user_id"] = approval_user_id
        return update

    async def record_approval(
        state: MaintiDocGraphState,
    ) -> dict[str, Any]:
        if state.get("mcp_calls", 0) >= MAX_MCP_CALLS_PER_REQUEST:
            return {"status": "mcp_call_limit_exceeded"}
        draft = state["ticket_draft"]
        result = await _call_tool_as_user(
            client,
            "approve_ticket_draft",
            {
                **draft,
                "approval_id": state["approval_id"],
            },
            state.get("approval_user_id", state.get("user_id")),
        )
        return {
            "approval_receipt": result,
            "mcp_calls": state.get("mcp_calls", 0) + 1,
        }

    async def create_approved_ticket(
        state: MaintiDocGraphState,
    ) -> dict[str, Any]:
        if state.get("mcp_calls", 0) >= MAX_MCP_CALLS_PER_REQUEST:
            return {"status": "mcp_call_limit_exceeded"}
        draft = state["ticket_draft"]
        result = await _call_tool_as_user(
            client,
            "create_ticket",
            {
                **draft,
                "approval_id": state["approval_id"],
                "idempotency_key": state["idempotency_key"],
            },
            state.get("ticket_requester_id", state.get("user_id")),
        )
        return {
            "ticket_result": result,
            "mcp_calls": state.get("mcp_calls", 0) + 1,
            "status": "ticket_created",
        }

    builder = StateGraph(MaintiDocGraphState)
    builder.add_node("gather_context", gather_context)
    builder.add_node("request_approval", request_approval)
    builder.add_node("record_approval", record_approval)
    builder.add_node("create_ticket", create_approved_ticket)
    builder.add_edge(START, "gather_context")

    def after_gather(state: MaintiDocGraphState) -> str:
        if state.get("status") == "approval_required":
            return "request_approval"
        return END

    def after_approval(state: MaintiDocGraphState) -> str:
        if state.get("approval_confirmed") is True:
            return "record_approval"
        if state.get("status") == "approval_required":
            return "request_approval"
        return END

    builder.add_conditional_edges(
        "gather_context",
        after_gather,
        {"request_approval": "request_approval", END: END},
    )
    builder.add_conditional_edges(
        "request_approval",
        after_approval,
        {
            "request_approval": "request_approval",
            "record_approval": "record_approval",
            END: END,
        },
    )
    builder.add_edge("record_approval", "create_ticket")
    builder.add_edge("create_ticket", END)
    return builder.compile(checkpointer=checkpointer or MemorySaver())


async def resume_with_approval(
    graph: Any,
    thread_id: str,
    approved_content: dict[str, str],
    approved: bool,
    approved_by_user_id: str | None = None,
) -> dict[str, Any]:
    resume_payload: dict[str, Any] = {
        "approved": approved,
        "approved_content": approved_content,
    }
    if approved_by_user_id is not None:
        resume_payload["approved_by_user_id"] = approved_by_user_id
    return await graph.ainvoke(
        Command(resume=resume_payload),
        config={"configurable": {"thread_id": thread_id}},
    )
