from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.settings import Settings, settings


class VLMProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class VLMRequest:
    system_prompt: str
    user_prompt: str
    image_bytes: bytes | None = None
    image_media_type: str | None = None


class VLMProvider(Protocol):
    def complete(self, request: VLMRequest) -> str: ...


class OpenAICompatibleVLMProvider:
    def __init__(self, configuration: Settings) -> None:
        required = {
            "VLM_API_BASE_URL": configuration.vlm_api_base_url,
            "VLM_MODEL": configuration.vlm_model,
            "VLM_API_KEY": configuration.vlm_api_key,
        }
        missing = [name for name, value in required.items() if not value.strip()]
        if missing:
            raise ValueError(f"Missing VLM configuration: {', '.join(missing)}.")
        if configuration.vlm_provider != "openai_compatible":
            raise ValueError(
                f"Unsupported VLM_PROVIDER {configuration.vlm_provider!r}; "
                "implement a VLMProvider adapter for this provider."
            )
        limits = {
            "VLM_MAX_IMAGE_BYTES": configuration.vlm_max_image_bytes,
            "VLM_MAX_CONTEXT_CHARS": configuration.vlm_max_context_chars,
            "VLM_MAX_OUTPUT_TOKENS": configuration.vlm_max_output_tokens,
        }
        missing_limits = [name for name, value in limits.items() if value is None]
        if missing_limits:
            raise ValueError(
                f"Missing VLM limits: {', '.join(missing_limits)}."
            )
        self._configuration = configuration

    def complete(self, request: VLMRequest) -> str:
        configuration = self._configuration
        context_chars = len(request.system_prompt) + len(request.user_prompt)
        if context_chars > configuration.vlm_max_context_chars:
            raise VLMProviderError(
                "VLM request exceeds VLM_MAX_CONTEXT_CHARS."
            )
        if (request.image_bytes is None) != (request.image_media_type is None):
            raise VLMProviderError(
                "Image bytes and image media type must be supplied together."
            )
        if request.image_bytes is not None:
            if not request.image_media_type.startswith("image/"):
                raise VLMProviderError("The image media type must start with image/.")
            if len(request.image_bytes) > configuration.vlm_max_image_bytes:
                raise VLMProviderError("Image exceeds VLM_MAX_IMAGE_BYTES.")

        user_content: str | list[dict[str, object]] = request.user_prompt
        if request.image_bytes is not None:
            encoded = base64.b64encode(request.image_bytes).decode("ascii")
            image_url = (
                f"data:{request.image_media_type};base64,{encoded}"
            )
            user_content = [
                {"type": "text", "text": request.user_prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": image_url},
                },
            ]

        payload = {
            "model": configuration.vlm_model,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": user_content},
            ],
            "max_tokens": configuration.vlm_max_output_tokens,
        }
        endpoint = (
            f"{configuration.vlm_api_base_url.rstrip('/')}/chat/completions"
        )
        api_request = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {configuration.vlm_api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(api_request, timeout=configuration.max_runtime_seconds) as response:
                response_data = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise VLMProviderError(
                f"VLM API returned HTTP {exc.code}."
            ) from exc
        except URLError as exc:
            raise VLMProviderError(f"VLM API request failed: {exc.reason}.") from exc
        except json.JSONDecodeError as exc:
            raise VLMProviderError("VLM API returned invalid JSON.") from exc

        try:
            content = response_data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise VLMProviderError(
                "VLM API response is missing choices[0].message.content."
            ) from exc
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            text_parts = [
                item["text"]
                for item in content
                if isinstance(item, dict) and isinstance(item.get("text"), str)
            ]
            if text_parts:
                return "\n".join(text_parts)
        raise VLMProviderError("VLM API response content is not text.")


def build_vlm_provider(configuration: Settings = settings) -> VLMProvider:
    if configuration.vlm_provider == "openai_compatible":
        return OpenAICompatibleVLMProvider(configuration)
    raise ValueError(
        f"Unsupported VLM_PROVIDER {configuration.vlm_provider!r}; "
        "implement a VLMProvider adapter for this provider."
    )
