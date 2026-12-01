#!/usr/bin/env python3
"""Prepare deterministic reranker pairs from the synthetic PDF universe."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.generate_documents import (
    DEFAULT_UNIVERSE,
    build_document_specs,
    load_universe,
)


DEFAULT_DOCUMENT_DIR = ROOT / "data" / "generated"
DEFAULT_OUTPUT_DIR = ROOT / "data"
DEFAULT_PREVIEW_PATH = ROOT / "data" / "reranker_preview.jsonl"
CITATION_RE = re.compile(
    r"^document_id=(?P<document_id>.*?) \| version=(?P<version>.*?) "
    r"\| page=(?P<page>\d+)(?: \| element_id=(?P<element_id>.*))?$"
)
TOKEN_RE = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*", re.UNICODE)
STOPWORDS = {
    "a", "au", "aux", "avec", "ce", "ces", "cette", "dans", "de", "des",
    "du", "elle", "en", "et", "il", "la", "le", "les", "leur", "leurs",
    "lorsque", "ma", "mais", "me", "mon", "ne", "nos", "notre", "nous",
    "on", "ou", "par", "pas", "pour", "que", "quel", "quelle", "quels",
    "quelles", "qui", "sa", "sans", "se", "son", "sur", "ta", "te", "tes",
    "toi", "ton", "tous", "tout", "toute", "un", "une", "vos", "votre",
    "vous", "y", "est", "sont", "fait", "faire", "donne", "donner",
    "signifie", "signification", "correspond", "correspondance", "indique",
    "selon", "indique", "dit", "dire", "trouve", "retrouve", "explique",
}


@dataclass(frozen=True)
class Passage:
    document_id: str
    version: str
    page: int
    element_id: str
    text: str
    family_ids: frozenset[str]
    split: str
    category: str
    entity_id: str | None

    @property
    def key(self) -> tuple[str, str, int, str]:
        return (self.document_id, self.version, self.page, self.element_id)

    def as_record(self) -> dict[str, Any]:
        return {
            "passage": self.text,
            "document_id": self.document_id,
            "version": self.version,
            "page": self.page,
            "element_id": self.element_id,
        }


@dataclass(frozen=True)
class Anchor:
    kind: str
    family_id: str
    split: str
    positive: Passage
    subject_id: str
    question_context: dict[str, str]
    preferred_hard_negative: Passage | None = None


def _tokenize(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return [
        token
        for token in TOKEN_RE.findall(normalized)
        if token not in STOPWORDS and len(token) > 1
    ]


def _clean_passage_lines(lines: list[str]) -> str:
    cleaned = [
        line.strip()
        for line in lines
        if line.strip()
        and not line.startswith("MAINTiDOC")
        and not line.startswith("document_id=")
    ]
    return " ".join(cleaned)


def _page_heading(lines: list[str]) -> str:
    heading_lines: list[str] = []
    for line in lines:
        if line.startswith("document_id="):
            continue
        if line.startswith("MAINTiDOC"):
            continue
        if line.strip():
            heading_lines.append(line.strip())
        if len(heading_lines) == 2:
            break
    return " — ".join(heading_lines)


def _passage_category(element_id: str) -> tuple[str, str | None]:
    prefixes = {
        "alarm:": "alarm",
        "indicator:": "indicator",
        "family:": "family",
        "models:": "models",
        "part:": "part",
        "plate:": "plate",
        "procedure:": "procedure",
        "conflict:": "conflict",
        "archive:": "archive",
        "absence:": "absent",
        "visual:": "visual",
        "model:": "model",
        "index:": "index",
        "warning:": "warning",
        "scope:": "scope",
    }
    for prefix, category in prefixes.items():
        if element_id.startswith(prefix):
            value = element_id.removeprefix(prefix)
            if category == "procedure" and ":step:" in value:
                value = value.split(":step:", maxsplit=1)[0]
            elif category in {"conflict", "absence"}:
                value = value.split(":", maxsplit=1)[0]
            elif category == "visual":
                value = value.split(":", maxsplit=1)[0]
            elif category in {"part", "alarm", "indicator", "model"}:
                value = value.split(":", maxsplit=1)[0]
            return category, value
    return "other", None


def _families_for_document(
    specification: dict[str, Any],
    universe: dict[str, Any],
) -> frozenset[str]:
    template = specification["template"]
    if "family_id" in specification:
        return frozenset({specification["family_id"]})
    if template == "alarm-card":
        alarm = next(
            item
            for item in universe["alarms"]
            if item["id"] == specification["entity_id"]
        )
        return frozenset({alarm["family_id"]})
    if template == "nameplate-card":
        model = next(
            item
            for item in universe["models"]
            if item["id"] == specification["entity_id"]
        )
        return frozenset({model["family_id"]})
    if template == "part-card":
        part = next(
            item
            for item in universe["parts"]
            if item["id"] == specification["entity_id"]
        )
        return frozenset({part["family_id"]})
    if template == "contradiction-card":
        scenario = next(
            item
            for item in universe["scenarios"]["contradictions"]
            if item["id"] == specification["scenario_id"]
        )
        alarm = next(
            item for item in universe["alarms"]
            if item["id"] == scenario["subject_alarm_id"]
        )
        return frozenset({alarm["family_id"]})
    if template == "historical-manual":
        return frozenset({universe["scenarios"]["historical_manual"]["family_id"]})
    if template == "missing-information":
        return frozenset({universe["scenarios"]["absent_information"]["family_id"]})
    if template == "visual-similarity":
        scenario = next(
            item
            for item in universe["scenarios"]["visual_similarities"]
            if item["id"] == specification["scenario_id"]
        )
        return frozenset(
            next(
                alarm["family_id"]
                for alarm in universe["alarms"]
                if alarm["id"] == alarm_id
            )
            for alarm_id in scenario["alarm_ids"]
        )
    if template in {"reference", "universe-index"}:
        return frozenset(family["id"] for family in universe["families"])
    raise ValueError(f"No family mapping for document template {template!r}.")


def _evaluation_split(seed: int, document_ids: set[str]) -> dict[str, str]:
    if len(document_ids) < 2:
        raise ValueError("The evaluation family needs at least two source documents.")

    parent = {document_id: document_id for document_id in document_ids}

    def find(document_id: str) -> str:
        while parent[document_id] != document_id:
            parent[document_id] = parent[parent[document_id]]
            document_id = parent[document_id]
        return document_id

    def union(first: str, second: str) -> None:
        if first not in parent or second not in parent:
            raise ValueError(
                f"Required validation scenario documents are missing: {first}, {second}."
            )
        root_a = find(first)
        root_b = find(second)
        if root_a != root_b:
            parent[root_b] = root_a

    union(
        "MDOC-CONFLICT-CMP-A01",
        "MDOC-PROC-CMP-PROC-HANDLE-UNCERTAINTY",
    )
    union(
        "MDOC-CONFLICT-CMP-A01",
        "MDOC-ALM-CMP-A01",
    )
    union(
        "MDOC-ABSENT-CMP-A01",
        "MDOC-ALM-CMP-A01",
    )

    components: dict[str, list[str]] = {}
    for document_id in document_ids:
        components.setdefault(find(document_id), []).append(document_id)
    ordered_components = sorted(
        components.values(),
        key=lambda members: (
            -len(members),
            hashlib.sha256(
                f"{seed}:evaluation-group:{'|'.join(sorted(members))}".encode("utf-8")
            ).digest(),
        ),
    )

    split_by_document: dict[str, str] = {}
    split_counts = {"val": 0, "test": 0}
    for members in ordered_components:
        tie_seed = hashlib.sha256(
            f"{seed}:evaluation-side:{'|'.join(sorted(members))}".encode("utf-8")
        ).digest()[0]
        if split_counts["val"] < split_counts["test"]:
            split = "val"
        elif split_counts["test"] < split_counts["val"]:
            split = "test"
        else:
            split = "val" if tie_seed % 2 == 0 else "test"
        for document_id in members:
            split_by_document[document_id] = split
        split_counts[split] += len(members)
    if set(split_by_document.values()) != {"val", "test"}:
        raise ValueError("Evaluation documents could not be divided between val and test.")
    return split_by_document


def assign_documents_to_splits(
    universe: dict[str, Any],
    specifications: list[dict[str, Any]],
) -> tuple[dict[str, str], dict[str, frozenset[str]]]:
    configuration = universe["reranker_dataset"]
    train_family = configuration["train_family_id"]
    evaluation_family = configuration["evaluation_family_id"]
    if train_family == evaluation_family:
        raise ValueError("Training and evaluation families must be distinct.")
    family_ids = {family["id"] for family in universe["families"]}
    if train_family not in family_ids or evaluation_family not in family_ids:
        raise ValueError("Reranker split refers to a family absent from the universe.")

    document_families = {
        specification["document_id"]: _families_for_document(specification, universe)
        for specification in specifications
    }
    evaluation_documents = {
        document_id
        for document_id, families in document_families.items()
        if evaluation_family in families
    }
    evaluation_splits = _evaluation_split(universe["seed"], evaluation_documents)

    split_by_document: dict[str, str] = {}
    for document_id, families in document_families.items():
        if train_family in families and evaluation_family not in families:
            split_by_document[document_id] = "train"
        elif evaluation_family in families:
            split_by_document[document_id] = evaluation_splits[document_id]
        else:
            raise ValueError(
                f"Document {document_id} cannot be assigned without crossing "
                "the configured equipment-family split."
            )
    return split_by_document, document_families


def extract_passages(
    specification: dict[str, Any],
    pdf_path: Path,
    split: str,
    family_ids: frozenset[str],
) -> list[Passage]:
    if not pdf_path.is_file():
        raise FileNotFoundError(f"Source PDF not found for reranker generation: {pdf_path}")

    passages: list[Passage] = []
    reader = PdfReader(str(pdf_path))
    for page_number, pdf_page in enumerate(reader.pages, start=1):
        page_text = pdf_page.extract_text() or ""
        lines = page_text.splitlines()
        heading = _page_heading(lines)
        pending: list[str] = []
        for line in lines:
            match = CITATION_RE.match(line.strip())
            if match:
                element_id = match.group("element_id")
                if element_id:
                    body = _clean_passage_lines(pending)
                    category, entity_id = _passage_category(element_id)
                    text = " — ".join(part for part in (heading, body) if part)
                    if text:
                        passages.append(
                            Passage(
                                document_id=match.group("document_id"),
                                version=match.group("version"),
                                page=int(match.group("page")),
                                element_id=element_id,
                                text=text,
                                family_ids=family_ids,
                                split=split,
                                category=category,
                                entity_id=entity_id,
                            )
                        )
                pending = []
            else:
                pending.append(line)
    return passages


def _find_passage(
    passages: list[Passage],
    document_id: str,
    element_id: str,
) -> Passage:
    matches = [
        passage
        for passage in passages
        if passage.document_id == document_id and passage.element_id == element_id
    ]
    if len(matches) != 1:
        raise ValueError(
            f"Expected one cited source for {document_id}/{element_id}, found {len(matches)}."
        )
    return matches[0]


def _family_name(universe: dict[str, Any], family_id: str) -> str:
    return next(family["name"] for family in universe["families"] if family["id"] == family_id)


def build_anchors(
    universe: dict[str, Any],
    specifications: list[dict[str, Any]],
    split_by_document: dict[str, str],
    document_families: dict[str, frozenset[str]],
    passages: list[Passage],
) -> list[Anchor]:
    configuration = universe["reranker_dataset"]
    train_family = configuration["train_family_id"]
    evaluation_family = configuration["evaluation_family_id"]
    anchors: list[Anchor] = []

    for alarm in universe["alarms"]:
        doc_id = f"MDOC-ALM-{alarm['id']}"
        conflicting_scenario = next(
            (
                scenario
                for scenario in universe["scenarios"]["contradictions"]
                if scenario["subject_alarm_id"] == alarm["id"]
            ),
            None,
        )
        preferred_negative = (
            _find_passage(
                passages,
                conflicting_scenario["conflicting_document_id"],
                f"conflict:{conflicting_scenario['id']}:conflicting",
            )
            if conflicting_scenario
            else None
        )
        anchors.append(
            Anchor(
                kind="alarm",
                family_id=alarm["family_id"],
                split=split_by_document[doc_id],
                positive=_find_passage(passages, doc_id, f"alarm:{alarm['id']}"),
                subject_id=alarm["id"],
                question_context={
                    "family": _family_name(universe, alarm["family_id"]),
                    "family_id": alarm["family_id"],
                    "code": alarm["id"],
                    "description": alarm["description"],
                },
                preferred_hard_negative=preferred_negative,
            )
        )

    for part in universe["parts"]:
        doc_id = f"MDOC-PART-{part['id']}"
        anchors.append(
            Anchor(
                kind="part",
                family_id=part["family_id"],
                split=split_by_document[doc_id],
                positive=_find_passage(
                    passages, doc_id, f"part:{part['id']}:name"
                ),
                subject_id=part["id"],
                question_context={
                    "family": _family_name(universe, part["family_id"]),
                    "family_id": part["family_id"],
                    "code": part["id"],
                    "name": part["name"],
                },
            )
        )

    procedures = {procedure["id"]: procedure for procedure in universe["procedures"]}
    family_map = {family["id"]: family for family in universe["families"]}
    for family in universe["families"]:
        family_id = family["id"]
        for procedure_id in family["procedure_ids"]:
            procedure = procedures[procedure_id]
            doc_id = f"MDOC-PROC-{family_id}-{procedure_id}"
            for step_index, step in enumerate(procedure["steps"], start=1):
                element_id = f"procedure:{procedure_id}:step:{step_index:02d}"
                anchors.append(
                    Anchor(
                        kind="procedure",
                        family_id=family_id,
                        split=split_by_document[doc_id],
                        positive=_find_passage(passages, doc_id, element_id),
                        subject_id=f"{procedure_id}:step:{step_index:02d}",
                        question_context={
                            "family": family_map[family_id]["name"],
                            "family_id": family_id,
                            "title": procedure["title"],
                            "step": step,
                        },
                    )
                )

    for model in universe["models"]:
        doc_id = f"MDOC-PLATE-{model['id']}"
        anchors.append(
            Anchor(
                kind="model",
                family_id=model["family_id"],
                split=split_by_document[doc_id],
                positive=_find_passage(
                    passages, doc_id, f"plate:{model['id']}:serial"
                ),
                subject_id=model["id"],
                question_context={
                    "family": _family_name(universe, model["family_id"]),
                    "family_id": model["family_id"],
                    "model": model["id"],
                    "serial": model["synthetic_serial"],
                },
            )
        )

    for scenario in universe["scenarios"]["visual_similarities"]:
        doc_id = f"MDOC-{scenario['id']}"
        for alarm_id in scenario["alarm_ids"]:
            alarm = next(item for item in universe["alarms"] if item["id"] == alarm_id)
            family_id = alarm["family_id"]
            if family_id != evaluation_family:
                continue
            indicator = next(
                item
                for item in universe["indicators"]
                if item["id"] == alarm["indicator_id"]
            )
            anchors.append(
                Anchor(
                    kind="visual",
                    family_id=family_id,
                    split=split_by_document[doc_id],
                    positive=_find_passage(
                        passages,
                        doc_id,
                        f"visual:{scenario['id']}:alarm:{alarm_id}",
                    ),
                    subject_id=alarm_id,
                    question_context={
                        "family": _family_name(universe, family_id),
                        "family_id": family_id,
                        "code": alarm_id,
                        "color": indicator["color"],
                        "behavior": indicator["behavior"],
                        "description": alarm["description"],
                        "scenario_id": scenario["id"],
                    },
                )
            )

    for scenario in universe["scenarios"]["contradictions"]:
        alarm = next(
            item for item in universe["alarms"]
            if item["id"] == scenario["subject_alarm_id"]
        )
        family_id = alarm["family_id"]
        procedure_id = "PROC-HANDLE-UNCERTAINTY"
        procedure_doc = f"MDOC-PROC-{family_id}-{procedure_id}"
        positive = _find_passage(
            passages,
            procedure_doc,
            f"procedure:{procedure_id}:step:01",
        )
        preferred_negative = _find_passage(
            passages,
            scenario["conflicting_document_id"],
            f"conflict:{scenario['id']}:conflicting",
        )
        anchors.append(
            Anchor(
                kind="contradiction",
                family_id=family_id,
                split=positive.split,
                positive=positive,
                subject_id=scenario["id"],
                question_context={
                    "family": _family_name(universe, family_id),
                    "family_id": family_id,
                    "code": alarm["id"],
                },
                preferred_hard_negative=preferred_negative,
            )
        )

    historical = universe["scenarios"]["historical_manual"]
    historical_alarm = next(
        item
        for item in universe["alarms"]
        if item["id"] == historical["subject_alarm_id"]
    )
    current_doc = f"MDOC-ALM-{historical_alarm['id']}"
    archive_doc = historical["document_id"]
    anchors.append(
        Anchor(
            kind="historical",
            family_id=historical["family_id"],
            split=split_by_document[current_doc],
            positive=_find_passage(
                passages, current_doc, f"alarm:{historical_alarm['id']}"
            ),
            subject_id=historical_alarm["id"],
            question_context={
                "family": _family_name(universe, historical["family_id"]),
                "family_id": historical["family_id"],
                "code": historical_alarm["id"],
                "current_version": universe["version"],
            },
            preferred_hard_negative=_find_passage(
                passages, archive_doc, f"archive:alarm:{historical_alarm['id']}"
            ),
        )
    )

    absent = universe["scenarios"]["absent_information"]
    absent_doc = absent["document_id"]
    absent_alarm = next(
        item
        for item in universe["alarms"]
        if item["id"] == absent["subject_alarm_id"]
    )
    anchors.append(
        Anchor(
            kind="absent",
            family_id=absent["family_id"],
            split=split_by_document[absent_doc],
            positive=_find_passage(
                passages,
                absent_doc,
                f"absence:{absent['id']}:value",
            ),
            subject_id=absent["id"],
            question_context={
                "family": _family_name(universe, absent["family_id"]),
                "family_id": absent["family_id"],
                "code": absent_alarm["id"],
                "requested": absent["requested_information"],
            },
            preferred_hard_negative=_find_passage(
                passages,
                f"MDOC-ALM-{absent_alarm['id']}",
                f"alarm:{absent_alarm['id']}",
            ),
        )
    )

    if any(anchor.positive.document_id not in split_by_document for anchor in anchors):
        raise ValueError("A positive passage comes from an unassigned source document.")
    if any(anchor.positive.split not in {"train", "val", "test"} for anchor in anchors):
        raise ValueError("A positive passage has an invalid split.")
    if any(
        anchor.split != anchor.positive.split
        for anchor in anchors
    ):
        raise ValueError("An anchor and its positive passage have different splits.")
    return anchors


def _question_template_count(anchor: Anchor) -> int:
    return {
        "alarm": 8,
        "part": 6,
        "procedure": 5,
        "model": 5,
        "visual": 5,
        "contradiction": 5,
        "historical": 4,
        "absent": 5,
    }[anchor.kind]


def _question_template(anchor: Anchor, variant: int) -> str:
    context = anchor.question_context
    choices: dict[str, tuple[str, ...]] = {
        "alarm": (
            "Que signifie le code {code} sur la fiche courante de la famille {family} ?",
            "Pour la famille {family}, quelle signification porte la fiche d'alarme courante {code} ?",
            "Dans le référentiel courant de {family}, que décrit {code} ?",
            "La fiche courante de {code}, famille {family} : quelle signification y est documentée ?",
            "Je consulte la fiche courante de {code}, famille {family}. Qu'est-ce qu'elle précise ?",
            "Dans la documentation courante de {family}, que veut dire {code} ?",
            "Quelle description associe la fiche courante à {code} dans l'univers {family} ?",
            "À quoi renvoie exactement le code {code} sur la fiche courante de {family} ?",
        ),
        "part": (
            "Dans l'univers {family}, quelle pièce porte le code {code} ?",
            "La référence {code} correspond à quelle pièce de {family} ?",
            "Pour {family}, tu peux identifier la pièce {code} ?",
            "Quel est le nom associé à la pièce {code} dans le catalogue {family} ?",
            "Dans la famille {family}, qu'est-ce que désigne {code} ?",
            "Je cherche {code} dans les pièces de {family} : quel est son nom ?",
        ),
        "procedure": (),
        "model": (
            "Sur {family}, quel numéro de série fictif porte le modèle {model} ?",
            "Je cherche la plaque de {model} ({family}) : quelle série fictive est inscrite ?",
            "Quel numéro de série de démonstration est indiqué pour {model} ?",
            "Pour le modèle {model} de {family}, que donne la plaque signalétique ?",
            "Sur {family}, la plaque de {model} indique quelle série ?",
        ),
        "visual": (
            "Sur le {family}, le voyant {color} {behavior} correspond à quel code ?",
            "Pour {family}, j'ai un voyant {color} {behavior} : quelle fiche donne le bon code ?",
            "Dans l'exercice {scenario_id}, quel code est associé à ce voyant sur {family} ?",
            "Voyant {color} {behavior} sur {family} : quelle alarme est documentée ?",
            "Dans la famille {family}, quel code correspond au voyant {color} {behavior} ?",
        ),
        "contradiction": (
            "Deux documents se contredisent pour {code}. Quelle conduite est prévue ?",
            "Dans le cas {code} de {family}, comment traiter les deux descriptions différentes ?",
            "Vite, les sources divergent sur {code} : quelle règle suivre ?",
            "Si les notices ne sont pas d'accord sur {code}, que doit-on signaler ?",
            "Pour {code} ({family}), quelle procédure appliquer quand les documents divergent ?",
        ),
        "historical": (
            "Pour {code} sur {family}, quelle signification donne la fiche courante ?",
            "Le manuel archivé diffère : que dit la fiche courante pour {code} ?",
            "Quelle description est associée à {code} dans la version actuelle, pas dans l'archive ?",
            "Entre l'archive et la référence {current_version}, quel sens courant est documenté pour {code} ?",
        ),
        "absent": (
            "Quelle valeur numérique du seuil de {code} est donnée dans le corpus ?",
            "Sur {family}, tu connais le seuil chiffré associé à {code} d'après ces documents ?",
            "Le seuil exact de {requested} est-il documenté pour {code} ?",
            "Vite, quelle température précise faut-il lire pour l'alarme {code} ?",
            "Pour {code} sur {family}, donne le seuil en chiffre indiqué par les documents.",
        ),
    }
    if anchor.kind == "procedure":
        step = context["step"].casefold()
        focus_options = (
            (("relever l'identifiant",), "identifier le modèle au départ"),
            (("associer cet identifiant",), "relier l'identifiant du modèle à sa famille"),
            (("si l'identifiant est absent",), "traiter un identifiant absent ou ambigu"),
            (("relever le code d'alarme",), "commencer la recherche d'une alarme"),
            (("verifier que le code", "vérifier que le code"), "vérifier l'association entre le code et son voyant"),
            (("restituer uniquement",), "restituer une signification documentée avec sa source"),
            (("si le modele", "si le modèle"), "réagir quand modèle, code ou voyant ne peut pas être confirmé"),
            (
                ("signaler explicitement",),
                "mentionner explicitement les informations illisibles, absentes ou contradictoires",
            ),
            (("distinguer les faits",), "séparer les faits sourcés des hypothèses"),
            (("demander une precision", "demander une précision"), "traiter une information manquante ou ambiguë"),
            (("preparer un brouillon", "préparer un brouillon"), "choisir les informations à reprendre dans le brouillon"),
            (("presenter le contenu exact", "présenter le contenu exact"), "faire approuver le contenu exact du ticket"),
            (("ne jamais creer", "ne jamais créer"), "créer un ticket seulement après approbation"),
            (("si le contenu change",), "réagir à une modification après approbation"),
        )
        focus = next(
            (description for matches, description in focus_options if any(term in step for term in matches)),
            "appliquer l'étape documentaire décrite",
        )
        procedure_questions = (
            "Dans « {title} » de {family}, que faut-il faire pour {focus} ?",
            "Selon la procédure « {title} » de {family}, quelle règle traite le cas suivant : {focus} ?",
            "Pour {family}, que prévoit « {title} » quand il faut {focus} ?",
            "Je consulte « {title} » de {family} : quelle consigne couvre ce cas — {focus} ?",
            "Dans le référentiel de {family}, que dit « {title} » pour {focus} ?",
        )
        return procedure_questions[variant % len(procedure_questions)].format(
            **context,
            focus=focus,
        )
    template = choices[anchor.kind][variant % len(choices[anchor.kind])]
    return template.format(**context)


def make_question(anchor: Anchor, variant: int, style: str) -> str:
    template_count = _question_template_count(anchor)
    question = _question_template(anchor, variant % template_count)
    prefixes = {
        "technicien_presse": (
            "Urgent, vite : ",
            "Question express, ",
            "Je suis pressé : ",
            "Au plus court, ",
            "Besoin rapide : ",
            "En intervention de démonstration, ",
        ),
        "fautes_de_frappe": ("", "stp ", "tu peux me dire ", "je retrouve pas la fiche, "),
        "abreviations": ("", "stp ", "question rapide : ", "pour mon CR, "),
        "question_vague": (
            "Je ne retrouve plus l'info, ",
            "À propos de cette fiche, ",
            "Sur cet équipement fictif, ",
            "J'ai un doute : ",
            "Je regarde le voyant, ",
        ),
        "formulation_directe": ("", "Question : ", "Dans le corpus, ", "Je vérifie : "),
    }
    prefix_options = prefixes[style]
    prefix_index = (variant // template_count) % len(prefix_options)
    prefix = prefix_options[prefix_index]

    if style == "technicien_presse":
        suffixes = ("", " stp.", " merci.", " en bref.")
        suffix_index = (
            variant // (template_count * len(prefix_options))
        ) % len(suffixes)
        suffix = suffixes[suffix_index]
        return prefix + question[0].lower() + question[1:-1] + suffix
    if style == "fautes_de_frappe":
        typo_sets = (
            ("signifie", "signife"),
            ("famille", "famile"),
            ("alarme", "alrame"),
            ("document", "documment"),
            ("pression", "presion"),
            ("température", "temprature"),
            ("étape", "etape"),
            ("série", "serie"),
            ("signalétique", "signaletique"),
            ("contradictoire", "contradictoire"),
            ("pièce", "piece"),
            ("procédure", "procudure"),
            ("voyant", "voyent"),
            ("modèle", "modele"),
            ("quelle", "kel"),
        )
        applicable = [
            (target, replacement)
            for target, replacement in typo_sets
            if target in question.casefold() and target != replacement
        ]
        if applicable:
            target, replacement = applicable[variant % len(applicable)]
            position = question.casefold().find(target)
            question = question[:position] + replacement + question[position + len(target):]
        else:
            question += (" svpp", " stp svp", " mercii")[variant % 3]
        suffixes = ("", " réponse courte svp.", " pour confirmer.", " merci.")
        suffix_index = (
            variant // (template_count * len(prefix_options))
        ) % len(suffixes)
        return prefix + question + suffixes[suffix_index]
    if style == "abreviations":
        abbreviations = (
            ("famille", "fam."),
            ("documentation", "doc."),
            ("alarme", "al."),
            ("modèle", "mod."),
            ("numéro", "n°"),
            ("procédure", "proc."),
            ("signalétique", "sign."),
        )
        applicable = [
            (target, replacement)
            for target, replacement in abbreviations
            if target in question.casefold()
        ]
        if applicable:
            target, replacement = applicable[variant % len(applicable)]
            position = question.casefold().find(target)
            question = question[:position] + replacement + question[position + len(target):]
        else:
            question = question.replace("Dans", "Ds", 1)
        suffixes = ("", " merci.", " pour confirmer.", " en bref.")
        suffix_index = (
            variant // (template_count * len(prefix_options))
        ) % len(suffixes)
        return prefix + question + suffixes[suffix_index]
    if style == "question_vague":
        suffix = (
            " c'est quoi déjà ?",
            " tu vois ?",
            " tu me rappelles ?",
            " je dois retenir quoi ?",
            " ça dit quoi ?",
        )[
            (
                variant
                // (template_count * len(prefix_options))
            )
            % 5
        ]
        return prefix + question[0].lower() + question[1:].rstrip(" ?.") + suffix
    suffixes = ("", " Merci pour le détail.", " Réponse courte attendue.", " Pour le compte rendu.")
    suffix_index = (
        variant // (template_count * len(prefix_options))
    ) % len(suffixes)
    return prefix + question + suffixes[suffix_index]


def _bm25_scores(query: str, candidates: list[Passage]) -> dict[tuple[str, str, int, str], float]:
    if not candidates:
        return {}
    tokenized = [_tokenize(passage.text) for passage in candidates]
    document_frequency: Counter[str] = Counter()
    for tokens in tokenized:
        document_frequency.update(set(tokens))
    average_length = sum(map(len, tokenized)) / max(len(tokenized), 1)
    query_tokens = _tokenize(query)
    scores: dict[tuple[str, str, int, str], float] = {}
    for passage, tokens in zip(candidates, tokenized):
        frequencies = Counter(tokens)
        score = 0.0
        for token in query_tokens:
            frequency = frequencies[token]
            if frequency == 0:
                continue
            inverse_document_frequency = math.log(
                1
                + (
                    len(candidates) - document_frequency[token] + 0.5
                )
                / (document_frequency[token] + 0.5)
            )
            denominator = frequency + 1.5 * (
                1 - 0.75 + 0.75 * len(tokens) / max(average_length, 1)
            )
            score += inverse_document_frequency * frequency * 2.5 / denominator
        scores[passage.key] = score
    return scores


def _eligible_hard_categories(kind: str) -> set[str]:
    return {
        "alarm": {"alarm", "archive", "conflict"},
        "part": {"part"},
        "procedure": {"procedure"},
        "model": {"plate", "model"},
        "visual": {"visual", "alarm"},
        "contradiction": {"conflict", "procedure"},
        "historical": {"archive", "alarm"},
        "absent": {"alarm", "absent"},
    }[kind]


def _choose_negative(
    anchor: Anchor,
    question: str,
    passages: list[Passage],
    configuration: dict[str, Any],
    *,
    easy: bool,
    seed: int,
) -> Passage:
    if anchor.preferred_hard_negative is not None and not easy:
        candidate = anchor.preferred_hard_negative
        if candidate.split != anchor.split:
            raise ValueError(
                f"Preferred negative {candidate.document_id} crosses the {anchor.split} split."
            )
        if candidate.key == anchor.positive.key:
            raise ValueError("A preferred negative cannot be the positive passage.")
        return candidate

    excluded_model_ids = (
        set(configuration["held_out_train_model_ids"])
        if anchor.split == "train"
        else set()
    )
    if easy:
        allowed_categories = {
            "family",
            "indicator",
            "scope",
            "warning",
            "index",
        } | (
            {"part", "procedure"}
            if anchor.kind in {"alarm", "visual", "model"}
            else {"alarm", "visual"}
        )
    else:
        allowed_categories = _eligible_hard_categories(anchor.kind)

    candidates = [
        passage
        for passage in passages
        if passage.split == anchor.split
        and anchor.family_id in passage.family_ids
        and passage.key != anchor.positive.key
        and passage.category in allowed_categories
        and not any(model_id in passage.text for model_id in excluded_model_ids)
        and not any(model_id in passage.document_id for model_id in excluded_model_ids)
        and _candidate_does_not_repeat_answer(anchor, passage)
        and _candidate_matches_anchor(anchor, passage, easy=easy)
    ]
    if not candidates and not easy:
        candidates = [
            passage
            for passage in passages
            if passage.split == anchor.split
            and anchor.family_id in passage.family_ids
            and passage.key != anchor.positive.key
            and passage.category not in {"warning", "scope"}
            and not any(model_id in passage.text for model_id in excluded_model_ids)
            and not any(model_id in passage.document_id for model_id in excluded_model_ids)
            and _candidate_does_not_repeat_answer(anchor, passage)
            and _candidate_matches_anchor(anchor, passage, easy=easy)
        ]
    if not candidates:
        raise ValueError(
            f"No {'easy' if easy else 'hard'} negative for "
            f"{anchor.kind}/{anchor.subject_id} in {anchor.split}."
        )

    scores = _bm25_scores(question, candidates)
    sorted_candidates = sorted(
        candidates,
        key=lambda passage: (
            scores[passage.key],
            passage.document_id,
            passage.element_id,
        ),
        reverse=not easy,
    )
    best_score = scores[sorted_candidates[0].key]
    tied = [
        passage
        for passage in sorted_candidates
        if scores[passage.key] == best_score
    ]
    return random.Random(seed).choice(tied)


def _candidate_does_not_repeat_answer(anchor: Anchor, candidate: Passage) -> bool:
    if candidate.key == anchor.positive.key:
        return False
    positive_tokens = set(_tokenize(anchor.positive.text))
    candidate_tokens = set(_tokenize(candidate.text))
    if positive_tokens:
        repeated_content = len(positive_tokens & candidate_tokens) / len(positive_tokens)
        if repeated_content >= 0.72:
            return False
    if anchor.kind in {"alarm", "historical", "visual"}:
        if candidate.category in {"alarm", "visual", "archive"}:
            return candidate.entity_id != anchor.subject_id
    if anchor.kind == "part" and candidate.category == "part":
        return candidate.entity_id != anchor.subject_id
    if anchor.kind == "model" and candidate.category in {"plate", "model"}:
        return candidate.entity_id != anchor.subject_id
    return True


def _candidate_matches_anchor(anchor: Anchor, candidate: Passage, *, easy: bool) -> bool:
    if easy:
        return True
    if anchor.kind == "visual":
        prefix = f"visual:{anchor.question_context['scenario_id']}:alarm:"
        return (
            candidate.category == "visual"
            and candidate.element_id.startswith(prefix)
            and candidate.key != anchor.positive.key
        )
    return True


def build_dataset(
    universe_path: Path,
    document_dir: Path,
    *,
    preview_count: int | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    universe = load_universe(universe_path)
    configuration = universe["reranker_dataset"]
    specifications = build_document_specs(universe)
    split_by_document, document_families = assign_documents_to_splits(
        universe, specifications
    )
    passages: list[Passage] = []
    for specification in specifications:
        document_id = specification["document_id"]
        filename = specification["filename"]
        passages.extend(
            extract_passages(
                specification,
                document_dir / filename,
                split_by_document[document_id],
                document_families[document_id],
            )
        )

    anchors = build_anchors(
        universe,
        specifications,
        split_by_document,
        document_families,
        passages,
    )
    anchors_by_split = {
        split: [
            anchor
            for anchor in anchors
            if anchor.split == split
            and not (
                split == "train"
                and any(
                    held_out_model in json.dumps(anchor.positive.as_record(), ensure_ascii=False)
                    or held_out_model in json.dumps(anchor.question_context, ensure_ascii=False)
                    for held_out_model in configuration["held_out_train_model_ids"]
                )
            )
        ]
        for split in ("train", "val", "test")
    }
    if preview_count is not None:
        if preview_count < 1:
            raise ValueError("Preview count must be at least one.")
        preview_order = ("train", "val", "test")
        target_counts = {split: 0 for split in preview_order}
        for index in range(preview_count):
            target_counts[preview_order[index % len(preview_order)]] += 1
        split_order = preview_order
    else:
        target_counts = configuration["split_counts"]
        split_order = ("train", "val", "test")
    dataset: dict[str, list[dict[str, Any]]] = {}
    global_index = 0
    question_styles = configuration["question_styles"]
    held_out_models = configuration["held_out_train_model_ids"]

    for split in split_order:
        if target_counts[split] == 0:
            continue
        split_anchors = anchors_by_split[split]
        if not split_anchors:
            raise ValueError(f"No positive anchors are available for the {split} split.")
        split_seed = universe["seed"] + (0 if split == "train" else 1 if split == "val" else 2)
        split_random = random.Random(split_seed)
        shuffled_anchors = list(split_anchors)
        split_random.shuffle(shuffled_anchors)

        records: list[dict[str, Any]] = []
        anchor_occurrences: Counter[tuple[str, str, str]] = Counter()
        split_variant_offset = {"train": 0, "val": 1, "test": 2}[split]
        for local_index in range(target_counts[split]):
            anchor = shuffled_anchors[local_index % len(shuffled_anchors)]
            anchor_key = (anchor.kind, anchor.subject_id, anchor.positive.document_id)
            variant = anchor_occurrences[anchor_key] + split_variant_offset
            anchor_occurrences[anchor_key] += 1

            style = question_styles[global_index % len(question_styles)]
            question = make_question(anchor, variant, style)
            easy_negative = global_index % 10 < 3
            example_seed = universe["seed"] + global_index
            hard_negative = _choose_negative(
                anchor,
                question,
                passages,
                configuration,
                easy=False,
                seed=example_seed,
            )
            easy_passage = (
                _choose_negative(
                    anchor,
                    question,
                    passages,
                    configuration,
                    easy=True,
                    seed=example_seed ^ 0x6A09E667,
                )
                if easy_negative
                else None
            )
            record = {
                "example_id": f"RERANK-{split.upper()}-{local_index + 1:04d}",
                "split": split,
                "family_id": anchor.family_id,
                "model_id": anchor.question_context.get("model"),
                "query_style": style,
                "question": question,
                "positive": anchor.positive.as_record(),
                "hard_negative": hard_negative.as_record(),
                "easy_negative": easy_passage.as_record() if easy_passage else None,
            }
            serialized = json.dumps(record, ensure_ascii=False)
            if split == "train" and any(model_id in serialized for model_id in held_out_models):
                raise ValueError(
                    "A held-out model identifier leaked into a training example: "
                    f"{record['example_id']}."
                )
            if anchor.positive.split != split or hard_negative.split != split:
                raise ValueError("A training pair crosses the document split.")
            if easy_passage and easy_passage.split != split:
                raise ValueError("An easy negative crosses the document split.")
            records.append(record)
            global_index += 1
        dataset[split] = records

    expected_total = (
        sum(target_counts.values())
        if preview_count is not None
        else configuration["target_example_count"]
    )
    if sum(map(len, dataset.values())) != expected_total:
        raise ValueError(
            f"Generated {sum(map(len, dataset.values()))} pairs, expected {expected_total}."
        )
    actual_easy = sum(
        record["easy_negative"] is not None
        for records in dataset.values()
        for record in records
    )
    if preview_count is None and actual_easy != configuration["easy_negative_count"]:
        raise ValueError(
            f"Generated {actual_easy} easy negatives, "
            f"expected {configuration['easy_negative_count']}."
        )
    all_questions = [
        record["question"]
        for records in dataset.values()
        for record in records
    ]
    if len(all_questions) != len(set(all_questions)):
        raise ValueError("Generated reranker questions are not unique.")

    manifest = {
        "dataset_id": universe["dataset_id"],
        "universe_version": universe["version"],
        "seed": universe["seed"],
        "target_example_count": expected_total,
        "split_counts": {split: len(records) for split, records in dataset.items()},
        "easy_negative_count": actual_easy,
        "easy_negative_ratio": configuration["easy_negative_ratio"],
        "train_family_id": configuration["train_family_id"],
        "evaluation_family_id": configuration["evaluation_family_id"],
        "held_out_train_model_ids": held_out_models,
        "documents_by_split": {
            split: sorted(
                document_id
                for document_id, assigned_split in split_by_document.items()
                if assigned_split == split
            )
            for split in ("train", "val", "test")
        },
        "anchors_by_split": {
            split: len(anchors_by_split[split])
            for split in ("train", "val", "test")
        },
        "note": (
            "Train positif limité à la famille configurée ; val et test partagent "
            "la famille d'évaluation mais ont des documents disjoints."
        ),
    }
    if preview_count is None:
        validate_dataset(dataset, universe, split_by_document, manifest)
    return dataset, manifest


def validate_dataset(
    dataset: dict[str, list[dict[str, Any]]],
    universe: dict[str, Any],
    split_by_document: dict[str, str],
    manifest: dict[str, Any],
) -> None:
    configuration = universe["reranker_dataset"]
    all_docs: dict[str, set[str]] = {}
    expected_model = configuration["held_out_train_model_ids"]
    for split in ("train", "val", "test"):
        records = dataset.get(split)
        if len(records) != configuration["split_counts"][split]:
            raise ValueError(f"Incorrect example count for split {split}.")
        documents: set[str] = set()
        target_family = (
            configuration["train_family_id"]
            if split == "train"
            else configuration["evaluation_family_id"]
        )
        for record in records:
            if record["split"] != split or record["family_id"] != target_family:
                raise ValueError(f"Incorrect family assignment in example {record['example_id']}.")
            for field in ("positive", "hard_negative"):
                evidence = record[field]
                if evidence["document_id"] not in split_by_document:
                    raise ValueError(f"Unknown source document in {record['example_id']}.")
                if split_by_document[evidence["document_id"]] != split:
                    raise ValueError(
                        f"Source document crossed splits in {record['example_id']}."
                    )
                if evidence["page"] < 1 or not evidence["element_id"]:
                    raise ValueError(f"Invalid citation in {record['example_id']}.")
                documents.add(evidence["document_id"])
            easy = record["easy_negative"]
            if easy is not None:
                if split_by_document[easy["document_id"]] != split:
                    raise ValueError(
                        f"Easy negative crossed splits in {record['example_id']}."
                    )
                documents.add(easy["document_id"])
            if split == "train":
                serialized = json.dumps(record, ensure_ascii=False)
                if any(model_id in serialized for model_id in expected_model):
                    raise ValueError("A held-out model appears in the training split.")
        all_docs[split] = documents

    if all_docs["train"] & all_docs["val"]:
        raise ValueError("Train and val share a source document.")
    if all_docs["train"] & all_docs["test"]:
        raise ValueError("Train and test share a source document.")
    if all_docs["val"] & all_docs["test"]:
        raise ValueError("Val and test share a source document.")
    easy_count = sum(
        record["easy_negative"] is not None
        for records in dataset.values()
        for record in records
    )
    if easy_count != configuration["easy_negative_count"]:
        raise ValueError("The dataset has the wrong easy-negative count.")


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as destination:
        for record in records:
            destination.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
            destination.write("\n")


def write_preview(
    universe_path: Path,
    document_dir: Path,
    preview_path: Path,
    count: int | None = None,
) -> list[dict[str, Any]]:
    configured_count = load_universe(universe_path)["reranker_dataset"]["preview_example_count"]
    preview_count = configured_count if count is None else count
    if preview_count < 1:
        raise ValueError("Preview count must be at least one.")
    dataset, _manifest = build_dataset(
        universe_path,
        document_dir,
        preview_count=preview_count,
    )
    preview = [record for split in ("train", "val", "test") for record in dataset[split]]
    write_jsonl(preview_path, preview)
    return preview


def write_full_dataset(
    universe_path: Path,
    document_dir: Path,
    output_dir: Path,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    dataset, manifest = build_dataset(universe_path, document_dir)
    expected_names = {
        "reranker_train.jsonl",
        "reranker_val.jsonl",
        "reranker_test.jsonl",
        "reranker_manifest.json",
        "reranker_preview.jsonl",
    }
    existing = {path.name for path in output_dir.glob("reranker_*.jsonl")}
    unexpected = existing - expected_names
    if unexpected:
        raise ValueError(
            "Output directory contains unexpected reranker datasets; "
            f"refusing to overwrite or delete them: {sorted(unexpected)}"
        )

    for split, filename in (
        ("train", "reranker_train.jsonl"),
        ("val", "reranker_val.jsonl"),
        ("test", "reranker_test.jsonl"),
    ):
        write_jsonl(output_dir / filename, dataset[split])
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "reranker_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return dataset, manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Preview ten or generate reranker JSONL files from the synthetic corpus."
    )
    parser.add_argument("--universe", type=Path, default=DEFAULT_UNIVERSE)
    parser.add_argument("--documents", type=Path, default=DEFAULT_DOCUMENT_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--preview",
        action="store_true",
        help="Write only the configured preview; never write train, val, or test.",
    )
    mode.add_argument(
        "--generate",
        action="store_true",
        help="Write the complete configured train, val, and test datasets.",
    )
    parser.add_argument("--preview-count", type=int)
    parser.add_argument("--preview-output", type=Path, default=DEFAULT_PREVIEW_PATH)
    arguments = parser.parse_args()

    if arguments.preview:
        preview = write_preview(
            arguments.universe,
            arguments.documents,
            arguments.preview_output,
            count=arguments.preview_count,
        )
        print(f"Wrote {len(preview)} preview examples to {arguments.preview_output.resolve()}")
        for record in preview:
            print(
                f"{record['example_id']} [{record['split']}/{record['query_style']}] "
                f"positive={record['positive']['document_id']}/"
                f"{record['positive']['element_id']} "
                f"hard_negative={record['hard_negative']['document_id']}/"
                f"{record['hard_negative']['element_id']} "
                f"easy_negative={record['easy_negative'] is not None}"
            )
    else:
        dataset, manifest = write_full_dataset(
            arguments.universe,
            arguments.documents,
            arguments.output_dir,
        )
        print(
            f"Generated {sum(len(records) for records in dataset.values())} examples "
            f"from {arguments.output_dir.resolve()}"
        )
        for split, records in dataset.items():
            print(
                f"- {split}: {len(records)} examples; "
                f"{sum(record['easy_negative'] is not None for record in records)} easy negatives; "
                f"{len(manifest['documents_by_split'][split])} assigned source documents"
            )


if __name__ == "__main__":
    main()
