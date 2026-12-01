from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SELECTED_IDS = (
    "ev_001",
    "ev_003",
    "ev_007",
    "ev_009",
    "ev_013",
    "ev_015",
    "ev_019",
    "ev_021",
    "ev_025",
    "ev_028",
    "ev_030",
    "ev_032",
    "ev_036",
    "ev_037",
    "ev_039",
    "ev_083",
    "ev_086",
    "ev_089",
    "ev_094",
    "ev_105",
)
CONTRADICTION_REFERENCES: dict[str, list[dict[str, Any]]] = {
    "ev_083": [
        {"document_id": "manuel_pompe_a", "page": 12},
        {"document_id": "guide_alarmes_pompe_a", "page": 2},
    ],
    "ev_086": [
        {"document_id": "manuel_compresseur_c", "page": 13},
        {"document_id": "procedure_vidange_compresseurs", "page": 1},
    ],
    "ev_089": [
        {"document_id": "manuel_pompe_b", "page": 12},
        {"document_id": "fiche_tech_pompe_b", "page": 1},
    ],
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare the fixed 20-question L2 test set.")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    args = parser.parse_args()
    corpus = args.corpus.resolve()
    scenarios_path = corpus / "evaluation" / "scenarios.jsonl"
    scenarios = {
        row["id"]: row
        for line in scenarios_path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
        for row in [json.loads(line)]
    }
    missing = set(SELECTED_IDS) - scenarios.keys()
    if missing:
        raise ValueError(f"Selected scenarios are missing: {sorted(missing)}")

    output = corpus / "evaluation" / "evaluation_20.jsonl"
    holdout_photos: set[str] = set()
    with output.open("w", encoding="utf-8", newline="\n") as stream:
        for index, scenario_id in enumerate(SELECTED_IDS, start=1):
            source = scenarios[scenario_id]
            row = {
                "evaluation_id": f"L2-{index:02d}",
                "scenario_id": scenario_id,
                "category": source["category"],
                "user_id": source["user_id"],
                "question": source["question"],
                "image": source.get("image"),
                "expected_references": CONTRADICTION_REFERENCES.get(
                    scenario_id,
                    source.get("expected_references", []),
                ),
                "expected_status": source.get("expected_status"),
                "notes": source.get("notes", ""),
            }
            if row["image"]:
                holdout_photos.add(Path(row["image"]).name)
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    holdout_path = corpus / "evaluation" / "photo_holdout.txt"
    holdout_path.write_text(
        "".join(f"{name}\n" for name in sorted(holdout_photos)),
        encoding="utf-8",
        newline="\n",
    )
    print(
        f"Prepared {len(SELECTED_IDS)} cases; "
        f"{len(holdout_photos)} query photos excluded from the index."
    )


if __name__ == "__main__":
    main()
