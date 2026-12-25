from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dotenv import dotenv_values

from app.auth import DemoAuthenticator
from scripts import bootstrap_admin


class BootstrapAdminTests(unittest.TestCase):
    def test_creates_admin_hash_in_ignored_env_without_plaintext_password(self) -> None:
        password = "local-admin-password"
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text(
                "APP_AUTH_SECRET=CHANGE-ME-with-at-least-32-random-bytes\n"
                "DEMO_USERS_JSON=\n",
                encoding="utf-8",
            )
            with (
                patch.object(bootstrap_admin, "ROOT", Path(directory)),
                patch.object(bootstrap_admin, "ENV_PATH", env_path),
                patch.object(bootstrap_admin, "_check_env_is_ignored"),
                patch("builtins.input", return_value="admin"),
                patch("getpass.getpass", side_effect=[password, password]),
                redirect_stdout(io.StringIO()),
            ):
                bootstrap_admin.main()

            values = dotenv_values(env_path)
            configured_users = json.loads(values["DEMO_USERS_JSON"])
            self.assertGreaterEqual(len(values["APP_AUTH_SECRET"]), 32)
            self.assertEqual(configured_users[0]["user_id"], "admin")
            self.assertEqual(
                configured_users[0]["groups"],
                ["GRP-CMP", "GRP-PMP", "GRP-SUP"],
            )
            self.assertNotIn(password, env_path.read_text(encoding="utf-8"))
            authenticator = DemoAuthenticator(
                values["APP_AUTH_SECRET"],
                values["DEMO_USERS_JSON"],
            )
            token, principal = authenticator.authenticate("admin", password)
            self.assertEqual(principal.groups, frozenset({"GRP-CMP", "GRP-PMP", "GRP-SUP"}))
            self.assertEqual(authenticator.verify_token(token), principal)

    def test_refuses_to_write_when_env_is_not_ignored(self) -> None:
        with (
            patch.object(bootstrap_admin, "ROOT", Path("C:/tmp")),
            patch(
                "scripts.bootstrap_admin.subprocess.run",
                return_value=SimpleNamespace(returncode=1),
            ),
        ):
            with self.assertRaisesRegex(SystemExit, r"\.env is not ignored"):
                bootstrap_admin._check_env_is_ignored()


if __name__ == "__main__":
    unittest.main()
