from __future__ import annotations

import io
import json
import unittest
from unittest.mock import patch

from app.settings import Settings
from app.vlm import (
    OpenAICompatibleVLMProvider,
    VLMProviderError,
    VLMRequest,
    build_vlm_provider,
)


def make_settings(
    *,
    vlm_api_key: str = "test-key",
    vlm_max_image_bytes: int | None = 4,
) -> Settings:
    return Settings(
        vlm_provider="openai_compatible",
        vlm_api_base_url="https://vlm.example.test/v1",
        vlm_model="vision-model",
        vlm_api_key=vlm_api_key,
        vlm_max_image_bytes=vlm_max_image_bytes,
        vlm_max_context_chars=100,
        vlm_max_output_tokens=64,
        max_runtime_seconds=60,
    )


class VLMProviderTests(unittest.TestCase):
    def test_builds_configured_provider(self) -> None:
        provider = build_vlm_provider(make_settings())
        self.assertIsInstance(provider, OpenAICompatibleVLMProvider)

    def test_requires_api_key_and_explicit_limits(self) -> None:
        with self.assertRaisesRegex(ValueError, "VLM_API_KEY"):
            build_vlm_provider(make_settings(vlm_api_key=""))
        with self.assertRaisesRegex(ValueError, "VLM_MAX_IMAGE_BYTES"):
            build_vlm_provider(make_settings(vlm_max_image_bytes=None))

    def test_sends_multimodal_request_with_auth_and_output_limit(self) -> None:
        provider = build_vlm_provider(make_settings())
        response = io.BytesIO(
            json.dumps(
                {"choices": [{"message": {"content": "Réponse documentée."}}]}
            ).encode("utf-8")
        )
        with patch("app.vlm.urlopen", return_value=response) as urlopen:
            result = provider.complete(
                VLMRequest(
                    system_prompt="Tu es un assistant.",
                    user_prompt="Lis le voyant.",
                    image_bytes=b"png!",
                    image_media_type="image/png",
                )
            )

        self.assertEqual(result, "Réponse documentée.")
        api_request = urlopen.call_args.args[0]
        self.assertEqual(api_request.full_url, "https://vlm.example.test/v1/chat/completions")
        self.assertEqual(api_request.get_header("Authorization"), "Bearer test-key")
        payload = json.loads(api_request.data.decode("utf-8"))
        self.assertEqual(payload["max_tokens"], 64)
        image_content = payload["messages"][1]["content"][1]["image_url"]["url"]
        self.assertTrue(image_content.startswith("data:image/png;base64,"))

    def test_rejects_oversized_image_and_context_before_network_call(self) -> None:
        provider = build_vlm_provider(make_settings())
        with patch("app.vlm.urlopen") as urlopen:
            with self.assertRaisesRegex(VLMProviderError, "VLM_MAX_IMAGE_BYTES"):
                provider.complete(
                    VLMRequest(
                        system_prompt="",
                        user_prompt="",
                        image_bytes=b"too large",
                        image_media_type="image/png",
                    )
                )
            with self.assertRaisesRegex(VLMProviderError, "VLM_MAX_CONTEXT_CHARS"):
                provider.complete(
                    VLMRequest(system_prompt="x" * 100, user_prompt="y")
                )
        urlopen.assert_not_called()

    def test_reports_malformed_provider_response(self) -> None:
        provider = build_vlm_provider(make_settings())
        response = io.BytesIO(b'{"choices":[]}')
        with patch("app.vlm.urlopen", return_value=response):
            with self.assertRaisesRegex(
                VLMProviderError,
                "choices\\[0\\]\\.message\\.content",
            ):
                provider.complete(VLMRequest(system_prompt="", user_prompt="Question"))
