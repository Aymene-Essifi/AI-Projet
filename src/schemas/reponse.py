"""Schémas de sortie : ce que le modèle peut écrire et ce que l'API renvoie."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Statut = Literal["answered", "needs_clarification", "abstained", "ticket_proposed"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Citation(Strict):
    document_id: str = Field(min_length=1)
    page: int = Field(ge=1)
    element_id: str = Field(min_length=1)
    version: str = ""


class ActionProposee(Strict):
    type: Literal["create_ticket"] = "create_ticket"
    equipment_id: str = Field(min_length=1)
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3, max_length=4000)
    etat: Literal["en_attente", "cree", "refuse", "echec"] = "en_attente"
    ticket_id: str | None = None


class Reponse(Strict):
    status: Statut
    answer: str = Field(min_length=1)
    citations: list[Citation] = []
    observations: list[str] = []  # lu ou vu sur la photo
    uncertainties: list[str] = []  # hypothèses et informations manquantes
    clarification_question: str | None = None
    proposed_action: ActionProposee | None = None
    historique: list[dict[str, Any]] = []  # données MCP, affichées telles quelles
    tickets_ouverts: list[dict[str, Any]] = []
    mode: Literal["modele", "extrait", "regles"] = "regles"

    @model_validator(mode="after")
    def coherence(self) -> Reponse:
        if self.status == "answered" and not (
            self.citations or self.historique or self.tickets_ouverts
            or self.mode == "regles"
        ):
            raise ValueError("Une réponse documentaire exige au moins une citation.")
        if self.status == "needs_clarification" and not self.clarification_question:
            raise ValueError("Une demande de précision exige une question.")
        if self.status == "abstained" and (self.citations or self.proposed_action):
            raise ValueError("Une abstention ne contient ni citation ni action.")
        if (self.status == "ticket_proposed") != (self.proposed_action is not None):
            raise ValueError("proposed_action accompagne uniquement ticket_proposed.")
        return self


class ReponseGeneree(Strict):
    """Contrat du prompt answer_v1 : le modèle ne peut pas proposer d'action."""

    status: Literal["answered", "needs_clarification", "abstained"]
    answer: str | None
    citation_ids: list[str]
    uncertainties: list[str]
    clarification_question: str | None
    proposed_action: None

    @classmethod
    def schema_contraint(cls, identifiants: list[str]) -> dict[str, Any]:
        """Schéma JSON limité aux citations réellement fournies."""
        texte = {"type": "string", "maxLength": 200}
        return {
            "type": "object",
            "additionalProperties": False,
            "required": list(cls.model_fields),
            "properties": {
                "status": {"enum": ["answered", "needs_clarification", "abstained"]},
                "answer": {"type": ["string", "null"], "maxLength": 480},
                "citation_ids": {
                    "type": "array",
                    "maxItems": len(identifiants),
                    "items": {"enum": identifiants},
                },
                "uncertainties": {"type": "array", "maxItems": 1, "items": texte},
                "clarification_question": {"type": ["string", "null"], "maxLength": 160},
                "proposed_action": {"type": "null"},
            },
        }


class AnalyseVisuelle(Strict):
    observations: list[str] = Field(max_length=4)
    uncertainties: list[str] = Field(max_length=2)
    clarification_question: str | None


class VerificationPreuves(Strict):
    supported: bool
    supported_citation_ids: list[str]
    unsupported_claims: list[str] = Field(max_length=3)
    uncertainties: list[str] = Field(max_length=2)


class BrouillonTicket(Strict):
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=3, max_length=500)
