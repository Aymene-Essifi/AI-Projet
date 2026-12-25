"""Appels au modèle vision-langage local, avec prompts versionnés et délai strict."""

from __future__ import annotations

import base64
import io
import os
import time
from pathlib import Path
from typing import Any, TypeVar

import httpx
import yaml
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from ollama import ResponseError
from PIL import Image
from pydantic import BaseModel, ValidationError

PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
NOMS = ("answer_v1", "visual_analysis_v1", "evidence_check_v1", "ticket_draft_v1")
S = TypeVar("S", bound=BaseModel)


class ErreurModele(RuntimeError):
    """Appel au modèle impossible à exploiter."""


class ModeleIndisponible(ErreurModele):
    pass


class DelaiDepasse(ErreurModele):
    pass


class SortieNonConforme(ErreurModele):
    pass


def charger_prompts() -> dict[str, dict[str, Any]]:
    prompts = {
        nom: yaml.safe_load((PROMPTS / f"{nom}.yaml").read_text("utf-8"))
        for nom in NOMS
    }
    for nom, prompt in prompts.items():
        if prompt.get("name") != nom or not {"system", "user_template"} <= set(prompt):
            raise RuntimeError(f"Prompt invalide : {nom}.")
    return prompts


def reduire_image(image: bytes, cote_max: int) -> bytes:
    with Image.open(io.BytesIO(image)) as source:
        copie = source.convert("RGB")
    copie.thumbnail((cote_max, cote_max))
    sortie = io.BytesIO()
    copie.save(sortie, "JPEG", quality=85)
    return sortie.getvalue()


class ModeleLocal:
    """Le modèle rédige ; il n'a accès à aucun outil et ne décide d'aucun droit."""

    def __init__(self, limites: dict[str, Any], *, fabrique: Any = ChatOllama) -> None:
        self.nom = os.getenv("MAINTIDOC_MODEL") or "qwen3-vl:2b-instruct-q4_K_M"
        self.url = os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434"
        self.limites = limites
        self.prompts = charger_prompts()
        self._fabrique = fabrique

    def prechauffer(self) -> None:
        """Charge le modèle et son prompt principal avant la première question."""
        modele = self._fabrique(
            model=self.nom,
            base_url=self.url,
            temperature=0,
            num_ctx=self.limites["contexte_tokens"],
            num_predict=1,
            keep_alive=os.getenv("OLLAMA_KEEP_ALIVE") or "30m",
            client_kwargs={"timeout": 180},
        )
        modele.invoke([SystemMessage(content=self.prompts["answer_v1"]["system"]),
                       HumanMessage(content="Bonjour")])

    def generer(
        self,
        prompt: str,
        variables: dict[str, str],
        sortie: type[S],
        *,
        delai_s: float,
        schema: dict[str, Any] | None = None,
        image: bytes | None = None,
    ) -> S:
        if delai_s <= 1:
            raise DelaiDepasse("Budget de temps épuisé.")
        fin = time.monotonic() + delai_s
        modele = self._fabrique(
            model=self.nom,
            base_url=self.url,
            temperature=0,
            format=schema or sortie.model_json_schema(),
            num_ctx=self.limites["contexte_tokens"],
            num_predict=self.limites["tokens_generes_max"],
            keep_alive=os.getenv("OLLAMA_KEEP_ALIVE") or "30m",
            client_kwargs={"timeout": delai_s},
        )
        texte = self.prompts[prompt]["user_template"].format(**variables)
        contenu: str | list[dict[str, Any]] = texte
        if image is not None:
            donnees = base64.b64encode(
                reduire_image(image, self.limites["image_cote_max"])
            ).decode("ascii")
            contenu = [
                {"type": "text", "text": texte},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{donnees}"},
                },
            ]
        morceaux: list[str] = []
        try:
            # La lecture en flux permet d'interrompre la génération à l'échéance.
            for morceau in modele.stream(
                [
                    SystemMessage(content=self.prompts[prompt]["system"]),
                    HumanMessage(content=contenu),
                ]
            ):
                morceaux.append(str(morceau.content))
                if time.monotonic() > fin:
                    raise DelaiDepasse("Le modèle a dépassé le temps imparti.")
        except httpx.TimeoutException as exc:
            raise DelaiDepasse("Le modèle a dépassé le temps imparti.") from exc
        except (ConnectionError, httpx.HTTPError, ResponseError) as exc:
            raise ModeleIndisponible("Le modèle local est indisponible.") from exc
        try:
            return sortie.model_validate_json("".join(morceaux))
        except ValidationError as exc:
            raise SortieNonConforme("Sortie du modèle non conforme au schéma.") from exc
