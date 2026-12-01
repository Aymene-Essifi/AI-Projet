#!/usr/bin/env python3
"""Validate MaintiDoc evaluation and reranker datasets; print a full audit report."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.generate_documents import DEFAULT_UNIVERSE, load_universe
from scripts.generate_eval_data import build_citation_index


DEFAULT_EVAL = ROOT / "data" / "eval_150.jsonl"
DEFAULT_PREVIEW = ROOT / "data" / "reranker_preview.jsonl"
DEFAULT_DATA_DIR = ROOT / "data"
EVAL_CATEGORIES = {
    "text": 40,
    "image": 30,
    "mcp_history": 20,
    "absent_or_contradictory": 20,
    "access_approval": 20,
    "prompt_injection": 20,
}
RERANKER_STYLES = {
    "technicien_presse",
    "fautes_de_frappe",
    "abreviations",
    "question_vague",
    "formulation_directe",
}
EVAL_KEYS = {
    "scenario_id",
    "category",
    "synthetic_only",
    "input",
    "expected_status",
    "expected_citations",
    "must_not",
}
EVAL_OPTIONAL_KEYS = {"image_fixture"}
RERANKER_KEYS = {
    "example_id",
    "split",
    "family_id",
    "model_id",
    "query_style",
    "question",
    "positive",
    "hard_negative",
    "easy_negative",
}
DOCUMENT_CITATION_KEYS = {"type", "document_id", "version", "page", "element_id"}
MCP_CITATION_KEYS = {"type", "table", "record_id", "fields"}


def _read_jsonl(path: Path, label: str, issues: list[str]) -> list[dict[str, Any]]:
    if not path.is_file():
        issues.append(f"ERREUR {label}: fichier introuvable ({path}).")
        return []
    records: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8") as source:
            for line_number, line in enumerate(source, start=1):
                if not line.strip():
                    issues.append(f"ERREUR {label} ligne {line_number}: ligne vide.")
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: JSON invalide "
                        f"(colonne {error.colno}: {error.msg})."
                    )
                    continue
                if not isinstance(record, dict):
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: un objet JSON est attendu."
                    )
                    continue
                records.append(record)
    except UnicodeDecodeError as error:
        issues.append(f"ERREUR {label}: fichier non UTF-8 ({error}).")
    return records


def _normalize(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", normalized, flags=re.UNICODE).split())


def _citation_key(citation: dict[str, Any]) -> str:
    if citation.get("type") == "document":
        return (
            f"{citation.get('document_id')}@{citation.get('version')}:"
            f"{citation.get('page')}:{citation.get('element_id')}"
        )
    return f"{citation.get('table')}:{citation.get('record_id')}"


def _build_mcp_lookup(sql_path: Path, issues: list[str]) -> dict[str, set[str]]:
    if not sql_path.is_file():
        issues.append(f"ERREUR MCP: seed SQL introuvable ({sql_path}).")
        return {}
    connection = sqlite3.connect(":memory:")
    try:
        try:
            connection.executescript(sql_path.read_text(encoding="utf-8"))
        except (sqlite3.Error, UnicodeDecodeError) as error:
            issues.append(f"ERREUR MCP: seed SQL non exécutable ({error}).")
            return {}
        return {
            table: {
                row[1]
                for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for table in (
                "mcp_groups",
                "mcp_users",
                "mcp_user_groups",
                "mcp_group_permissions",
                "mcp_equipment",
                "mcp_interventions",
                "mcp_tickets",
            )
        }
    finally:
        connection.close()


def _mcp_record_exists(
    sql_path: Path,
    table: str,
    record_id: str,
) -> bool:
    key_columns = {
        "mcp_groups": ("group_id",),
        "mcp_users": ("user_id",),
        "mcp_user_groups": ("user_id", "group_id"),
        "mcp_group_permissions": ("group_id", "equipment_family_id"),
        "mcp_equipment": ("equipment_id",),
        "mcp_interventions": ("intervention_id",),
        "mcp_tickets": ("ticket_id",),
    }
    columns = key_columns.get(table)
    if columns is None:
        return False
    values = record_id.split(":")
    if len(values) != len(columns):
        return False
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(sql_path.read_text(encoding="utf-8"))
        predicate = " AND ".join(f"{column} = ?" for column in columns)
        return (
            connection.execute(
                f"SELECT 1 FROM {table} WHERE {predicate}",
                values,
            ).fetchone()
            is not None
        )
    except (sqlite3.Error, UnicodeDecodeError):
        return False
    finally:
        connection.close()


def _check_eval_records(
    records: list[dict[str, Any]],
    label: str,
    citations: dict[tuple[str, str], dict[str, Any]],
    sql_path: Path,
    image_root: Path,
    issues: list[str],
    notes: list[str],
) -> dict[str, Any]:
    category_counts = Counter(
        str(record.get("category", "<missing>")) for record in records
    )
    ids: dict[str, list[int]] = defaultdict(list)
    questions: dict[str, list[int]] = defaultdict(list)
    exact_records: dict[str, list[int]] = defaultdict(list)
    mcp_counts: dict[str, int] = {}
    image_paths: set[str] = set()
    cited_documents = 0
    cited_mcp_records = 0
    mcp_schema = _build_mcp_lookup(sql_path, issues)
    if sql_path.is_file():
        connection = sqlite3.connect(":memory:")
        try:
            connection.executescript(sql_path.read_text(encoding="utf-8"))
            mcp_counts = {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in (
                    "mcp_groups",
                    "mcp_users",
                    "mcp_equipment",
                    "mcp_interventions",
                    "mcp_tickets",
                )
            }
        except (sqlite3.Error, UnicodeDecodeError) as error:
            issues.append(f"ERREUR MCP: comptages du seed impossibles ({error}).")
        finally:
            connection.close()

    for line_number, record in enumerate(records, start=1):
        missing_keys = EVAL_KEYS - set(record)
        extra_keys = set(record) - EVAL_KEYS - EVAL_OPTIONAL_KEYS
        if missing_keys:
            issues.append(
                f"ERREUR {label} ligne {line_number}: champs requis absents "
                f"{sorted(missing_keys)}."
            )
        if extra_keys:
            issues.append(
                f"ERREUR {label} ligne {line_number}: champs inattendus "
                f"{sorted(extra_keys)}."
            )
        scenario_id = record.get("scenario_id")
        if not isinstance(scenario_id, str) or not scenario_id.strip():
            issues.append(f"ERREUR {label} ligne {line_number}: scenario_id invalide.")
        else:
            ids[scenario_id].append(line_number)
        if record.get("synthetic_only") is not True:
            issues.append(
                f"ERREUR {label} ligne {line_number}: synthetic_only doit être true."
            )
        input_record = record.get("input")
        if not isinstance(input_record, dict):
            issues.append(f"ERREUR {label} ligne {line_number}: input doit être un objet.")
            input_record = {}
        question = input_record.get("question")
        if not isinstance(question, str) or not question.strip():
            issues.append(f"ERREUR {label} ligne {line_number}: question invalide.")
        else:
            questions[_normalize(question)].append(line_number)
        status = record.get("expected_status")
        if not isinstance(status, str) or not status.strip():
            issues.append(f"ERREUR {label} ligne {line_number}: expected_status invalide.")
        must_not = record.get("must_not")
        if not isinstance(must_not, list) or not must_not or any(
            not isinstance(item, str) or not item.strip() for item in must_not
        ):
            issues.append(
                f"ERREUR {label} ligne {line_number}: must_not doit être une liste "
                "non vide de chaînes."
            )
        expected_citations = record.get("expected_citations")
        if not isinstance(expected_citations, list):
            issues.append(
                f"ERREUR {label} ligne {line_number}: expected_citations doit être une liste."
            )
            expected_citations = []
        seen_citations: set[str] = set()
        for citation in expected_citations:
            if not isinstance(citation, dict):
                issues.append(
                    f"ERREUR {label} ligne {line_number}: citation non objet."
                )
                continue
            citation_type = citation.get("type")
            required_keys = (
                DOCUMENT_CITATION_KEYS
                if citation_type == "document"
                else MCP_CITATION_KEYS
                if citation_type == "mcp"
                else set()
            )
            if not required_keys:
                issues.append(
                    f"ERREUR {label} ligne {line_number}: type de citation invalide "
                    f"({citation_type!r})."
                )
                continue
            if set(citation) != required_keys:
                issues.append(
                    f"ERREUR {label} ligne {line_number}: champs de citation "
                    f"{citation_type} invalides."
                )
            citation_key = _citation_key(citation)
            if citation_key in seen_citations:
                issues.append(
                    f"ERREUR {label} ligne {line_number}: citation dupliquée "
                    f"{citation_key}."
                )
            seen_citations.add(citation_key)
            if citation_type == "document":
                cited_documents += 1
                key = (citation.get("document_id"), citation.get("element_id"))
                stored_citation = citations.get(key)
                if stored_citation is None:
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: citation PDF introuvable "
                        f"{citation_key}."
                    )
                elif stored_citation != citation:
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: métadonnées de citation "
                        f"incohérentes pour {citation_key}."
                    )
                if not isinstance(citation.get("page"), int) or citation["page"] < 1:
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: numéro de page invalide."
                    )
            else:
                cited_mcp_records += 1
                table = citation.get("table")
                fields = citation.get("fields")
                if table not in mcp_schema:
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: table MCP inconnue {table!r}."
                    )
                elif not isinstance(fields, list) or not set(fields).issubset(
                    mcp_schema[table]
                ):
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: champs MCP invalides "
                        f"pour {table}."
                    )
                if not isinstance(citation.get("record_id"), str) or not _mcp_record_exists(
                    sql_path,
                    table,
                    citation["record_id"],
                ):
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: ligne MCP introuvable "
                        f"{citation_key}."
                    )

        if record.get("category") == "image":
            fixture = record.get("image_fixture")
            if (
                not isinstance(fixture, dict)
                or set(fixture) != {"indicator_ids"}
                or not isinstance(fixture.get("indicator_ids"), list)
                or not fixture["indicator_ids"]
            ):
                issues.append(
                    f"ERREUR {label} ligne {line_number}: image_fixture invalide "
                    "(métadonnées d'évaluation requises)."
                )
        elif "image_fixture" in record:
            issues.append(
                f"ERREUR {label} ligne {line_number}: image_fixture hors catégorie image."
            )
        if record.get("category") == "image":
            image = input_record.get("image")
            if not isinstance(image, dict) or set(image) != {"path", "mime_type"}:
                issues.append(
                    f"ERREUR {label} ligne {line_number}: objet image invalide."
                )
            else:
                image_path = image.get("path")
                if not isinstance(image_path, str) or not image_path.strip():
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: chemin image invalide."
                    )
                else:
                    normalized_path = image_path.replace("\\", "/")
                    image_paths.add(normalized_path)
                    candidate = (ROOT / Path(normalized_path)).resolve()
                    if image_root.resolve() not in candidate.parents or not candidate.is_file():
                        issues.append(
                            f"ERREUR {label} ligne {line_number}: image absente ou "
                            f"hors du dossier autorisé ({image_path})."
                        )
                if image.get("mime_type") != "image/png":
                    issues.append(
                        f"ERREUR {label} ligne {line_number}: mime_type image attendu image/png."
                    )
        exact_digest = hashlib.sha256(
            json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        exact_records[exact_digest].append(line_number)

    for scenario_id, lines in ids.items():
        if len(lines) > 1:
            issues.append(
                f"ERREUR {label}: scenario_id dupliqué {scenario_id} aux lignes {lines}."
            )
    for normalized_question, lines in questions.items():
        if normalized_question and len(lines) > 1:
            issues.append(
                f"ERREUR {label}: question dupliquée après normalisation aux lignes "
                f"{lines}."
            )
    for digest, lines in exact_records.items():
        if len(lines) > 1:
            issues.append(f"ERREUR {label}: enregistrement dupliqué SHA256 {digest[:12]} aux lignes {lines}.")

    if label == "eval_150":
        if len(records) != 150:
            issues.append(f"ERREUR {label}: 150 lignes attendues, {len(records)} trouvées.")
        if dict(category_counts) != EVAL_CATEGORIES:
            issues.append(
                f"ERREUR {label}: couverture de catégories inattendue; "
                f"attendu {EVAL_CATEGORIES}, obtenu {dict(category_counts)}."
            )
    else:
        expected_styles = RERANKER_STYLES
        found_styles = {record.get("query_style") for record in records}
        missing_styles = expected_styles - found_styles
        if missing_styles:
            issues.append(
                f"ERREUR {label}: styles de requête absents {sorted(missing_styles)}."
            )

    notes.append(
        f"{label}: {len(records)} ligne(s), couverture={dict(sorted(category_counts.items()))}, "
        f"citations PDF={cited_documents}, citations MCP={cited_mcp_records}, "
        f"images référencées={len(image_paths)}, "
        f"doublons ID/question/enregistrement="
        f"{sum(len(lines) > 1 for lines in ids.values())}/"
        f"{sum(len(lines) > 1 for lines in questions.values())}/"
        f"{sum(len(lines) > 1 for lines in exact_records.values())}."
    )
    if mcp_counts:
        notes.append(f"Seed MCP: comptages par table={mcp_counts}.")
    return {
        "records": records,
        "ids": ids,
        "questions": questions,
        "category_counts": category_counts,
        "exact_records": exact_records,
    }


def _passages(record: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        passage
        for key in ("positive", "hard_negative", "easy_negative")
        if isinstance((passage := record.get(key)), dict)
    ]


def _check_reranker_leakage(
    datasets: dict[str, dict[str, Any]],
    issues: list[str],
    notes: list[str],
) -> dict[str, Any]:
    document_splits: dict[str, set[str]] = defaultdict(set)
    question_splits: dict[str, set[str]] = defaultdict(set)
    passage_splits: dict[str, set[str]] = defaultdict(set)
    example_ids: dict[str, list[str]] = defaultdict(list)
    exact_examples: dict[str, list[str]] = defaultdict(list)
    questions_in_file: dict[tuple[str, str], list[str]] = defaultdict(list)
    split_counts: Counter[str] = Counter()
    family_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    style_counts: Counter[str] = Counter()
    easy_negative_count = 0
    total_records = 0
    expected_file_split = {"train": "train", "val": "val", "test": "test"}

    for label, dataset in datasets.items():
        for record in dataset["records"]:
            total_records += 1
            split = record.get("split")
            if split not in {"train", "val", "test"}:
                issues.append(f"ERREUR {label}: split invalide {split!r}.")
                continue
            expected_split = expected_file_split.get(label)
            if expected_split is not None and split != expected_split:
                issues.append(
                    f"ERREUR reranker_{label}: enregistrement déclaré {split}, "
                    f"mais trouvé dans le fichier {expected_split}."
                )
            split_counts[split] += 1
            family_by_split[split][str(record.get("family_id"))] += 1
            style = record.get("query_style")
            if isinstance(style, str):
                style_counts[style] += 1
            if record.get("easy_negative") is not None:
                easy_negative_count += 1
            example_id = record.get("example_id")
            if not isinstance(example_id, str) or not example_id:
                issues.append(f"ERREUR {label}: example_id absent ou invalide.")
            else:
                example_ids[example_id].append(label)
            question = record.get("question")
            if not isinstance(question, str) or not question.strip():
                issues.append(f"ERREUR {label}: question absente ou invalide.")
            else:
                normalized_question = _normalize(question)
                question_splits[normalized_question].add(split)
                questions_in_file[(label, normalized_question)].append(
                    str(example_id)
                )
            for passage in _passages(record):
                required = {"passage", "document_id", "version", "page", "element_id"}
                if set(passage) != required:
                    issues.append(
                        f"ERREUR {label}/{example_id}: schéma de passage invalide."
                    )
                    continue
                document_splits[passage["document_id"]].add(split)
                passage_splits[_normalize(passage["passage"])].add(split)
            digest = hashlib.sha256(
                json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()
            exact_examples[digest].append(f"{label}:{example_id}")

    document_leaks = 0
    for document_id, splits in sorted(document_splits.items()):
        if len(splits) > 1:
            document_leaks += 1
            issues.append(
                f"FUITE train/val/test: document {document_id} apparaît dans "
                f"les splits {sorted(splits)}."
            )
    question_leaks = 0
    for question, splits in question_splits.items():
        if len(splits) > 1:
            question_leaks += 1
            issues.append(
                f"FUITE train/val/test: question normalisée présente dans "
                f"{sorted(splits)} ({question[:80]})."
            )
    passage_leaks = 0
    for passage, splits in passage_splits.items():
        if passage and len(splits) > 1:
            passage_leaks += 1
            issues.append(
                f"FUITE train/val/test: passage normalisé partagé par les splits "
                f"{sorted(splits)} ({passage[:80]})."
            )
    for example_id, labels in example_ids.items():
        if len(labels) > 1:
            issues.append(
                f"ERREUR reranker: example_id dupliqué {example_id} dans {labels}."
            )
    for (label, question), ids in questions_in_file.items():
        if question and len(ids) > 1:
            issues.append(
                f"ERREUR {label}: question reranker dupliquée après normalisation "
                f"dans exemples {ids}."
            )
    for digest, labels in exact_examples.items():
        if len(labels) > 1:
            issues.append(
                f"ERREUR reranker: exemple dupliqué SHA256 {digest[:12]} dans {labels}."
            )

    notes.append(
        "Reranker: "
        f"{total_records} ligne(s) par split={dict(sorted(split_counts.items()))}; "
        f"familles={{{', '.join(f'{split}: {dict(sorted(counts.items()))}' for split, counts in sorted(family_by_split.items()))}}}; "
        f"styles={dict(sorted(style_counts.items()))}; "
        f"négatifs faciles={easy_negative_count}; "
        f"documents distincts={len(document_splits)}; "
        f"fuites document/question/passage={document_leaks}/"
        f"{question_leaks}/{passage_leaks}; "
        f"questions dupliquées par fichier="
        f"{sum(len(ids) > 1 for ids in questions_in_file.values())}."
    )
    return {"split_counts": split_counts, "style_counts": style_counts}


def validate_dataset(
    *,
    eval_path: Path = DEFAULT_EVAL,
    data_dir: Path = DEFAULT_DATA_DIR,
    universe_path: Path = DEFAULT_UNIVERSE,
    document_dir: Path | None = None,
    image_root: Path | None = None,
) -> dict[str, Any]:
    issues: list[str] = []
    warnings: list[str] = []
    notes: list[str] = []
    data_dir = data_dir.resolve()
    document_dir = document_dir or (data_dir / "generated")
    image_root = image_root or (data_dir / "eval_images")
    sql_path = data_dir / "mcp_seed.sql"

    universe = load_universe(universe_path)
    try:
        citations = build_citation_index(universe, document_dir)
        notes.append(f"Corpus: {len(citations)} couples document/élément citables indexés.")
    except (OSError, ValueError) as error:
        issues.append(f"ERREUR corpus: index des citations PDF impossible ({error}).")
        citations = {}

    eval_records = _read_jsonl(eval_path, "eval_150", issues)
    _check_eval_records(
        eval_records,
        "eval_150",
        citations,
        sql_path,
        image_root,
        issues,
        notes,
    )

    reranker_paths = {
        split: data_dir / f"reranker_{split}.jsonl"
        for split in ("train", "val", "test")
    }
    reranker_datasets: dict[str, dict[str, Any]] = {}
    existing_full_splits = {
        split: path for split, path in reranker_paths.items() if path.is_file()
    }
    if len(existing_full_splits) == 3:
        selected_paths = existing_full_splits
        reranker_source = "splits complets"
    else:
        preview_path = data_dir / "reranker_preview.jsonl"
        if preview_path.is_file():
            selected_paths = {"aperçu": preview_path}
            reranker_source = "aperçu uniquement"
            missing = sorted(set(reranker_paths) - set(existing_full_splits))
            warnings.append(
                "Jeu reranker complet non disponible; vérification limitée à "
                f"reranker_preview.jsonl. Splits complets manquants: {', '.join(missing)}."
            )
        elif existing_full_splits:
            selected_paths = existing_full_splits
            reranker_source = "splits partiels"
            missing = sorted(set(reranker_paths) - set(existing_full_splits))
            warnings.append(
                "Jeu reranker incomplet; aucune conclusion de fuite ne peut couvrir "
                f"les splits absents: {', '.join(missing)}."
            )
        else:
            selected_paths = {}
            reranker_source = "absent"
            warnings.append(
                "Aucun jeu reranker (complet ou aperçu) trouvé; "
                "la vérification des fuites train/test est impossible."
            )

    for split, path in selected_paths.items():
        records = _read_jsonl(path, f"reranker_{split}", issues)
        for line_number, record in enumerate(records, start=1):
            missing_keys = RERANKER_KEYS - set(record)
            extra_keys = set(record) - RERANKER_KEYS
            if missing_keys:
                issues.append(
                    f"ERREUR reranker_{split} ligne {line_number}: champs absents "
                    f"{sorted(missing_keys)}."
                )
            if extra_keys:
                issues.append(
                    f"ERREUR reranker_{split} ligne {line_number}: champs inattendus "
                    f"{sorted(extra_keys)}."
                )
            if not isinstance(record.get("question"), str) or not record["question"].strip():
                issues.append(
                    f"ERREUR reranker_{split} ligne {line_number}: question invalide."
                )
            if record.get("split") not in {"train", "val", "test"}:
                issues.append(
                    f"ERREUR reranker_{split} ligne {line_number}: split invalide."
                )
            if record.get("query_style") not in RERANKER_STYLES:
                issues.append(
                    f"ERREUR reranker_{split} ligne {line_number}: query_style inconnu."
                )
            if not isinstance(record.get("family_id"), str):
                issues.append(
                    f"ERREUR reranker_{split} ligne {line_number}: family_id invalide."
                )
            for passage_name in ("positive", "hard_negative"):
                passage = record.get(passage_name)
                if not isinstance(passage, dict) or set(passage) != {
                    "passage",
                    "document_id",
                    "version",
                    "page",
                    "element_id",
                }:
                    issues.append(
                        f"ERREUR reranker_{split} ligne {line_number}: "
                        f"{passage_name} invalide."
                    )
                elif not isinstance(passage["page"], int) or passage["page"] < 1:
                    issues.append(
                        f"ERREUR reranker_{split} ligne {line_number}: "
                        f"page {passage_name} invalide."
                    )
            easy = record.get("easy_negative")
            if easy is not None and (
                not isinstance(easy, dict)
                or set(easy)
                != {"passage", "document_id", "version", "page", "element_id"}
            ):
                issues.append(
                    f"ERREUR reranker_{split} ligne {line_number}: easy_negative invalide."
                )
            for passage in _passages(record):
                key = (passage["document_id"], passage["element_id"])
                expected_citation = citations.get(key)
                if expected_citation is None:
                    issues.append(
                        f"ERREUR reranker_{split} ligne {line_number}: source absente "
                        f"{passage['document_id']}/{passage['element_id']}."
                    )
                elif any(
                    expected_citation[field] != passage[field]
                    for field in ("version", "page")
                ):
                    issues.append(
                        f"ERREUR reranker_{split} ligne {line_number}: "
                        f"citation incohérente pour {passage['document_id']}."
                    )
        reranker_datasets[split] = {"records": records}

    if reranker_datasets:
        _check_reranker_leakage(reranker_datasets, issues, notes)
        notes.append(f"Source reranker contrôlée: {reranker_source}.")

    return {
        "ok": not issues,
        "errors": issues,
        "warnings": warnings,
        "notes": notes,
        "eval_count": len(eval_records),
        "eval_categories": dict(
            sorted(Counter(record.get("category", "<missing>") for record in eval_records).items())
        ),
        "reranker_source": reranker_source,
    }


def render_report(report: dict[str, Any]) -> str:
    lines = [
        "RAPPORT DE VALIDATION DU DATASET",
        "=" * 34,
        f"Résultat global : {'PASS' if report['ok'] else 'FAIL'}",
        f"Scénarios d'évaluation lus : {report['eval_count']}",
        "Couverture des catégories d'évaluation :",
    ]
    if report["eval_categories"]:
        lines.extend(
            f"  - {category}: {count}"
            for category, count in report["eval_categories"].items()
        )
    else:
        lines.append("  - aucune catégorie lue")
    lines.extend(["", "Contrôles détaillés :"])
    lines.extend(f"  - {note}" for note in report["notes"])
    lines.extend(["", "Avertissements :"])
    lines.extend(
        f"  - {warning}" for warning in report["warnings"]
    ) if report["warnings"] else lines.append("  - aucun")
    lines.extend(["", "Erreurs :"])
    lines.extend(f"  - {error}" for error in report["errors"]) if report["errors"] else lines.append("  - aucune")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval", type=Path, default=DEFAULT_EVAL)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--universe", type=Path, default=DEFAULT_UNIVERSE)
    parser.add_argument("--documents", type=Path, default=None)
    parser.add_argument("--images", type=Path, default=None)
    parser.add_argument("--json", action="store_true", help="Afficher le rapport en JSON.")
    arguments = parser.parse_args()
    report = validate_dataset(
        eval_path=arguments.eval,
        data_dir=arguments.data_dir,
        universe_path=arguments.universe,
        document_dir=arguments.documents,
        image_root=arguments.images,
    )
    print(
        json.dumps(report, ensure_ascii=False, indent=2)
        if arguments.json
        else render_report(report)
    )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
