from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Any

from app.auth_store import AuthAccountStore, StoredAccount
from app.external_identity import ExternalUserDirectory
from app.security import AuthenticatedPrincipal, authorized_group_ids


SESSION_COOKIE_NAME = "maintidoc_session"
SESSION_TTL_SECONDS = 8 * 60 * 60
_PASSWORD_HASH_ALGORITHM = "pbkdf2_sha256"
_MIN_PASSWORD_ITERATIONS = 100_000
_DEFAULT_PASSWORD_ITERATIONS = 260_000


class AuthenticationConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class DemoUser:
    user_id: str
    password_hash: str
    groups: frozenset[str]


def hash_password(
    password: str,
    *,
    iterations: int = _DEFAULT_PASSWORD_ITERATIONS,
) -> str:
    if len(password) < 12:
        raise ValueError("Demo passwords must contain at least 12 characters.")
    if iterations < _MIN_PASSWORD_ITERATIONS:
        raise ValueError(
            f"Password hashing iterations must be at least {_MIN_PASSWORD_ITERATIONS}."
        )
    salt = os.urandom(18)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return "$".join(
        (
            _PASSWORD_HASH_ALGORITHM,
            str(iterations),
            _encode_base64(salt),
            _encode_base64(digest),
        )
    )


def _encode_base64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode_base64(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.b64decode(
        value + padding,
        altchars=b"-_",
        validate=True,
    )


def _parse_password_hash(value: str) -> tuple[int, bytes, bytes]:
    try:
        algorithm, raw_iterations, raw_salt, raw_digest = value.split("$")
        iterations = int(raw_iterations)
        salt = _decode_base64(raw_salt)
        digest = _decode_base64(raw_digest)
    except (ValueError, binascii.Error) as exc:
        raise AuthenticationConfigurationError(
            "A configured demo password hash is invalid."
        ) from exc
    if (
        algorithm != _PASSWORD_HASH_ALGORITHM
        or iterations < _MIN_PASSWORD_ITERATIONS
        or len(salt) < 16
        or len(digest) != hashlib.sha256().digest_size
    ):
        raise AuthenticationConfigurationError(
            "A configured demo password hash is invalid."
        )
    return iterations, salt, digest


def verify_password_hash(password_hash: str, password: str) -> bool:
    iterations, salt, expected_digest = _parse_password_hash(password_hash)
    actual_digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual_digest, expected_digest)


def _load_demo_users(serialized_users: str) -> dict[str, DemoUser]:
    try:
        values = json.loads(serialized_users)
    except json.JSONDecodeError as exc:
        raise AuthenticationConfigurationError(
            "DEMO_USERS_JSON must contain a JSON array."
        ) from exc
    if not isinstance(values, list) or not values:
        raise AuthenticationConfigurationError(
            "DEMO_USERS_JSON must contain at least one demo user."
        )

    users: dict[str, DemoUser] = {}
    for value in values:
        if not isinstance(value, dict) or set(value) != {
            "user_id",
            "password_hash",
            "groups",
        }:
            raise AuthenticationConfigurationError(
                "Each demo user must contain user_id, password_hash, and groups."
            )
        user_id = value["user_id"]
        password_hash_value = value["password_hash"]
        groups = value["groups"]
        if (
            not isinstance(user_id, str)
            or not user_id.strip()
            or not isinstance(password_hash_value, str)
            or not isinstance(groups, list)
            or not groups
            or not all(isinstance(group, str) and group.strip() for group in groups)
        ):
            raise AuthenticationConfigurationError(
                "Demo user IDs, password hashes, and access groups are required."
            )
        user_id = user_id.strip()
        groups = [group.strip() for group in groups]
        _parse_password_hash(password_hash_value)
        if user_id in users:
            raise AuthenticationConfigurationError(
                f"Duplicate demo user ID: {user_id}."
            )
        users[user_id] = DemoUser(
            user_id=user_id,
            password_hash=password_hash_value,
            groups=frozenset(groups),
        )
    return users


class DemoAuthenticator:
    """Local demo login with server-owned groups and signed session cookies."""

    def __init__(
        self,
        secret: str,
        serialized_users: str,
        *,
        external_user_directory: ExternalUserDirectory | None = None,
        account_store: AuthAccountStore | None = None,
    ) -> None:
        self._secret = secret.encode("utf-8")
        self._users: dict[str, DemoUser] = {}
        self._external_user_directory = external_user_directory
        self._account_store = account_store
        self._secret_error: AuthenticationConfigurationError | None = None
        self._demo_configuration_error: AuthenticationConfigurationError | None = None
        if not secret.strip():
            self._secret_error = AuthenticationConfigurationError(
                "APP_AUTH_SECRET is required."
            )
        elif len(self._secret) < 32:
            self._secret_error = AuthenticationConfigurationError(
                "APP_AUTH_SECRET must contain at least 32 bytes."
            )
        try:
            self._users = _load_demo_users(serialized_users)
        except AuthenticationConfigurationError as exc:
            self._demo_configuration_error = exc

    def _ensure_secret(self) -> None:
        if self._secret_error is not None:
            raise self._secret_error

    def _ensure_configured(self) -> None:
        self._ensure_secret()
        if self._demo_configuration_error is not None:
            raise self._demo_configuration_error
        if not self._users:
            raise AuthenticationConfigurationError(
                "At least one demo user must be configured."
            )

    def ensure_registration_admin(self) -> None:
        self._ensure_configured()
        if not any("GRP-SUP" in user.groups for user in self._users.values()):
            raise AuthenticationConfigurationError(
                "A GRP-SUP account must be configured before registration is enabled."
            )

    def set_account_store(self, account_store: AuthAccountStore) -> None:
        if self._account_store is not None and self._account_store is not account_store:
            raise ValueError("An account store is already configured.")
        self._account_store = account_store

    def _configured_user(self, user_id: str) -> DemoUser | None:
        user = self._users.get(user_id)
        if user is not None or self._account_store is None:
            return user
        account: StoredAccount | None = self._account_store.get_account(user_id)
        if account is None:
            return None
        return DemoUser(
            user_id=account.user_id,
            password_hash=account.password_hash,
            groups=account.groups,
        )

    def has_user(self, user_id: str) -> bool:
        if any(configured_id.casefold() == user_id.casefold() for configured_id in self._users):
            return True
        return (
            self._account_store is not None
            and self._account_store.has_account(user_id)
        )

    def authenticate(
        self,
        user_id: str,
        password: str,
    ) -> tuple[str, AuthenticatedPrincipal] | None:
        self._ensure_configured()
        user = self._configured_user(user_id)
        if user is None:
            hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                b"maintidoc-demo-dummy-salt",
                _DEFAULT_PASSWORD_ITERATIONS,
            )
            return None

        iterations, salt, expected_digest = _parse_password_hash(user.password_hash)
        actual_digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            iterations,
        )
        if not hmac.compare_digest(actual_digest, expected_digest):
            return None
        principal = AuthenticatedPrincipal(
            user_id=user.user_id,
            groups=user.groups,
        )
        return self.issue_token(principal), principal

    def issue_token(self, principal: AuthenticatedPrincipal) -> str:
        self._ensure_configured()
        groups = authorized_group_ids(principal)
        user = self._configured_user(principal.user_id)
        if user is None or not groups.issubset(user.groups):
            raise PermissionError(
                "A session can only be issued for the configured user groups."
            )
        payload = {
            "user_id": principal.user_id,
            "groups": sorted(groups),
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
        }
        encoded_payload = _encode_base64(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        signature = hmac.new(
            self._secret,
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return f"{encoded_payload}.{_encode_base64(signature)}"

    def issue_external_token(self, principal: AuthenticatedPrincipal) -> str:
        self._ensure_secret()
        groups = authorized_group_ids(principal)
        external_groups = (
            self._external_user_directory.groups_for_user_id(principal.user_id)
            if self._external_user_directory is not None
            else None
        )
        if external_groups is None or not groups.issubset(external_groups):
            raise PermissionError(
                "An external session can only use configured user groups."
            )
        return self._issue_signed_token(principal)

    def _issue_signed_token(self, principal: AuthenticatedPrincipal) -> str:
        payload = {
            "user_id": principal.user_id,
            "groups": sorted(principal.groups),
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
        }
        encoded_payload = _encode_base64(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        signature = hmac.new(
            self._secret,
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return f"{encoded_payload}.{_encode_base64(signature)}"

    def principal_for_user_id(
        self,
        user_id: str,
    ) -> AuthenticatedPrincipal:
        self._ensure_secret()
        user = self._configured_user(user_id)
        external_groups = (
            self._external_user_directory.groups_for_user_id(user_id)
            if self._external_user_directory is not None
            else None
        )
        if user is None and external_groups is None:
            raise LookupError("The channel user is not configured.")
        principal = AuthenticatedPrincipal(
            user_id=user_id,
            groups=user.groups if user is not None else external_groups,
        )
        authorized_group_ids(principal)
        return principal

    def verify_token(self, token: str) -> AuthenticatedPrincipal | None:
        self._ensure_secret()
        try:
            encoded_payload, encoded_signature = token.split(".")
            supplied_signature = _decode_base64(encoded_signature)
            payload_bytes = _decode_base64(encoded_payload)
            expected_signature = hmac.new(
                self._secret,
                encoded_payload.encode("ascii"),
                hashlib.sha256,
            ).digest()
            if not hmac.compare_digest(supplied_signature, expected_signature):
                return None
            payload: Any = json.loads(payload_bytes.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, binascii.Error):
            return None

        if not isinstance(payload, dict):
            return None
        user_id = payload.get("user_id")
        groups = payload.get("groups")
        expires_at = payload.get("exp")
        if (
            not isinstance(user_id, str)
            or not isinstance(groups, list)
            or not all(isinstance(group, str) for group in groups)
            or not isinstance(expires_at, int)
            or isinstance(expires_at, bool)
            or expires_at <= int(time.time())
        ):
            return None
        external_groups = (
            self._external_user_directory.groups_for_user_id(user_id)
            if self._external_user_directory is not None
            else None
        )
        user = self._configured_user(user_id)
        if user is None and external_groups is None:
            return None
        principal = AuthenticatedPrincipal(
            user_id=user_id,
            groups=frozenset(groups),
        )
        try:
            authorized_group_ids(principal)
        except PermissionError:
            return None
        configured_groups = user.groups if user is not None else external_groups
        if configured_groups is None or not principal.groups.issubset(configured_groups):
            return None
        return principal
