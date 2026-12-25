from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_REGISTRATION_GROUP = "grp_soustraitants"


@dataclass(frozen=True)
class StoredUser:
    user_id: str
    password_hash: str
    groups: frozenset[str]


class L2AccountStore:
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
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS l2_auth_accounts (
                        user_id TEXT PRIMARY KEY COLLATE NOCASE,
                        password_hash TEXT NOT NULL,
                        groups_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                connection.commit()
            finally:
                connection.close()
            self._initialized = True

    @staticmethod
    def _account_from_row(row: tuple[str, str, str] | None) -> StoredUser | None:
        if row is None:
            return None
        groups = json.loads(row[2])
        if groups != [DEFAULT_REGISTRATION_GROUP]:
            raise RuntimeError("The local L2 account has invalid access groups.")
        return StoredUser(
            user_id=row[0],
            password_hash=row[1],
            groups=frozenset(groups),
        )

    def get_account(self, user_id: str) -> StoredUser | None:
        self._ensure_initialized()
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT user_id, password_hash, groups_json
                FROM l2_auth_accounts
                WHERE user_id = ? COLLATE NOCASE
                """,
                (user_id,),
            ).fetchone()
        finally:
            connection.close()
        return self._account_from_row(row)

    def create_account(self, user_id: str, password_hash: str) -> StoredUser | None:
        self._ensure_initialized()
        connection = self._connect()
        try:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO l2_auth_accounts (
                        user_id, password_hash, groups_json, created_at
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        password_hash,
                        json.dumps([DEFAULT_REGISTRATION_GROUP]),
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
                if cursor.rowcount == 0:
                    return None
        finally:
            connection.close()
        return self.get_account(user_id)
