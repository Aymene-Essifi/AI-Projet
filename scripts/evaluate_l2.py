from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path
from typing import Any

from src.maintidoc_l2.acl import Principal, UserDirectory
from src.maintidoc_l2.embeddings import BgeM3Encoder, Siglip2Encoder
from src.maintidoc_l2.indexing import create_qdrant_client
from src.maintidoc_l2.ingestion import extract_elements, index_elements
from src.maintidoc_l2.ocr import RapidOCREngine
from src.maintidoc_l2.retrieval import MultimodalSearch


ROOT = Path(__file__).resolve().parents[1]
USER_MAP = {
    "u_tech_p1": "tech_pompes",
    "u_tech_p2": "tech_pompes",
    "u_tech_c1": "tech_compresseurs",
    "u_tech_c2": "tech_compresseurs",
    "u_ss_1": "sous_traitant",
    "u_resp_1": "responsable",
    "u_resp_2": "responsable",
}


def _reference_key(reference: dict[str, Any]) -> tuple[str, int]:
    return reference["document_id"], int(reference["page"])


def _metrics(expected: set[tuple[str, int]], results: list[dict[str, Any]]) -> tuple[float | None, float | None]:
    if not expected:
        return None, None
    ranked: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    for item in results:
        key = item["document_id"], int(item["page"])
        if key not in seen:
            seen.add(key)
            ranked.append(key)
    recall = len(expected.intersection(ranked[:5])) / len(expected)
    first_relevant = next(
        (rank for rank, item in enumerate(ranked[:10], start=1) if item in expected),
        None,
    )
    reciprocal_rank = 1 / first_relevant if first_relevant else 0.0
    return recall, reciprocal_rank


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate text-only and multimodal MaintiDoc retrieval.")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "l2")
    parser.add_argument("--url", default="http://localhost:6333")
    parser.add_argument("--collection", default="maintidoc_elements")
    parser.add_argument(
        "--local",
        action="store_true",
        help="Build and evaluate with embedded Qdrant and in-memory adapter stubs.",
    )
    args = parser.parse_args()
    corpus = args.corpus.resolve()
    output_dir = args.output.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    cases = [
        json.loads(line)
        for line in (corpus / "evaluation" / "evaluation_20.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    directory = UserDirectory(ROOT / "config" / "utilisateurs.yaml")
    text_encoder = BgeM3Encoder()
    image_encoder = Siglip2Encoder()
    if args.local:
        class MetadataStub:
            def initialize(self) -> None:
                pass

            def upsert(self, _payloads: list[dict[str, Any]]) -> None:
                pass

        class ObjectStub:
            def put(self, _key: str, _data: bytes, _content_type: str) -> None:
                pass

        client = create_qdrant_client(path=":memory:")
        excluded_photos = {
            line.strip()
            for line in (corpus / "evaluation" / "photo_holdout.txt")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        }
        elements = extract_elements(
            corpus,
            RapidOCREngine(),
            excluded_photos=excluded_photos,
        )
        index_elements(
            elements,
            text_encoder=text_encoder,
            image_encoder=image_encoder,
            qdrant_client=client,
            metadata_store=MetadataStub(),
            object_store=ObjectStub(),
            collection_name=args.collection,
        )
    else:
        client = create_qdrant_client(url=args.url)
    engine = MultimodalSearch(
        client,
        text_encoder,
        image_encoder,
        collection_name=args.collection,
    )

    metric_values: dict[str, dict[str, list[float]]] = {
        mode: {"recall_at_5": [], "mrr_at_10": []}
        for mode in ("text_only", "multimodal")
    }
    result_rows: list[dict[str, Any]] = []
    for case in cases:
        user_id = USER_MAP.get(case["user_id"])
        if user_id is None:
            raise ValueError(f"No evaluation user mapping for {case['user_id']}.")
        groups = directory.groups_for(user_id)
        if groups is None:
            raise ValueError(f"Evaluation user is not configured: {user_id}.")
        principal = Principal(user_id, groups)
        photo = (
            (corpus / case["image"]).read_bytes()
            if case.get("image")
            else None
        )
        expected = {_reference_key(reference) for reference in case["expected_references"]}
        for mode in ("text_only", "multimodal"):
            results = engine.search(
                case["question"],
                principal,
                photo=photo,
                limit=10,
                mode=mode,
            )
            recall, reciprocal_rank = _metrics(expected, results)
            if recall is not None and reciprocal_rank is not None:
                metric_values[mode]["recall_at_5"].append(recall)
                metric_values[mode]["mrr_at_10"].append(reciprocal_rank)
            result_rows.append(
                {
                    "evaluation_id": case["evaluation_id"],
                    "scenario_id": case["scenario_id"],
                    "category": case["category"],
                    "mode": mode,
                    "expected_status": case["expected_status"],
                    "expected_references": json.dumps(
                        case["expected_references"],
                        ensure_ascii=False,
                    ),
                    "retrieved": json.dumps(
                        [
                            {
                                "document_id": item["document_id"],
                                "page": item["page"],
                                "element_id": item["element_id"],
                                "score": item["score"],
                                "modalities": item["modalities"],
                            }
                            for item in results
                        ],
                        ensure_ascii=False,
                    ),
                    "recall_at_5": recall,
                    "mrr_at_10": reciprocal_rank,
                }
            )

    with (output_dir / "evaluation_l2.csv").open(
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(result_rows[0]))
        writer.writeheader()
        writer.writerows(result_rows)

    summary = {
        "questions_total": len(cases),
        "questions_scored": sum(
            bool(case["expected_references"])
            for case in cases
        ),
        "questions_unscored": sum(
            not case["expected_references"]
            for case in cases
        ),
        "metrics": {
            mode: {
                name: statistics.fmean(values) if values else None
                for name, values in measures.items()
            }
            for mode, measures in metric_values.items()
        },
        "note": (
            "Recall@5 and MRR@10 are macro-averaged over cases with judged "
            "document/page references. Cases without authorized or unambiguous "
            "evidence are reported but not included in these metrics."
        ),
    }
    (output_dir / "metriques_l2.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
