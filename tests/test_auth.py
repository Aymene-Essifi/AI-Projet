from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from app.auth import (
    AuthenticationConfigurationError,
    DemoAuthenticator,
    hash_password,
)
from app.external_identity import ExternalUserDirectory
from app.security import AuthenticatedPrincipal


_SECRET = "maintidoc-test-session-secret-with-more-than-32-bytes"
_PASSWORD_HASH = hash_password("correct horse battery staple", iterations=100_000)


def _users(groups: list[str] | None = None) -> str:
    return json.dumps(
        [
            {
                "user_id": "USR-PMP",
                "password_hash": _PASSWORD_HASH,
                "groups": groups or ["GRP-PMP"],
            }
        ]
    )


class DemoAuthenticatorTests(unittest.TestCase):
    def test_authenticates_configured_user_and_signs_server_groups(self) -> None:
        authenticator = DemoAuthenticator(_SECRET, _users())
        result = authenticator.authenticate(
            "USR-PMP",
            "correct horse battery staple",
        )

        self.assertIsNotNone(result)
        token, principal = result
        self.assertEqual(principal.groups, frozenset({"GRP-PMP"}))
        self.assertEqual(authenticator.verify_token(token), principal)

    def test_rejects_bad_password_and_unknown_user(self) -> None:
        authenticator = DemoAuthenticator(_SECRET, _users())

        self.assertIsNone(authenticator.authenticate("USR-PMP", "wrong"))
        self.assertIsNone(
            authenticator.authenticate("USR-UNKNOWN", "wrong")
        )

    def test_rejects_tampered_expired_and_revoked_sessions(self) -> None:
        authenticator = DemoAuthenticator(_SECRET, _users())
        token, _ = authenticator.authenticate(
            "USR-PMP",
            "correct horse battery staple",
        )
        encoded_payload, encoded_signature = token.split(".")
        replacement = "A" if encoded_signature[0] != "A" else "B"
        tampered = f"{encoded_payload}.{replacement}{encoded_signature[1:]}"
        self.assertIsNone(authenticator.verify_token(tampered))

        with patch("app.auth.time.time", return_value=1):
            expired = authenticator.issue_token(
                AuthenticatedPrincipal(
                    user_id="USR-PMP",
                    groups=frozenset({"GRP-PMP"}),
                )
            )
        self.assertIsNone(authenticator.verify_token(expired))

        changed_membership = DemoAuthenticator(_SECRET, _users(["GRP-CMP"]))
        self.assertIsNone(changed_membership.verify_token(token))

    def test_does_not_issue_a_session_for_unconfigured_groups(self) -> None:
        authenticator = DemoAuthenticator(_SECRET, _users())

        with self.assertRaises(PermissionError):
            authenticator.issue_token(
                AuthenticatedPrincipal(
                    user_id="USR-PMP",
                    groups=frozenset({"GRP-CMP"}),
                )
            )

    def test_resolves_a_server_side_principal_for_channel_mapping(self) -> None:
        authenticator = DemoAuthenticator(_SECRET, _users())

        principal = authenticator.principal_for_user_id("USR-PMP")

        self.assertEqual(principal.user_id, "USR-PMP")
        self.assertEqual(principal.groups, frozenset({"GRP-PMP"}))
        with self.assertRaises(LookupError):
            authenticator.principal_for_user_id("USR-UNKNOWN")

    def test_issues_and_verifies_an_external_oidc_session(self) -> None:
        directory = ExternalUserDirectory(
            json.dumps(
                {
                    "entra-object-id": {
                        "user_id": "USR-ENTRA",
                        "groups": ["GRP-PMP"],
                    }
                }
            )
        )
        authenticator = DemoAuthenticator(
            _SECRET,
            "[]",
            external_user_directory=directory,
        )
        principal = directory.principal_for_external_id("entra-object-id")

        token = authenticator.issue_external_token(principal)

        self.assertEqual(authenticator.verify_token(token), principal)
        self.assertEqual(
            authenticator.principal_for_user_id("USR-ENTRA"),
            principal,
        )

    def test_requires_a_strong_secret_and_valid_user_configuration(self) -> None:
        with self.assertRaises(AuthenticationConfigurationError):
            DemoAuthenticator("short", _users()).authenticate(
                "USR-PMP",
                "correct horse battery staple",
            )
        with self.assertRaises(AuthenticationConfigurationError):
            DemoAuthenticator(_SECRET, "not json").authenticate(
                "USR-PMP",
                "password",
            )

    def test_hash_password_rejects_weak_iteration_count(self) -> None:
        with self.assertRaises(ValueError):
            hash_password("password", iterations=1)


if __name__ == "__main__":
    unittest.main()
