from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


ASSIGNABLE_GROUPS = frozenset({"GRP-CMP", "GRP-PMP"})


@dataclass(frozen=True)
class StoredAccount:
    user_id: str
    password_hash: str
    groups: frozenset[str]


@dataclass(frozen=True)
class PendingRegistration:
    request_id: str
    user_id: str
    requested_groups: tuple[str, ...]
    created_at: str


class AuthAccountStore:
    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self._initialization_lock = threading.Lock()
        self._initialized = False

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.database_path, timeout=10)

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        with self._initialization_lock:
            if self._initialized:
                return
            connection = self._connect()
            try:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS auth_accounts (
                        user_id TEXT PRIMARY KEY COLLATE NOCASE,
                        password_hash TEXT NOT NULL,
                        groups_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS auth_registration_requests (
                        request_id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL COLLATE NOCASE UNIQUE,
                        password_hash TEXT NOT NULL,
                        requested_groups_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    """
                )
            finally:
                connection.close()
            self._initialized = True

    @staticmethod
    def _groups_from_json(value: str) -> frozenset[str]:
        groups = json.loads(value)
        if (
            not isinstance(groups, list)
            or not groups
            or not all(isinstance(group, str) and group in ASSIGNABLE_GROUPS for group in groups)
        ):
            raise RuntimeError("The local authentication database has invalid groups.")
        return frozenset(groups)

    def get_account(self, user_id: str) -> StoredAccount | None:
        self._ensure_initialized()
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT user_id, password_hash, groups_json
                FROM auth_accounts
                WHERE user_id = ? COLLATE NOCASE
                """,
                (user_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        return StoredAccount(
            user_id=row[0],
            password_hash=row[1],
            groups=self._groups_from_json(row[2]),
        )

    def has_account(self, user_id: str) -> bool:
        return self.get_account(user_id) is not None

    def submit_registration(
        self,
        user_id: str,
        password_hash: str,
        requested_groups: list[str],
    ) -> bool:
        groups = sorted(set(requested_groups))
        if not groups or not set(groups).issubset(ASSIGNABLE_GROUPS):
            raise ValueError("Registration groups are invalid.")
        self._ensure_initialized()
        connection = self._connect()
        try:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                account_exists = connection.execute(
                    "SELECT 1 FROM auth_accounts WHERE user_id = ? COLLATE NOCASE",
                    (user_id,),
                ).fetchone()
                request_exists = connection.execute(
                    """
                    SELECT 1 FROM auth_registration_requests
                    WHERE user_id = ? COLLATE NOCASE
                    """,
                    (user_id,),
                ).fetchone()
                if account_exists or request_exists:
                    return False
                connection.execute(
                    """
                    INSERT INTO auth_registration_requests (
                        request_id, user_id, password_hash,
                        requested_groups_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        secrets.token_urlsafe(24),
                        user_id,
                        password_hash,
                        json.dumps(groups),
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
            return True
        finally:
            connection.close()

    def list_pending_registrations(self) -> list[PendingRegistration]:
        self._ensure_initialized()
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT request_id, user_id, requested_groups_json, created_at
                FROM auth_registration_requests
                ORDER BY created_at, request_id
                """
            ).fetchall()
        finally:
            connection.close()
        return [
            PendingRegistration(
                request_id=row[0],
                user_id=row[1],
                requested_groups=tuple(sorted(self._groups_from_json(row[2]))),
                created_at=row[3],
            )
            for row in rows
        ]

    def get_pending_registration(self, request_id: str) -> PendingRegistration | None:
        return next(
            (
                request
                for request in self.list_pending_registrations()
                if request.request_id == request_id
            ),
            None,
        )

    def approve_registration(
        self,
        request_id: str,
        groups: list[str],
    ) -> StoredAccount | None:
        assigned_groups = sorted(set(groups))
        if not assigned_groups or not set(assigned_groups).issubset(ASSIGNABLE_GROUPS):
            raise ValueError("Assigned groups are invalid.")
        self._ensure_initialized()
        connection = self._connect()
        try:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    """
                    SELECT user_id, password_hash
                    FROM auth_registration_requests
                    WHERE request_id = ?
                    """,
                    (request_id,),
                ).fetchone()
                if row is None:
                    return None
                created_at = datetime.now(timezone.utc).isoformat()
                connection.execute(
                    """
                    INSERT INTO auth_accounts (
                        user_id, password_hash, groups_json, created_at
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (row[0], row[1], json.dumps(assigned_groups), created_at),
                )
                connection.execute(
                    "DELETE FROM auth_registration_requests WHERE request_id = ?",
                    (request_id,),
                )
            return StoredAccount(
                user_id=row[0],
                password_hash=row[1],
                groups=frozenset(assigned_groups),
            )
        finally:
            connection.close()

    def reject_registration(self, request_id: str) -> bool:
        self._ensure_initialized()
        connection = self._connect()
        try:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM auth_registration_requests WHERE request_id = ?",
                    (request_id,),
                )
                return cursor.rowcount > 0
        finally:
            connection.close()
