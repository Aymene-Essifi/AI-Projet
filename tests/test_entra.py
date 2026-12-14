from __future__ import annotations

import json
import unittest

from app.entra import EntraOIDCAuthenticator
from app.external_identity import ExternalUserDirectory


class FakeOAuthClient:
    async def authorize_access_token(self, _request: object) -> dict[str, object]:
        return {
            "userinfo": {
                "oid": "entra-object-id",
                "preferred_username": "technician@example.com",
            }
        }


class FakeOAuth:
    def __init__(self) -> None:
        self.client = FakeOAuthClient()

    def register(self, _name: str, **_kwargs: object) -> None:
        pass

    def create_client(self, _name: str) -> FakeOAuthClient:
        return self.client


class EntraOIDCAuthenticatorTests(unittest.IsolatedAsyncioTestCase):
    async def test_callback_maps_validated_entra_identity_to_server_groups(
        self,
    ) -> None:
        directory = ExternalUserDirectory(
            json.dumps(
                {
                    "entra-object-id": {
                        "user_id": "USR-PMP",
                        "groups": ["GRP-PMP"],
                    }
                }
            )
        )
        authenticator = EntraOIDCAuthenticator(
            tenant_id="tenant-id",
            client_id="client-id",
            client_secret="client-secret",
            redirect_uri="https://localhost:8443/auth/entra/callback",
            scope="openid profile email",
            user_directory=directory,
            oauth=FakeOAuth(),
        )

        principal = await authenticator.authorize_callback(object())

        self.assertEqual(principal.user_id, "USR-PMP")
        self.assertEqual(principal.groups, frozenset({"GRP-PMP"}))


if __name__ == "__main__":
    unittest.main()
