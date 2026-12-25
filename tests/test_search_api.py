from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from starlette.requests import Request

from app.auth import hash_password
from app.main import create_app, require_authenticated_principal
from app.retrieval import RetrievalIndex
from app.security import AuthenticatedPrincipal
from app.settings import Settings
from ingestion.pdf_ingestion import DocumentBlock


def _png() -> bytes:
    image = Image.new("RGB", (20, 20), "orange")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


class SearchApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.index = RetrievalIndex(
            Path(self.temporary_directory.name) / "api.sqlite3",
        )
        self.index.index_document(
            [
                DocumentBlock(
                    document_id="DOC-PMP-001",
                    version="1.0",
                    page=3,
                    element_id="alarm:PMP-A01",
                    block_type="text",
                    text="Débit de transfert absent.",
                    access_groups=["GRP-PMP"],
                    page_image=_png(),
                )
            ]
        )
        offline_configuration = Settings(
            app_env="test",
            app_auth_secret="test-authentication-secret-32-bytes",
            demo_users_json=json.dumps(
                [
                    {
                        "user_id": "USR-PMP",
                        "password_hash": hash_password(
                            "test-password",
                            iterations=100_000,
                        ),
                        "groups": ["GRP-PMP"],
                    }
                ]
            ),
            auth_database_path=Path(self.temporary_directory.name) / "auth.sqlite3",
            vlm_api_base_url="",
            vlm_model="",
            vlm_api_key="",
            vlm_max_image_bytes=None,
            vlm_max_context_chars=None,
            vlm_max_output_tokens=None,
        )
        self.application = create_app(
            self.index,
            configuration=offline_configuration,
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_search_requires_an_authenticated_principal(self) -> None:
        response = TestClient(self.application).post(
            "/search",
            json={"question": "débit"},
        )

        self.assertEqual(response.status_code, 401)

    def test_search_returns_cited_results_for_trusted_principal(self) -> None:
        principal = AuthenticatedPrincipal(
            user_id="USR-PMP",
            groups=frozenset({"GRP-PMP"}),
        )
        self.application.dependency_overrides[
            require_authenticated_principal
        ] = lambda: principal

        response = TestClient(self.application).post(
            "/search",
            json={"question": "débit absent"},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "evidence_found")
        self.assertEqual(body["results"][0]["document_id"], "DOC-PMP-001")
        self.assertEqual(body["results"][0]["page"], 3)
        self.assertEqual(body["results"][0]["element_id"], "alarm:PMP-A01")
        self.assertNotIn("access_groups", body["results"][0])

    def test_search_rejects_unscoped_principals_and_malformed_images(self) -> None:
        request = Request(
            {
                "type": "http",
                "state": {
                    "principal": AuthenticatedPrincipal(
                        user_id="USR-EMPTY",
                        groups=frozenset(),
                    )
                },
            }
        )
        with self.assertRaises(HTTPException) as error:
            require_authenticated_principal(request)
        self.assertEqual(error.exception.status_code, 403)

        principal = AuthenticatedPrincipal(
            user_id="USR-PMP",
            groups=frozenset({"GRP-PMP"}),
        )
        self.application.dependency_overrides[
            require_authenticated_principal
        ] = lambda: principal
        malformed = TestClient(self.application).post(
            "/search",
            json={
                "image_base64": base64.b64encode(b"not an image").decode("ascii"),
                "image_media_type": "image/png",
            },
        )
        self.assertEqual(malformed.status_code, 422)

    def test_search_rejects_client_supplied_access_identity(self) -> None:
        response = TestClient(self.application).post(
            "/search",
            headers={"X-User-Id": "USR-PMP", "X-Access-Groups": "GRP-PMP"},
            json={"question": "débit"},
        )

        self.assertEqual(response.status_code, 401)

    def test_demo_login_sets_signed_http_only_session_cookie(self) -> None:
        client = TestClient(self.application)
        response = client.post(
            "/auth/login",
            json={
                "user_id": "USR-PMP",
                "password": "test-password",
                "groups": ["GRP-CMP"],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["authenticated"])
        self.assertTrue(response.cookies.get("maintidoc_session"))
        self.assertIn("httponly", response.headers["set-cookie"].lower())
        current_user = client.get("/auth/me")
        self.assertEqual(
            current_user.json(),
            {"user_id": "USR-PMP", "groups": ["GRP-PMP"]},
        )
        self.assertEqual(
            client.post("/auth/logout").json(),
            {"authenticated": False},
        )
        self.assertEqual(client.get("/auth/me").status_code, 401)

    def test_demo_login_rejects_invalid_password(self) -> None:
        response = TestClient(self.application).post(
            "/auth/login",
            json={"user_id": "USR-PMP", "password": "incorrect"},
        )

        self.assertEqual(response.status_code, 401)

    def test_demo_login_reports_missing_server_configuration(self) -> None:
        configuration = Settings(
            app_env="test",
            app_auth_secret="",
            demo_users_json="",
            vlm_api_base_url="",
            vlm_model="",
            vlm_api_key="",
            vlm_max_image_bytes=None,
            vlm_max_context_chars=None,
            vlm_max_output_tokens=None,
        )
        application = create_app(self.index, configuration=configuration)

        response = TestClient(application).post(
            "/auth/login",
            json={"user_id": "USR-PMP", "password": "test-password"},
        )

        self.assertEqual(response.status_code, 503)

    def test_homepage_serves_the_demo_interface(self) -> None:
        response = TestClient(self.application).get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("MaintiDoc", response.text)
        self.assertIn('id="workspace-grid"', response.text)
        self.assertIn('class="brand-mark"', response.text)
        self.assertIn("@media (max-width: 780px)", response.text)
        self.assertIn('href="/auth/entra/login"', response.text)
        self.assertIn('id="entra-login-button"', response.text)
        self.assertIn('/auth/entra/status', response.text)
        self.assertIn('id="conversation-panel"', response.text)
        self.assertIn("conversationHistory", response.text)
        self.assertIn("clear-conversation-button", response.text)
        self.assertIn('id="registration-form"', response.text)
        self.assertIn('id="admin-panel"', response.text)

    def test_registration_requires_admin_approval_and_uses_assigned_groups(self) -> None:
        admin_password = "admin-password-for-tests"
        configuration = Settings(
            app_env="test",
            app_auth_secret="test-authentication-secret-32-bytes",
            demo_users_json=json.dumps(
                [
                    {
                        "user_id": "USR-ADMIN",
                        "password_hash": hash_password(
                            admin_password,
                            iterations=100_000,
                        ),
                        "groups": ["GRP-CMP", "GRP-PMP", "GRP-SUP"],
                    }
                ]
            ),
            auth_database_path=Path(self.temporary_directory.name) / "auth.sqlite3",
            vlm_api_base_url="",
            vlm_model="",
            vlm_api_key="",
            vlm_max_image_bytes=None,
            vlm_max_context_chars=None,
            vlm_max_output_tokens=None,
        )
        application = create_app(self.index, configuration=configuration)
        registration_client = TestClient(application)
        registration = {
            "user_id": "USR-NEW",
            "password": "new-user-password",
            "requested_groups": ["GRP-PMP"],
        }

        rejected_self_admin = registration_client.post(
            "/auth/register",
            json={**registration, "requested_groups": ["GRP-SUP"]},
        )
        self.assertEqual(rejected_self_admin.status_code, 422)
        submitted = registration_client.post("/auth/register", json=registration)
        self.assertEqual(submitted.status_code, 202)
        self.assertEqual(registration_client.get("/auth/admin/registrations").status_code, 401)
        self.assertEqual(
            registration_client.post(
                "/auth/login",
                json={
                    "user_id": registration["user_id"],
                    "password": registration["password"],
                },
            ).status_code,
            401,
        )

        admin_client = TestClient(application)
        admin_login = admin_client.post(
            "/auth/login",
            json={"user_id": "USR-ADMIN", "password": admin_password},
        )
        self.assertEqual(admin_login.status_code, 200)
        pending = admin_client.get("/auth/admin/registrations").json()["registrations"]
        self.assertEqual(len(pending), 1)
        request_id = pending[0]["request_id"]

        self.assertEqual(
            admin_client.post(
                f"/auth/admin/registrations/{request_id}/approve",
                json={"groups": ["GRP-SUP"]},
            ).status_code,
            422,
        )
        approved = admin_client.post(
            f"/auth/admin/registrations/{request_id}/approve",
            json={"groups": ["GRP-CMP"]},
        )
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["groups"], ["GRP-CMP"])

        restarted_application = create_app(self.index, configuration=configuration)
        user_client = TestClient(restarted_application)
        user_login = user_client.post(
            "/auth/login",
            json={
                "user_id": registration["user_id"],
                "password": registration["password"],
            },
        )
        self.assertEqual(user_login.status_code, 200)
        self.assertEqual(
            user_client.get("/auth/me").json(),
            {"user_id": "USR-NEW", "groups": ["GRP-CMP"]},
        )
        self.assertEqual(user_client.get("/auth/admin/registrations").status_code, 403)

    def test_registration_endpoint_has_a_five_request_rate_limit(self) -> None:
        configuration = Settings(
            app_env="test",
            app_auth_secret="test-authentication-secret-32-bytes",
            demo_users_json="[]",
            auth_database_path=Path(self.temporary_directory.name) / "auth.sqlite3",
            vlm_api_base_url="",
            vlm_model="",
            vlm_api_key="",
            vlm_max_image_bytes=None,
            vlm_max_context_chars=None,
            vlm_max_output_tokens=None,
            rate_limit_requests=60,
            rate_limit_window_seconds=60,
        )
        client = TestClient(create_app(self.index, configuration=configuration))
        payload = {
            "user_id": "USR-NEW",
            "password": "new-user-password",
            "requested_groups": ["GRP-PMP"],
        }

        responses = [
            client.post("/auth/register", json=payload)
            for _ in range(6)
        ]

        self.assertEqual([response.status_code for response in responses[:5]], [503] * 5)
        self.assertEqual(responses[5].status_code, 429)

    def test_production_applies_security_headers_and_allowed_hosts(self) -> None:
        configuration = Settings(
            app_env="production",
            app_allowed_hosts="example.com",
            app_auth_secret="test-authentication-secret-32-bytes",
            demo_users_json="[]",
            vlm_api_base_url="",
            vlm_model="",
            vlm_api_key="",
            vlm_max_image_bytes=None,
            vlm_max_context_chars=None,
            vlm_max_output_tokens=None,
        )
        application = create_app(self.index, configuration=configuration)
        client = TestClient(application)

        denied = client.get("/", headers={"host": "testserver"})
        self.assertEqual(denied.status_code, 400)

        response = client.get("/", headers={"host": "example.com"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["strict-transport-security"],
            "max-age=31536000; includeSubDomains",
        )
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertIn("frame-ancestors 'none'", response.headers["content-security-policy"])

        health = client.get("/health", headers={"host": "example.com"})
        self.assertEqual(health.headers["cache-control"], "no-store")

    def test_request_guard_enforces_size_and_rate_limits(self) -> None:
        configuration = Settings(
            app_env="test",
            app_auth_secret="test-authentication-secret-32-bytes",
            demo_users_json="[]",
            vlm_api_base_url="",
            vlm_model="",
            vlm_api_key="",
            vlm_max_image_bytes=None,
            vlm_max_context_chars=None,
            vlm_max_output_tokens=None,
            max_request_bytes=100,
            rate_limit_requests=2,
            rate_limit_window_seconds=60,
        )
        application = create_app(self.index, configuration=configuration)
        client = TestClient(application)

        oversized = client.post(
            "/auth/login",
            content=b"x" * 101,
            headers={"content-length": "101"},
        )
        self.assertEqual(oversized.status_code, 413)

        first = client.get("/health")
        second = client.get("/health")
        limited = client.get("/health")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.headers["retry-after"], "60")

    def test_channel_routes_delegate_to_the_configured_gateway(self) -> None:
        class FakeGateway:
            def __init__(self) -> None:
                self.telegram: tuple[object, str | None] | None = None
                self.discord: tuple[bytes, str | None, str | None] | None = None

            def handle_telegram_update(
                self,
                payload: object,
                secret: str | None,
            ) -> None:
                self.telegram = (payload, secret)

            def handle_discord_interaction(
                self,
                body: bytes,
                signature: str | None,
                timestamp: str | None,
            ) -> dict[str, int]:
                self.discord = (body, signature, timestamp)
                return {"type": 1}

        gateway = FakeGateway()
        self.application.state.channel_gateway = gateway
        client = TestClient(self.application)

        telegram = client.post(
            "/channels/telegram/webhook",
            json={"message": {"text": "question"}},
            headers={"X-Telegram-Bot-Api-Secret-Token": "secret"},
        )
        discord = client.post(
            "/channels/discord/interactions",
            content=b'{"type":1}',
            headers={
                "X-Signature-Ed25519": "signature",
                "X-Signature-Timestamp": "timestamp",
            },
        )

        self.assertEqual(telegram.status_code, 200)
        self.assertEqual(telegram.json(), {"ok": True})
        self.assertEqual(gateway.telegram[1], "secret")
        self.assertEqual(discord.status_code, 200)
        self.assertEqual(discord.json(), {"type": 1})
        self.assertEqual(gateway.discord[1:], ("signature", "timestamp"))

    def test_entra_callback_issues_a_server_signed_session(self) -> None:
        from app.entra import EntraOIDCAuthenticator
        from app.external_identity import ExternalUserDirectory
        from app.security import AuthenticatedPrincipal

        class FakeEntra:
            async def authorize_redirect(
                self,
                _request: object,
            ) -> object:
                from fastapi.responses import RedirectResponse

                return RedirectResponse(
                    "https://login.microsoftonline.com/tenant/oauth2/v2.0/authorize",
                    status_code=302,
                )

            async def authorize_callback(
                self,
                _request: object,
            ) -> AuthenticatedPrincipal:
                return AuthenticatedPrincipal(
                    user_id="USR-ENTRA",
                    groups=frozenset({"GRP-PMP"}),
                )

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
        authenticator = __import__(
            "app.auth",
            fromlist=["DemoAuthenticator"],
        ).DemoAuthenticator(
            "test-authentication-secret-32-bytes",
            "[]",
            external_user_directory=directory,
        )
        application = create_app(
            self.index,
            configuration=Settings(
                app_env="test",
                app_auth_secret="test-authentication-secret-32-bytes",
                demo_users_json="[]",
                entra_user_groups_json=json.dumps(
                    {
                        "entra-object-id": {
                            "user_id": "USR-ENTRA",
                            "groups": ["GRP-PMP"],
                        }
                    }
                ),
                vlm_api_base_url="",
                vlm_model="",
                vlm_api_key="",
                vlm_max_image_bytes=None,
                vlm_max_context_chars=None,
                vlm_max_output_tokens=None,
            ),
            authenticator=authenticator,
            entra_authenticator=FakeEntra(),
        )

        response = TestClient(application).get(
            "/auth/entra/callback",
            follow_redirects=False,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["location"], "/")
        self.assertIn("maintidoc_session", response.headers["set-cookie"])

        login = TestClient(application).get(
            "/auth/entra/login",
            follow_redirects=False,
        )
        self.assertEqual(login.status_code, 302)
        self.assertIn("login.microsoftonline.com", login.headers["location"])

    def test_entra_status_reports_configuration_without_exposing_secrets(self) -> None:
        response = TestClient(self.application).get("/auth/entra/status")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"configured": False})

    def test_ask_returns_an_extractive_answer_and_verified_citation_offline(self) -> None:
        principal = AuthenticatedPrincipal(
            user_id="USR-PMP",
            groups=frozenset({"GRP-PMP"}),
        )
        self.application.dependency_overrides[
            require_authenticated_principal
        ] = lambda: principal

        response = TestClient(self.application).post(
            "/ask",
            json={"question": "débit absent"},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "answered")
        self.assertEqual(body["mode"], "extractive")
        self.assertEqual(
            body["citations"][0],
            {
                "document_id": "DOC-PMP-001",
                "version": "1.0",
                "page": 3,
                "element_id": "alarm:PMP-A01",
            },
        )

    def test_ask_abstains_when_no_authorized_evidence_exists(self) -> None:
        principal = AuthenticatedPrincipal(
            user_id="USR-PMP",
            groups=frozenset({"GRP-PMP"}),
        )
        self.application.dependency_overrides[
            require_authenticated_principal
        ] = lambda: principal
        response = TestClient(self.application).post(
            "/ask",
            json={"question": "information sans correspondance XYZQ"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "needs_clarification")
        self.assertEqual(response.json()["citations"], [])


if __name__ == "__main__":
    unittest.main()
