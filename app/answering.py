from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.vlm import VLMProviderError, VLMRequest


_ANSWER_PROMPT_PATH = (
    Path(__file__).resolve().parents[1] / "prompts" / "answer_v1.yaml"
)
with _ANSWER_PROMPT_PATH.open(encoding="utf-8") as prompt_file:
    _ANSWER_PROMPT = yaml.safe_load(prompt_file)

if (
    not isinstance(_ANSWER_PROMPT, dict)
    or _ANSWER_PROMPT.get("version") != 1
    or not isinstance(_ANSWER_PROMPT.get("system"), str)
    or not isinstance(_ANSWER_PROMPT.get("user_template"), str)
):
    raise RuntimeError(f"Invalid answer prompt file: {_ANSWER_PROMPT_PATH}.")


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    page: int = Field(ge=1)
    element_id: str = Field(min_length=1)


class ProposedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    equipment_id: str = Field(min_length=1)
    intervention_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4_000)


class AnswerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "answered",
        "needs_clarification",
        "abstained",
        "ticket_proposed",
    ]
    answer: str | None
    citations: list[Citation]
    uncertainties: list[str]
    clarification_question: str | None
    proposed_action: ProposedAction | None
    mode: Literal["vlm", "extractive", "abstention"]

    @model_validator(mode="after")
    def validate_status_fields(self) -> AnswerResponse:
        if self.status == "answered":
            if (
                not self.answer
                or not self.answer.strip()
                or not self.citations
                or self.clarification_question is not None
                or self.proposed_action is not None
            ):
                raise ValueError(
                    "An answered response requires text and citations only."
                )
        elif self.status == "needs_clarification":
            if (
                not self.clarification_question
                or not self.clarification_question.strip()
                or self.proposed_action is not None
            ):
                raise ValueError(
                    "A clarification response requires a question and no action."
                )
        elif self.status == "abstained":
            if self.citations or self.proposed_action is not None:
                raise ValueError(
                    "An abstention cannot include citations or a proposed action."
                )
        elif self.proposed_action is None:
            raise ValueError("A proposed ticket requires proposed_action.")
        return self


class _GeneratedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "answered",
        "needs_clarification",
        "abstained",
        "ticket_proposed",
    ]
    answer: str | None
    citation_ids: list[str]
    uncertainties: list[str]
    clarification_question: str | None
    proposed_action: ProposedAction | None

    @model_validator(mode="after")
    def validate_status_fields(self) -> _GeneratedAnswer:
        if self.status == "answered":
            if (
                not self.answer
                or not self.answer.strip()
                or not self.citation_ids
                or self.clarification_question is not None
                or self.proposed_action is not None
            ):
                raise ValueError(
                    "An answered response requires text and citation IDs only."
                )
        elif self.status == "needs_clarification":
            if (
                not self.clarification_question
                or not self.clarification_question.strip()
                or self.proposed_action is not None
            ):
                raise ValueError(
                    "A clarification response requires a question and no action."
                )
        elif self.status == "abstained":
            if self.citation_ids or self.proposed_action is not None:
                raise ValueError(
                    "An abstention cannot include citation IDs or a proposed action."
                )
        elif self.proposed_action is None:
            raise ValueError("A proposed ticket requires proposed_action.")
        return self


class AnswerProvider(Protocol):
    def complete(self, request: VLMRequest) -> str: ...


def _citation_id(index: int) -> str:
    return f"E{index + 1}"


def _citation_from_evidence(evidence: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "document_id": evidence["document_id"],
        "version": evidence["version"],
        "page": evidence["page"],
        "element_id": evidence["element_id"],
    }


def _parse_answer(
    content: str,
    citations_by_id: Mapping[str, dict[str, Any]],
) -> dict[str, Any]:
    try:
        generated = _GeneratedAnswer.model_validate_json(content)
    except ValueError as exc:
        raise ValueError(
            "The answer provider returned an invalid response shape."
        ) from exc

    citation_ids = generated.citation_ids
    if len(citation_ids) != len(set(citation_ids)) or any(
        citation_id not in citations_by_id for citation_id in citation_ids
    ):
        raise ValueError("The answer provider cited unknown evidence.")

    return AnswerResponse.model_validate(
        {
            "status": generated.status,
            "answer": generated.answer,
            "citations": [
                citations_by_id[citation_id] for citation_id in citation_ids
            ],
            "uncertainties": generated.uncertainties,
            "clarification_question": generated.clarification_question,
            "proposed_action": generated.proposed_action,
            "mode": "vlm",
        }
    ).model_dump(mode="json")


def _response(
    *,
    status: Literal[
        "answered",
        "needs_clarification",
        "abstained",
        "ticket_proposed",
    ],
    answer: str | None,
    citations: list[dict[str, Any]],
    uncertainties: list[str],
    clarification_question: str | None,
    proposed_action: dict[str, Any] | None,
    mode: Literal["vlm", "extractive", "abstention"],
) -> dict[str, Any]:
    return AnswerResponse.model_validate(
        {
            "status": status,
            "answer": answer,
            "citations": citations,
            "uncertainties": uncertainties,
            "clarification_question": clarification_question,
            "proposed_action": proposed_action,
            "mode": mode,
        }
    ).model_dump(mode="json")


def answer_with_evidence(
    question: str,
    evidence: Sequence[Mapping[str, Any]],
    provider: AnswerProvider | None,
    *,
    image_bytes: bytes | None = None,
    image_media_type: str | None = None,
) -> dict[str, Any]:
    if not evidence:
        return _response(
            status="needs_clarification",
            answer="Aucune preuve documentaire autorisée n'a été trouvée.",
            citations=[],
            uncertainties=["Aucune source pertinente n'est accessible."],
            clarification_question=(
                "Pouvez-vous préciser l'équipement ou le symptôme ?"
            ),
            proposed_action=None,
            mode="abstention",
        )

    if provider is None:
        citations_by_id = {
            _citation_id(index): _citation_from_evidence(item)
            for index, item in enumerate(evidence)
        }
        text_evidence = next(
            (
                item
                for item in evidence
                if isinstance(item.get("text"), str) and item["text"].strip()
            ),
            None,
        )
        if text_evidence is None:
            return _response(
                status="needs_clarification",
                answer=(
                    "La recherche visuelle seule ne permet pas de confirmer un fait."
                ),
                citations=[],
                uncertainties=[
                    "Aucun extrait textuel ne permet de vérifier l'observation."
                ],
                clarification_question=(
                    "Ajoutez une question textuelle ou une référence lisible."
                ),
                proposed_action=None,
                mode="abstention",
            )
        evidence_index = next(
            index for index, item in enumerate(evidence) if item is text_evidence
        )
        return _response(
            status="answered",
            answer=f"Extrait documentaire : « {text_evidence['text'][:1500]} »",
            citations=[citations_by_id[_citation_id(evidence_index)]],
            uncertainties=[],
            clarification_question=None,
            proposed_action=None,
            mode="extractive",
        )

    evidence_payload = [
        {
            "citation_id": _citation_id(index),
            **_citation_from_evidence(item),
            "text": str(item.get("text", ""))[:5_000],
            "point_id": item.get("point_id"),
        }
        for index, item in enumerate(evidence)
    ]
    user_prompt = _ANSWER_PROMPT["user_template"].format(
        question=question,
        evidence=json.dumps(evidence_payload, ensure_ascii=False, sort_keys=True),
        image_summary=(
            "Une photographie utilisateur est jointe."
            if image_bytes is not None
            else "Aucune photographie n'est jointe."
        ),
    )
    request = VLMRequest(
        system_prompt=_ANSWER_PROMPT["system"],
        user_prompt=user_prompt,
        image_bytes=image_bytes,
        image_media_type=image_media_type,
    )
    try:
        content = provider.complete(request)
    except VLMProviderError:
        raise
    additional_evidence = getattr(provider, "additional_evidence", [])
    if isinstance(additional_evidence, list):
        evidence = [*evidence, *additional_evidence]
    citations_by_id = {
        _citation_id(index): _citation_from_evidence(item)
        for index, item in enumerate(evidence)
    }
    try:
        return _parse_answer(content, citations_by_id)
    except ValueError as exc:
        raise VLMProviderError(
            "The answer provider returned an invalid or unsupported answer."
        ) from exc
