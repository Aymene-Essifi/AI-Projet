from __future__ import annotations

import hmac
import json
from collections.abc import Callable, Mapping
from typing import Any, Protocol

import requests
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from app.security import AuthenticatedPrincipal


class ChannelConfigurationError(RuntimeError):
    """Raised when a channel is not configured correctly."""


class ChannelAuthorizationError(PermissionError):
    """Raised when a channel webhook signature or secret is invalid."""


class TelegramSender(Protocol):
    def send_message(self, chat_id: str, text: str) -> None: ...


class TelegramApiSender:
    def __init__(self, bot_token: str) -> None:
        self._bot_token = bot_token

    def send_message(self, chat_id: str, text: str) -> None:
        if not self._bot_token.strip():
            raise ChannelConfigurationError("TELEGRAM_BOT_TOKEN is required.")
        response = requests.post(
            f"https://api.telegram.org/bot{self._bot_token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text,
                "disable_web_page_preview": True,
            },
            timeout=15,
        )
        response.raise_for_status()


def _load_channel_user_map(serialized: str) -> dict[str, dict[str, str]]:
    if not serialized.strip():
        raise ChannelConfigurationError("CHANNEL_USERS_JSON is required.")
    try:
        payload: Any = json.loads(serialized)
    except json.JSONDecodeError as exc:
        raise ChannelConfigurationError(
            "CHANNEL_USERS_JSON must contain valid JSON."
        ) from exc
    if not isinstance(payload, dict):
        raise ChannelConfigurationError(
            "CHANNEL_USERS_JSON must contain an object."
        )

    result: dict[str, dict[str, str]] = {}
    for channel in ("telegram", "discord"):
        mapping = payload.get(channel)
        if not isinstance(mapping, dict):
            raise ChannelConfigurationError(
                f"CHANNEL_USERS_JSON must contain a {channel} object."
            )
        if not all(
            isinstance(external_id, str)
            and external_id
            and isinstance(user_id, str)
            and user_id
            for external_id, user_id in mapping.items()
        ):
            raise ChannelConfigurationError(
                f"The {channel} mapping must contain non-empty string IDs."
            )
        result[channel] = dict(mapping)
    return result


def _format_answer(answer: Mapping[str, Any]) -> str:
    status = answer.get("status")
    if status == "answered":
        text = answer.get("answer")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("The answer provider returned no answer.")
    elif status == "needs_clarification":
        text = answer.get("clarification_question")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("The answer provider returned no clarification.")
    else:
        text = "Preuve insuffisante. Precisez l'equipement ou le symptome."

    citations = answer.get("citations")
    if not isinstance(citations, list) or not citations:
        return text
    labels = []
    for citation in citations:
        if not isinstance(citation, Mapping):
            continue
        labels.append(
            "{document_id} v{version} p{page} {element_id}".format(
                document_id=citation.get("document_id", "?"),
                version=citation.get("version", "?"),
                page=citation.get("page", "?"),
                element_id=citation.get("element_id", "?"),
            )
        )
    return f"{text}\n\nSources: {', '.join(labels)}" if labels else text


class ChannelGateway:
    def __init__(
        self,
        *,
        channel_users_json: str,
        telegram_webhook_secret: str,
        discord_public_key: str,
        principal_resolver: Callable[[str], AuthenticatedPrincipal],
        answer_callback: Callable[[str, AuthenticatedPrincipal], Mapping[str, Any]],
        telegram_sender: TelegramSender,
    ) -> None:
        self._serialized_users = channel_users_json
        self._telegram_secret = telegram_webhook_secret
        self._discord_public_key = discord_public_key
        self._principal_resolver = principal_resolver
        self._answer_callback = answer_callback
        self._telegram_sender = telegram_sender

    def _resolve_principal(
        self,
        channel: str,
        external_user_id: str,
    ) -> AuthenticatedPrincipal:
        channel_users = _load_channel_user_map(self._serialized_users)
        user_id = channel_users[channel].get(external_user_id)
        if user_id is None:
            raise LookupError("This channel user is not authorized.")
        return self._principal_resolver(user_id)

    def handle_telegram_update(
        self,
        payload: Mapping[str, Any],
        supplied_secret: str | None,
    ) -> None:
        if not self._telegram_secret.strip():
            raise ChannelConfigurationError("TELEGRAM_WEBHOOK_SECRET is required.")
        if (
            supplied_secret is None
            or not hmac.compare_digest(supplied_secret, self._telegram_secret)
        ):
            raise ChannelAuthorizationError("Invalid Telegram webhook secret.")

        if not isinstance(payload, Mapping):
            raise ValueError("Telegram update must contain an object.")
        message = payload.get("message")
        if not isinstance(message, Mapping):
            return
        text = message.get("text")
        chat = message.get("chat")
        sender = message.get("from")
        if (
            not isinstance(text, str)
            or not text.strip()
            or not isinstance(chat, Mapping)
            or not isinstance(sender, Mapping)
        ):
            return
        chat_id = chat.get("id")
        external_user_id = sender.get("id")
        if not isinstance(chat_id, (str, int)) or not isinstance(
            external_user_id,
            (str, int),
        ):
            return

        principal = self._resolve_principal(
            "telegram",
            str(external_user_id),
        )
        answer = self._answer_callback(text, principal)
        self._telegram_sender.send_message(
            str(chat_id),
            _format_answer(answer),
        )

    def handle_discord_interaction(
        self,
        body: bytes,
        signature: str | None,
        timestamp: str | None,
    ) -> dict[str, Any]:
        if not self._discord_public_key.strip():
            raise ChannelConfigurationError("DISCORD_PUBLIC_KEY is required.")
        if not signature or not timestamp:
            raise ChannelAuthorizationError("Missing Discord signature.")
        try:
            VerifyKey(bytes.fromhex(self._discord_public_key)).verify(
                timestamp.encode("utf-8") + body,
                bytes.fromhex(signature),
            )
        except (ValueError, BadSignatureError) as exc:
            raise ChannelAuthorizationError(
                "Invalid Discord interaction signature."
            ) from exc

        try:
            payload: Any = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Invalid Discord interaction JSON.") from exc
        if not isinstance(payload, Mapping):
            raise ValueError("Discord interaction must contain an object.")
        interaction_type = payload.get("type")
        if interaction_type == 1:
            return {"type": 1}
        if interaction_type != 2:
            raise ValueError("Unsupported Discord interaction type.")

        data = payload.get("data")
        member = payload.get("member")
        user = payload.get("user")
        if not isinstance(data, Mapping):
            raise ValueError("Discord interaction has no command data.")
        identity = member.get("user") if isinstance(member, Mapping) else user
        if not isinstance(identity, Mapping):
            raise ValueError("Discord interaction has no user identity.")
        external_user_id = identity.get("id")
        options = data.get("options")
        if not isinstance(external_user_id, (str, int)) or not isinstance(
            options,
            list,
        ):
            raise ValueError("Discord interaction is incomplete.")
        question = next(
            (
                option.get("value")
                for option in options
                if isinstance(option, Mapping)
                and option.get("name") == "question"
            ),
            None,
        )
        if not isinstance(question, str) or not question.strip():
            raise ValueError("The Discord question option is required.")

        principal = self._resolve_principal(
            "discord",
            str(external_user_id),
        )
        answer = self._answer_callback(question, principal)
        return {
            "type": 4,
            "data": {
                "content": _format_answer(answer),
                "flags": 64,
            },
        }
