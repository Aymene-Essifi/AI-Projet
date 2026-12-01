from __future__ import annotations

import json
import unittest

from app.answering import answer_with_evidence
from app.vlm import VLMProviderError, VLMRequest


_EVIDENCE = [
    {
        "document_id": "DOC-PMP-001",
        "version": "1.0",
        "page": 3,
        "element_id": "alarm:PMP-A01",
        "text": "Débit de transfert absent.",
    }
]


class _FakeProvider:
    def __init__(self, content: str) -> None:
        self.content = content
        self.request: VLMRequest | None = None

    def complete(self, request: VLMRequest) -> str:
        self.request = request
        return self.content


class GroundedAnswerTests(unittest.TestCase):
    def test_extracts_a_verbatim_answer_without_external_provider(self) -> None:
        result = answer_with_evidence("Quel est le symptôme ?", _EVIDENCE, None)

        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["mode"], "extractive")
        self.assertIn("Débit de transfert absent.", result["answer"])
        self.assertEqual(
            result["citations"],
            [
                {
                    "document_id": "DOC-PMP-001",
                    "version": "1.0",
                    "page": 3,
                    "element_id": "alarm:PMP-A01",
                }
            ],
        )

    def test_abstains_when_there_is_no_evidence(self) -> None:
        result = answer_with_evidence("Quel est le symptôme ?", [], None)

        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertIsNone(result["answer"])
        self.assertEqual(result["citations"], [])

    def test_accepts_only_citations_from_retrieved_evidence(self) -> None:
        provider = _FakeProvider(
            json.dumps(
                {
                    "status": "answered",
                    "answer": "Le débit est absent.",
                    "clarification_question": None,
                    "citation_ids": ["E1"],
                }
            )
        )
        image = b"safe-image-bytes"
        result = answer_with_evidence(
            "Décris la situation",
            _EVIDENCE,
            provider,
            image_bytes=image,
            image_media_type="image/png",
        )

        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["mode"], "vlm")
        self.assertEqual(result["citations"][0]["element_id"], "alarm:PMP-A01")
        self.assertIsNotNone(provider.request)
        self.assertEqual(provider.request.image_bytes, image)
        self.assertIn('"citation_id": "E1"', provider.request.user_prompt)

    def test_rejects_unknown_citation_ids(self) -> None:
        provider = _FakeProvider(
            json.dumps(
                {
                    "status": "answered",
                    "answer": "Réponse non vérifiable.",
                    "clarification_question": None,
                    "citation_ids": ["DOC-INVENTE"],
                }
            )
        )

        with self.assertRaises(VLMProviderError):
            answer_with_evidence("Question", _EVIDENCE, provider)

    def test_rejects_answers_without_citations(self) -> None:
        provider = _FakeProvider(
            json.dumps(
                {
                    "status": "answered",
                    "answer": "Réponse non sourcée.",
                    "clarification_question": None,
                    "citation_ids": [],
                }
            )
        )

        with self.assertRaises(VLMProviderError):
            answer_with_evidence("Question", _EVIDENCE, provider)


if __name__ == "__main__":
    unittest.main()
