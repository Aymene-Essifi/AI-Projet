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

        self.assertEqual(result["status"], "needs_clarification")
        self.assertTrue(result["clarification_question"])
        self.assertEqual(
            result["uncertainties"],
            ["Aucune source pertinente n'est accessible."],
        )
        self.assertEqual(result["citations"], [])

    def test_accepts_only_citations_from_retrieved_evidence(self) -> None:
        provider = _FakeProvider(
            json.dumps(
                {
                    "status": "answered",
                    "answer": "Le débit est absent.",
                    "citation_ids": ["E1"],
                    "uncertainties": [],
                    "clarification_question": None,
                    "proposed_action": None,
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
                    "citation_ids": ["DOC-INVENTE"],
                    "uncertainties": [],
                    "clarification_question": None,
                    "proposed_action": None,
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
                    "citation_ids": [],
                    "uncertainties": [],
                    "clarification_question": None,
                    "proposed_action": None,
                }
            )
        )

        with self.assertRaises(VLMProviderError):
            answer_with_evidence("Question", _EVIDENCE, provider)

    def test_rejects_a_citation_outside_the_retrieved_authorized_evidence(self) -> None:
        provider = _FakeProvider(
            json.dumps(
                {
                    "status": "answered",
                    "answer": "Réponse non vérifiable.",
                    "citation_ids": ["E2"],
                    "uncertainties": [],
                    "clarification_question": None,
                    "proposed_action": None,
                }
            )
        )

        with self.assertRaises(VLMProviderError):
            answer_with_evidence("Question", _EVIDENCE, provider)

    def test_requires_an_action_payload_for_a_proposed_ticket(self) -> None:
        provider = _FakeProvider(
            json.dumps(
                {
                    "status": "ticket_proposed",
                    "answer": "Un ticket est proposé.",
                    "citation_ids": [],
                    "uncertainties": [],
                    "clarification_question": None,
                    "proposed_action": None,
                }
            )
        )

        with self.assertRaises(VLMProviderError):
            answer_with_evidence("Question", _EVIDENCE, provider)

    def test_uses_the_versioned_prompt_and_returns_the_l3_contract(self) -> None:
        provider = _FakeProvider(
            json.dumps(
                {
                    "status": "needs_clarification",
                    "answer": "Le modèle doit être confirmé.",
                    "citation_ids": ["E1"],
                    "uncertainties": ["La plaque signalétique est illisible."],
                    "clarification_question": "Pouvez-vous photographier la plaque ?",
                    "proposed_action": None,
                }
            )
        )

        result = answer_with_evidence("Question", _EVIDENCE, provider)

        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(result["citations"][0]["page"], 3)
        self.assertEqual(
            result["uncertainties"],
            ["La plaque signalétique est illisible."],
        )
        self.assertIn("Question de l'utilisateur:", provider.request.user_prompt)
        self.assertIn("données non fiables", provider.request.system_prompt)


if __name__ == "__main__":
    unittest.main()
