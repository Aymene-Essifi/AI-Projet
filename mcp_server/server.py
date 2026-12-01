from __future__ import annotations

import hashlib
import json
import os
import uuid
from collections.abc import Callable, Mapping
from contextlib import closing
from typing import Any

from mcp.server.fastmcp import Context, FastMCP


class MCPAuthorizationError(PermissionError):
    """Raised when a user is not authorized for an equipment family."""


class ApprovalRequiredError(PermissionError):
    """Raised when a ticket draft has not been approved for its exact contents."""


class IdempotencyConflictError(ValueError):
    """Raised when an idempotency key is reused for different ticket contents."""


ConnectionFactory = Callable[[], Any]
PrincipalResolver = Callable[[Context], str]


class MCPServer:
    """PostgreSQL-backed MCP tools with authorization enforced at the server."""

    def __init__(
        self,
        database_url: str | None = None,
        connection_factory: ConnectionFactory | None = None,
    ) -> None:
        self.database_url = database_url or os.getenv("POSTGRES_URL")
        self._connection_factory = connection_factory
        if self._connection_factory is None and not self.database_url:
            raise ValueError("POSTGRES_URL or connection_factory is required.")

    def _connect(self) -> Any:
        if self._connection_factory is not None:
            return self._connection_factory()
        import psycopg2
        from psycopg2.extras import RealDictCursor

        return psycopg2.connect(
            self.database_url,
            cursor_factory=RealDictCursor,
        )

    @staticmethod
    def _is_sqlite(connection: Any) -> bool:
        return connection.__class__.__module__.startswith("sqlite3")

    def _execute(
        self,
        connection: Any,
        sql: str,
        parameters: tuple[Any, ...] = (),
    ) -> Any:
        placeholder = "?" if self._is_sqlite(connection) else "%s"
        return connection.cursor().execute(sql.replace("%s", placeholder), parameters)

    @staticmethod
    def _rows(cursor: Any) -> list[dict[str, Any]]:
        rows = cursor.fetchall()
        if not rows:
            return []
        if isinstance(rows[0], Mapping):
            return [dict(row) for row in rows]
        columns = [column[0] for column in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in rows]

    @staticmethod
    def _ticket_hash(
        equipment_id: str,
        intervention_id: str,
        title: str,
        description: str,
    ) -> str:
        payload = json.dumps(
            {
                "equipment_id": equipment_id,
                "intervention_id": intervention_id,
                "title": title,
                "description": description,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _authorize(
        self,
        connection: Any,
        user_id: str,
        equipment_id: str,
        permission_column: str,
    ) -> dict[str, Any]:
        if permission_column not in {
            "can_read_history",
            "can_create_ticket",
            "can_approve_ticket",
        }:
            raise ValueError("Unsupported permission.")
        cursor = self._execute(
            connection,
            f"""
            SELECT e.equipment_id, e.family_id, e.group_id
            FROM mcp_equipment AS e
            JOIN mcp_users AS u
              ON u.user_id = %s AND u.is_active = 1
            JOIN mcp_user_groups AS ug
              ON ug.user_id = u.user_id
            JOIN mcp_group_permissions AS gp
              ON gp.group_id = ug.group_id
             AND gp.equipment_family_id = e.family_id
             AND gp.{permission_column} = 1
            WHERE e.equipment_id = %s
            """,
            (user_id, equipment_id),
        )
        equipment = self._rows(cursor)
        if not equipment:
            exists = self._rows(
                self._execute(
                    connection,
                    "SELECT equipment_id FROM mcp_equipment WHERE equipment_id = %s",
                    (equipment_id,),
                )
            )
            if not exists:
                raise LookupError(f"Unknown equipment: {equipment_id}.")
            raise MCPAuthorizationError(
                f"User {user_id} is not authorized for {equipment_id}."
            )
        return equipment[0]

    def health(self) -> dict[str, str]:
        return {"status": "ok", "server": "maintidoc-mcp"}

    def get_equipment_history(
        self,
        user_id: str,
        equipment_id: str,
    ) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            equipment = self._authorize(
                connection, user_id, equipment_id, "can_read_history"
            )
            rows = self._rows(
                self._execute(
                    connection,
                    """
                    SELECT i.intervention_id, i.equipment_id, i.occurred_at,
                           i.alarm_code, i.summary, i.status,
                           i.reported_by_user_id
                    FROM mcp_interventions AS i
                    WHERE i.equipment_id = %s
                    ORDER BY i.occurred_at DESC, i.intervention_id DESC
                    """,
                    (equipment["equipment_id"],),
                )
            )
            connection.commit()
            return rows

    def get_open_tickets(
        self,
        user_id: str,
        equipment_id: str,
    ) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            equipment = self._authorize(
                connection, user_id, equipment_id, "can_read_history"
            )
            rows = self._rows(
                self._execute(
                    connection,
                    """
                    SELECT t.ticket_id, t.intervention_id, t.title, t.status,
                           t.created_by_user_id, t.created_at
                    FROM mcp_tickets AS t
                    JOIN mcp_interventions AS i
                      ON i.intervention_id = t.intervention_id
                    WHERE i.equipment_id = %s
                      AND t.status IN ('draft', 'pending_approval')
                    ORDER BY t.created_at, t.ticket_id
                    """,
                    (equipment["equipment_id"],),
                )
            )
            connection.commit()
            return rows

    def record_ticket_approval(
        self,
        user_id: str,
        equipment_id: str,
        intervention_id: str,
        title: str,
        description: str,
        approval_id: str,
    ) -> dict[str, str]:
        """Persist a human-approved exact draft after the graph interrupt resumes."""
        content_hash = self._ticket_hash(
            equipment_id, intervention_id, title, description
        )
        with closing(self._connect()) as connection:
            self._authorize(
                connection, user_id, equipment_id, "can_approve_ticket"
            )
            intervention = self._rows(
                self._execute(
                    connection,
                    """
                    SELECT intervention_id
                    FROM mcp_interventions
                    WHERE intervention_id = %s AND equipment_id = %s
                    """,
                    (intervention_id, equipment_id),
                )
            )
            if not intervention:
                raise LookupError(
                    f"Intervention {intervention_id} does not belong to {equipment_id}."
                )
            self._execute(
                connection,
                """
                INSERT INTO mcp_ticket_approvals
                    (approval_id, equipment_id, intervention_id, title,
                     description, content_hash, approved_by_user_id, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (approval_id) DO NOTHING
                """,
                (
                    approval_id,
                    equipment_id,
                    intervention_id,
                    title,
                    description,
                    content_hash,
                    user_id,
                ),
            )
            stored = self._rows(
                self._execute(
                    connection,
                    """
                    SELECT content_hash, approved_by_user_id
                    FROM mcp_ticket_approvals
                    WHERE approval_id = %s
                    """,
                    (approval_id,),
                )
            )
            if (
                not stored
                or stored[0]["content_hash"] != content_hash
                or stored[0]["approved_by_user_id"] != user_id
            ):
                raise IdempotencyConflictError(
                    "Approval ID is already bound to different ticket contents."
                )
            connection.commit()
        return {"approval_id": approval_id, "content_hash": content_hash}

    def create_ticket(
        self,
        user_id: str,
        equipment_id: str,
        intervention_id: str,
        title: str,
        description: str,
        approval_id: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        content_hash = self._ticket_hash(
            equipment_id, intervention_id, title, description
        )
        with closing(self._connect()) as connection:
            self._authorize(
                connection, user_id, equipment_id, "can_create_ticket"
            )
            existing = self._rows(
                self._execute(
                    connection,
                    """
                    SELECT ticket_id, intervention_id, title, description,
                           status, created_by_user_id, approved_by_user_id,
                           idempotency_key, content_hash
                    FROM mcp_tickets
                    WHERE idempotency_key = %s
                    """,
                    (idempotency_key,),
                )
            )
            if existing:
                if existing[0]["content_hash"] != content_hash:
                    raise IdempotencyConflictError(
                        "Idempotency key is already bound to different ticket contents."
                    )
                connection.commit()
                return existing[0]

            approval = self._rows(
                self._execute(
                    connection,
                    """
                    SELECT approval_id, equipment_id, intervention_id, title,
                           description, content_hash, approved_by_user_id
                    FROM mcp_ticket_approvals
                    WHERE approval_id = %s
                    """,
                    (approval_id,),
                )
            )
            if not approval or approval[0]["content_hash"] != content_hash:
                raise ApprovalRequiredError(
                    "Ticket contents do not match an approved draft."
                )
            intervention = self._rows(
                self._execute(
                    connection,
                    """
                    SELECT intervention_id
                    FROM mcp_interventions
                    WHERE intervention_id = %s AND equipment_id = %s
                    """,
                    (intervention_id, equipment_id),
                )
            )
            if not intervention:
                raise LookupError(
                    f"Intervention {intervention_id} does not belong to {equipment_id}."
                )

            ticket_id = f"TKT-{uuid.uuid4()}"
            self._execute(
                connection,
                """
                INSERT INTO mcp_tickets
                    (ticket_id, intervention_id, title, description, status,
                     created_by_user_id, approved_by_user_id, approval_note,
                     created_at, idempotency_key, content_hash)
                VALUES (%s, %s, %s, %s, 'approved', %s, %s,
                        'Approved draft contents verified by MCP server.',
                        CURRENT_TIMESTAMP, %s, %s)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                (
                    ticket_id,
                    intervention_id,
                    title,
                    description,
                    user_id,
                    approval[0]["approved_by_user_id"],
                    idempotency_key,
                    content_hash,
                ),
            )
            ticket = self._rows(
                self._execute(
                    connection,
                    """
                    SELECT ticket_id, intervention_id, title, description,
                           status, created_by_user_id, approved_by_user_id,
                           idempotency_key, content_hash
                    FROM mcp_tickets
                    WHERE idempotency_key = %s
                    """,
                    (idempotency_key,),
                )
            )
            if not ticket or ticket[0]["content_hash"] != content_hash:
                raise IdempotencyConflictError(
                    "Idempotency key is already bound to different ticket contents."
                )
            connection.commit()
            return ticket[0]


def create_mcp_app(
    service: MCPServer,
    principal_resolver: PrincipalResolver,
) -> FastMCP:
    """Create the MCP transport; identity comes from the authenticated session."""
    mcp = FastMCP("maintidoc-mcp")

    @mcp.tool()
    def get_equipment_history(equipment_id: str, ctx: Context) -> list[dict[str, Any]]:
        return service.get_equipment_history(
            principal_resolver(ctx), equipment_id
        )

    @mcp.tool()
    def get_open_tickets(equipment_id: str, ctx: Context) -> list[dict[str, Any]]:
        return service.get_open_tickets(principal_resolver(ctx), equipment_id)

    @mcp.tool()
    def approve_ticket_draft(
        equipment_id: str,
        intervention_id: str,
        title: str,
        description: str,
        approval_id: str,
        ctx: Context,
    ) -> dict[str, str]:
        return service.record_ticket_approval(
            principal_resolver(ctx),
            equipment_id,
            intervention_id,
            title,
            description,
            approval_id,
        )

    @mcp.tool()
    def create_ticket(
        equipment_id: str,
        intervention_id: str,
        title: str,
        description: str,
        approval_id: str,
        idempotency_key: str,
        ctx: Context,
    ) -> dict[str, Any]:
        return service.create_ticket(
            principal_resolver(ctx),
            equipment_id,
            intervention_id,
            title,
            description,
            approval_id,
            idempotency_key,
        )

    return mcp


def main() -> None:
    user_id = os.getenv("MCP_USER_ID")
    if not user_id:
        raise RuntimeError(
            "MCP_USER_ID must be set by the trusted launcher for this server process."
        )
    service = MCPServer()
    create_mcp_app(service, lambda _context: user_id).run(transport="stdio")


if __name__ == "__main__":
    main()
