#!/usr/bin/env python3
"""Load a locally exported MaintiDoc reranker and score one pair."""

from __future__ import annotations

import argparse
from pathlib import Path

from sentence_transformers import CrossEncoder


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--question", required=True)
    parser.add_argument("--passage", required=True)
    args = parser.parse_args()

    if not args.model_dir.is_dir():
        parser.error(f"Model directory not found: {args.model_dir}")

    model = CrossEncoder(
        str(args.model_dir),
        local_files_only=True,
    )
    score = float(model.predict([(args.question, args.passage)])[0])
    print(f"{score:.6f}")


if __name__ == "__main__":
    main()
