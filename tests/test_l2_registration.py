from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from src.maintidoc_l2.acl import TokenService, UserDirectory
from src.maintidoc_l2.api import ROOT, create_app
from src.maintidoc_l2.auth_store import DEFAULT_REGISTRATION_GROUP, L2AccountStore


class RegistrationApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.account_store = L2AccountStore(
            Path(self.temp_dir.name) / "auth.sqlite3"
        )
        self.directory = UserDirectory(ROOT / "config" / "utilisateurs.yaml")
        self.token_service = TokenService(
            self.directory,
            secret="unit-test-authentication-secret-32-bytes",
            passwords={"tech_pompes": "pump-password"},
            account_store=self.account_store,
        )
        self.client = TestClient(
            create_app(
                directory=self.directory,
                token_service=self.token_service,
                account_store=self.account_store,
            )
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_registration_signs_in_with_restricted_server_assigned_group(self) -> None:
        response = self.client.post(
            "/auth/register",
            json={
                "utilisateur": "new-maintainer",
                "mot_de_passe": "long-registration-password",
            },
        )

        self.assertEqual(response.status_code, 201)
        payload = response.json()
        self.assertEqual(payload["user_id"], "new-maintainer")
        profile = self.client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {payload['access_token']}"},
        )
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["user_id"], "new-maintainer")
        self.assertEqual(profile.json()["groups"], [DEFAULT_REGISTRATION_GROUP])

    def test_registration_stores_a_password_hash_and_allows_login(self) -> None:
        password = "long-registration-password"
        response = self.client.post(
            "/auth/register",
            json={"utilisateur": "new-maintainer", "mot_de_passe": password},
        )
        account = self.account_store.get_account("new-maintainer")

        self.assertEqual(response.status_code, 201)
        self.assertIsNotNone(account)
        self.assertNotEqual(account.password_hash, password)
        login = self.client.post(
            "/auth/token",
            json={"utilisateur": "new-maintainer", "mot_de_passe": password},
        )
        self.assertEqual(login.status_code, 200)

    def test_registration_rejects_existing_users_and_invalid_passwords(self) -> None:
        duplicate = self.client.post(
            "/auth/register",
            json={
                "utilisateur": "TECH_POMPES",
                "mot_de_passe": "long-registration-password",
            },
        )
        short_password = self.client.post(
            "/auth/register",
            json={"utilisateur": "new-maintainer", "mot_de_passe": "short"},
        )
        client_assigned_group = self.client.post(
            "/auth/register",
            json={
                "utilisateur": "new-maintainer",
                "mot_de_passe": "long-registration-password",
                "groupes": ["grp_pompes"],
            },
        )

        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(short_password.status_code, 422)
        self.assertEqual(client_assigned_group.status_code, 422)


if __name__ == "__main__":
    unittest.main()
