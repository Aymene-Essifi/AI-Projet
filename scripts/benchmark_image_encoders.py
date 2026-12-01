from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path
from typing import Any

import numpy as np

from src.maintidoc_l2.embeddings import MultilingualClipEncoder, Siglip2Encoder


ROOT = Path(__file__).resolve().parents[1]


def _reference_key(reference: dict[str, Any]) -> tuple[str, int]:
    return reference["document_id"], int(reference["page"])


def _image_candidates(
    corpus: Path,
    excluded_photos: set[str],
) -> tuple[list[bytes], list[tuple[str, int]]]:
    import csv as csv_module

    with (corpus / "inventaire.csv").open(
        encoding="utf-8-sig",
        newline="",
    ) as stream:
        inventory = {
            row["document_id"]: row
            for row in csv_module.DictReader(stream)
        }
    images: list[bytes] = []
    labels: list[tuple[str, int]] = []

    with (corpus / "photos" / "photos_manifest.csv").open(
        encoding="utf-8-sig",
        newline="",
    ) as stream:
        for photo in csv_module.DictReader(stream):
            name = photo["file"]
            if (
                name in excluded_photos
                or not photo["equipment_key"]
                or photo["expected"] == "unidentifiable"
            ):
                continue
            document_id = f"manuel_{photo['equipment_key']}"
            page = (
                6
                if photo["scenario"].startswith("plaque")
                else 10
                if photo["scenario"] == "nominal"
                else 12
            )
            images.append((corpus / "photos" / name).read_bytes())
            labels.append((document_id, page))

    seen_figures: set[tuple[str, int, str]] = set()
    for line in (corpus / "manifest" / "elements.jsonl").read_text(
        encoding="utf-8-sig"
    ).splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        image_name = record.get("image")
        if not image_name:
            continue
        key = (record["document_id"], int(record["page"]), image_name)
        if key in seen_figures:
            continue
        seen_figures.add(key)
        image_path = corpus / "figures" / image_name
        images.append(image_path.read_bytes())
        labels.append((record["document_id"], int(record["page"])))

    return images, labels


def _score_encoder(
    model_name: str,
    encoder: Any,
    candidate_images: list[bytes],
    labels: list[tuple[str, int]],
    cases: list[dict[str, Any]],
    corpus: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    candidate_vectors = np.asarray(encoder.encode_images(candidate_images), dtype=np.float32)
    rows: list[dict[str, Any]] = []
    recalls = []
    reciprocal_ranks = []
    for case in cases:
        query_image = (corpus / case["image"]).read_bytes()
        query_vector = np.asarray(
            encoder.encode_images([query_image])[0],
            dtype=np.float32,
        )
        scores = candidate_vectors @ query_vector
        ranking = np.argsort(-scores)[:10]
        expected = {_reference_key(reference) for reference in case["expected_references"]}
        ranked_labels = [labels[index] for index in ranking]
        recall = len(expected.intersection(ranked_labels[:5])) / len(expected)
        first_relevant = next(
            (
                rank
                for rank, label in enumerate(ranked_labels, start=1)
                if label in expected
            ),
            None,
        )
        reciprocal_rank = 1 / first_relevant if first_relevant else 0.0
        recalls.append(recall)
        reciprocal_ranks.append(reciprocal_rank)
        rows.append(
            {
                "model": model_name,
                "evaluation_id": case["evaluation_id"],
                "scenario_id": case["scenario_id"],
                "expected": json.dumps(sorted(expected), ensure_ascii=False),
                "top_10": json.dumps(
                    [
                        {
                            "document_id": labels[index][0],
                            "page": labels[index][1],
                            "cosine_similarity": round(float(scores[index]), 6),
                        }
                        for index in ranking
                    ],
                    ensure_ascii=False,
                ),
                "recall_at_5": recall,
                "mrr_at_10": reciprocal_rank,
            }
        )
    return rows, {
        "queries": len(cases),
        "candidate_images": len(candidate_images),
        "recall_at_5": round(statistics.fmean(recalls), 6),
        "mrr_at_10": round(statistics.fmean(reciprocal_ranks), 6),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare two multilingual image-text encoders.")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "l2")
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
    image_cases = [
        case
        for case in cases
        if case.get("image") and case["expected_references"]
    ]
    excluded_photos = {
        line.strip()
        for line in (corpus / "evaluation" / "photo_holdout.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    }
    candidate_images, labels = _image_candidates(corpus, excluded_photos)
    all_results = []
    summary = {}
    for model_name, model_type in (
        ("CLIP multilingue ViT-B/32", MultilingualClipEncoder),
        ("SigLIP2 base patch16-224", Siglip2Encoder),
    ):
        results, metrics = _score_encoder(
            model_name,
            model_type(),
            candidate_images,
            labels,
            image_cases,
            corpus,
        )
        all_results.extend(results)
        summary[model_name] = metrics

    with (output_dir / "benchmark_encodeurs_image.csv").open(
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(all_results[0]))
        writer.writeheader()
        writer.writerows(all_results)
    (output_dir / "benchmark_encodeurs_image.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
