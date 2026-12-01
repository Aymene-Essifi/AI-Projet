from __future__ import annotations

import argparse
import csv
import json
import statistics
import time
import unicodedata
from pathlib import Path
from typing import Callable

import pymupdf

from src.maintidoc_l2.ocr import EasyOCREngine, RapidOCREngine


ROOT = Path(__file__).resolve().parents[1]


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(character for character in decomposed if character.isalnum())


def _character_error_rate(reference: str, hypothesis: str) -> float:
    expected = _normalize(reference)
    actual = _normalize(hypothesis)
    if not expected:
        raise ValueError("OCR reference text must not be empty.")
    previous = list(range(len(actual) + 1))
    for row_index, expected_character in enumerate(expected, start=1):
        current = [row_index]
        for column_index, actual_character in enumerate(actual, start=1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[column_index] + 1,
                    previous[column_index - 1]
                    + (expected_character != actual_character),
                )
            )
        previous = current
    return previous[-1] / len(expected)


def _scan_references(corpus: Path) -> list[tuple[str, Path, str]]:
    inventory_path = corpus / "inventaire.csv"
    with inventory_path.open(encoding="utf-8-sig", newline="") as stream:
        inventory = {
            row["document_id"]: row
            for row in csv.DictReader(stream)
        }
    manifest_path = corpus / "manifest" / "elements.jsonl"
    records = [
        json.loads(line)
        for line in manifest_path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]
    references = []
    for record in records:
        document_id = record["document_id"]
        row = inventory.get(document_id)
        if not row or row["type_document"] != "scan":
            continue
        text = record.get("text", "").strip()
        if text:
            references.append(
                (document_id, corpus / row["fichier"], text)
            )
    if not references:
        raise ValueError("No scanned-page ground truth was found in the manifest.")
    return references


def _measure(
    engine_name: str,
    engine: Callable[[bytes], str],
    references: list[tuple[str, Path, str]],
) -> list[dict[str, object]]:
    rows = []
    for document_id, pdf_path, reference in references:
        with pymupdf.open(pdf_path) as document:
            page = document[0]
            image = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False).tobytes("png")
        started = time.perf_counter()
        hypothesis = engine(image)
        elapsed = time.perf_counter() - started
        rows.append(
            {
                "engine": engine_name,
                "document_id": document_id,
                "seconds": round(elapsed, 4),
                "cer": round(_character_error_rate(reference, hypothesis), 6),
                "reference_chars": len(_normalize(reference)),
                "recognized_chars": len(_normalize(hypothesis)),
                "recognized_text": hypothesis,
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark RapidOCR and EasyOCR on all supplied scans.")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "l2")
    args = parser.parse_args()
    corpus = args.corpus.resolve()
    output_dir = args.output.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    references = _scan_references(corpus)

    results = []
    for engine_name, engine_type in (
        ("RapidOCR", RapidOCREngine),
        ("EasyOCR", EasyOCREngine),
    ):
        results.extend(_measure(engine_name, engine_type(), references))

    csv_path = output_dir / "benchmark_ocr.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)

    summary = {}
    for engine_name in ("RapidOCR", "EasyOCR"):
        subset = [row for row in results if row["engine"] == engine_name]
        summary[engine_name] = {
            "pages": len(subset),
            "mean_cer": round(statistics.fmean(float(row["cer"]) for row in subset), 6),
            "mean_seconds_per_page": round(
                statistics.fmean(float(row["seconds"]) for row in subset),
                4,
            ),
        }
    (output_dir / "benchmark_ocr.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
