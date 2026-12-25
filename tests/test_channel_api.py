from __future__ import annotations

import json
import unittest

from nacl.signing import SigningKey

from app.channels import (
    ChannelAuthorizationError,
    ChannelGateway,
    _format_answer,
)
from app.security import AuthenticatedPrincipal


class FakeTelegramSender:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def send_message(self, chat_id: str, text: str) -> None:
        self.messages.append((chat_id, text))


class ChannelGatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sender = FakeTelegramSender()
        self.principals: list[tuple[str, AuthenticatedPrincipal]] = []
        self.questions: list[tuple[str, AuthenticatedPrincipal]] = []

        def principal_resolver(user_id: str) -> AuthenticatedPrincipal:
            principal = AuthenticatedPrincipal(
                user_id=user_id,
                groups=frozenset({"GRP-PMP"}),
            )
            self.principals.append((user_id, principal))
            return principal

        def answer_callback(
            question: str,
            principal: AuthenticatedPrincipal,
        ) -> dict[str, object]:
            self.questions.append((question, principal))
            return {
                "status": "answered",
                "answer": "Debit absent.",
                "clarification_question": None,
                "citations": [
                    {
                        "document_id": "DOC-PMP-001",
                        "version": "1.0",
                        "page": 3,
                        "element_id": "alarm:PMP-A01",
                    }
                ],
            }

        signing_key = SigningKey.generate()
        self.discord_public_key = signing_key.verify_key.encode().hex()
        self.signing_key = signing_key
        self.gateway = ChannelGateway(
            channel_users_json=json.dumps(
                {
                    "telegram": {"12345": "USR-PMP"},
                    "discord": {"67890": "USR-PMP"},
                }
            ),
            telegram_webhook_secret="telegram-secret",
            discord_public_key=self.discord_public_key,
            principal_resolver=principal_resolver,
            answer_callback=answer_callback,
            telegram_sender=self.sender,
        )

    def test_clarification_question_is_sent_to_the_user(self) -> None:
        message = _format_answer(
            {
                "status": "needs_clarification",
                "clarification_question": "Quel est le modèle ?",
                "citations": [],
            }
        )
        self.assertEqual(message, "Quel est le modèle ?")

    def test_telegram_uses_server_mapped_user_and_sends_sourced_answer(self) -> None:
        self.gateway.handle_telegram_update(
            {
                "message": {
                    "text": "Que signifie A-01 ?",
                    "chat": {"id": 100},
                    "from": {"id": 12345},
                }
            },
            "telegram-secret",
        )

        self.assertEqual(self.principals[0][0], "USR-PMP")
        self.assertEqual(self.questions[0][0], "Que signifie A-01 ?")
        self.assertEqual(self.sender.messages[0][0], "100")
        self.assertIn("Debit absent.", self.sender.messages[0][1])
        self.assertIn("DOC-PMP-001", self.sender.messages[0][1])

    def test_telegram_rejects_an_invalid_webhook_secret(self) -> None:
        with self.assertRaises(ChannelAuthorizationError):
            self.gateway.handle_telegram_update(
                {"message": {}},
                "wrong-secret",
            )

    def test_discord_command_verifies_signature_and_returns_ephemeral_answer(self) -> None:
        body = json.dumps(
            {
                "type": 2,
                "data": {
                    "options": [
                        {
                            "name": "question",
                            "value": "Que signifie A-01 ?",
                        }
                    ]
                },
                "member": {"user": {"id": "67890"}},
            },
            separators=(",", ":"),
        ).encode("utf-8")
        timestamp = "1700000000"
        signature = self.signing_key.sign(
            timestamp.encode("utf-8") + body
        ).signature.hex()

        response = self.gateway.handle_discord_interaction(
            body,
            signature,
            timestamp,
        )

        self.assertEqual(response["type"], 4)
        self.assertEqual(response["data"]["flags"], 64)
        self.assertIn("Debit absent.", response["data"]["content"])
        self.assertEqual(self.principals[0][0], "USR-PMP")

    def test_discord_rejects_a_bad_signature(self) -> None:
        body = json.dumps({"type": 1}).encode("utf-8")
        with self.assertRaises(ChannelAuthorizationError):
            self.gateway.handle_discord_interaction(
                body,
                "00",
                "1700000000",
            )


if __name__ == "__main__":
    unittest.main()
