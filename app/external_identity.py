from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.security import AuthenticatedPrincipal, authorized_group_ids


class ExternalIdentityConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class ExternalUser:
    user_id: str
    groups: frozenset[str]


class ExternalUserDirectory:
    def __init__(self, serialized_users: str) -> None:
        self._users_by_external_id: dict[str, ExternalUser] = {}
        self._groups_by_user_id: dict[str, frozenset[str]] = {}
        if not serialized_users.strip():
            return
        try:
            values: Any = json.loads(serialized_users)
        except json.JSONDecodeError as exc:
            raise ExternalIdentityConfigurationError(
                "ENTRA_USER_GROUPS_JSON must contain valid JSON."
            ) from exc
        if not isinstance(values, dict):
            raise ExternalIdentityConfigurationError(
                "ENTRA_USER_GROUPS_JSON must contain an object."
            )

        for external_id, value in values.items():
            if (
                not isinstance(external_id, str)
                or not external_id.strip()
                or not isinstance(value, dict)
                or set(value) != {"user_id", "groups"}
            ):
                raise ExternalIdentityConfigurationError(
                    "Each Entra mapping must contain user_id and groups."
                )
            user_id = value["user_id"]
            groups = value["groups"]
            if (
                not isinstance(user_id, str)
                or not user_id.strip()
                or not isinstance(groups, list)
                or not groups
                or not all(
                    isinstance(group, str) and group.strip()
                    for group in groups
                )
            ):
                raise ExternalIdentityConfigurationError(
                    "Entra user IDs and access groups are required."
                )
            user_id = user_id.strip()
            normalized_groups = frozenset(group.strip() for group in groups)
            if user_id in self._groups_by_user_id:
                raise ExternalIdentityConfigurationError(
                    f"Duplicate Entra user ID: {user_id}."
                )
            external_user = ExternalUser(user_id, normalized_groups)
            self._users_by_external_id[external_id.strip()] = external_user
            self._groups_by_user_id[user_id] = normalized_groups

    def principal_for_external_id(self, external_id: str) -> AuthenticatedPrincipal:
        external_user = self._users_by_external_id.get(external_id)
        if external_user is None:
            raise LookupError("The Entra identity is not mapped.")
        principal = AuthenticatedPrincipal(
            user_id=external_user.user_id,
            groups=external_user.groups,
        )
        authorized_group_ids(principal)
        return principal

    def groups_for_user_id(self, user_id: str) -> frozenset[str] | None:
        return self._groups_by_user_id.get(user_id)
