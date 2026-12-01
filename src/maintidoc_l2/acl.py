from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class Principal:
    user_id: str
    groups: frozenset[str]


class UserDirectory:
    def __init__(self, path: str | Path) -> None:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        users = raw.get("utilisateurs") if isinstance(raw, dict) else None
        if not isinstance(users, list) or not users:
            raise ValueError("config/utilisateurs.yaml must define users.")
        self._users: dict[str, frozenset[str]] = {}
        for item in users:
            if not isinstance(item, dict):
                raise ValueError("Each user entry must be a mapping.")
            user_id = item.get("utilisateur")
            groups = item.get("groupes")
            if (
                not isinstance(user_id, str)
                or not user_id.strip()
                or not isinstance(groups, list)
                or not groups
                or not all(isinstance(group, str) and group.strip() for group in groups)
            ):
                raise ValueError("Every configured user needs an ID and groups.")
            if user_id in self._users:
                raise ValueError(f"Duplicate configured user: {user_id}.")
            self._users[user_id] = frozenset(groups)

    def groups_for(self, user_id: str) -> frozenset[str] | None:
        return self._users.get(user_id)

    def users(self) -> tuple[str, ...]:
        return tuple(sorted(self._users))


def allowed_groups(principal: Principal) -> list[str]:
    groups = sorted(group.strip() for group in principal.groups if group.strip())
    if not principal.user_id.strip() or not groups:
        raise PermissionError("An authenticated user with access groups is required.")
    return groups


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class TokenService:
    def __init__(
        self,
        directory: UserDirectory,
        *,
        secret: str | None = None,
        passwords: dict[str, str] | None = None,
        ttl_seconds: int = 8 * 60 * 60,
    ) -> None:
        self.directory = directory
        self.secret = (secret if secret is not None else os.getenv("APP_AUTH_SECRET", "")).encode()
        self.passwords = passwords if passwords is not None else json.loads(
            os.getenv("MAINTIDOC_PASSWORDS_JSON", "{}")
        )
        self.ttl_seconds = ttl_seconds

    def issue(self, user_id: str, password: str) -> str:
        groups = self.directory.groups_for(user_id)
        expected = self.passwords.get(user_id)
        if (
            len(self.secret) < 32
            or not isinstance(expected, str)
            or not groups
            or not hmac.compare_digest(password.encode(), expected.encode())
        ):
            raise PermissionError("Identifiants invalides.")
        payload = _b64(
            json.dumps(
                {
                    "user_id": user_id,
                    "groups": sorted(groups),
                    "exp": int(time.time()) + self.ttl_seconds,
                },
                separators=(",", ":"),
                sort_keys=True,
            ).encode()
        )
        signature = hmac.new(self.secret, payload.encode(), hashlib.sha256).digest()
        return f"{payload}.{_b64(signature)}"

    def verify(self, token: str) -> Principal | None:
        try:
            body, signature = token.split(".", 1)
            supplied = _unb64(signature)
            expected = hmac.new(self.secret, body.encode(), hashlib.sha256).digest()
            payload: Any = json.loads(_unb64(body))
        except (ValueError, TypeError, json.JSONDecodeError):
            return None
        if (
            len(self.secret) < 32
            or not hmac.compare_digest(supplied, expected)
            or not isinstance(payload, dict)
            or not isinstance(payload.get("user_id"), str)
            or not isinstance(payload.get("groups"), list)
            or not all(isinstance(group, str) for group in payload["groups"])
            or not isinstance(payload.get("exp"), int)
            or payload["exp"] <= int(time.time())
        ):
            return None
        user_id = payload["user_id"]
        configured_groups = self.directory.groups_for(user_id)
        groups = frozenset(payload["groups"])
        if not configured_groups or not groups or not groups.issubset(configured_groups):
            return None
        return Principal(user_id, groups)


def is_authorized(principal: Principal, payload: dict[str, Any]) -> bool:
    groups = payload.get("access_groups")
    return (
        isinstance(groups, list)
        and all(isinstance(group, str) for group in groups)
        and bool(principal.groups.intersection(groups))
    )