from __future__ import annotations

import argparse
import os
from pathlib import Path

from src.maintidoc_l2.embeddings import BgeM3Encoder, MultilingualClipEncoder
from src.maintidoc_l2.ingestion import extract_elements, index_elements
from src.maintidoc_l2.ocr import RapidOCREngine
from src.maintidoc_l2.storage import MetadataStore, ObjectStore, upload_originals


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest the MaintiDoc source corpus.")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument("--collection", default=os.getenv("QDRANT_COLLECTION", "maintidoc_elements"))
    parser.add_argument(
        "--exclude-photos-file",
        type=Path,
        help="UTF-8 newline-delimited photo names to hold out during evaluation.",
    )
    args = parser.parse_args()
    corpus = args.corpus.resolve()
    if not corpus.is_dir():
        raise FileNotFoundError(f"Corpus directory does not exist: {corpus}")

    excluded_photos = (
        {
            line.strip()
            for line in args.exclude_photos_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        if args.exclude_photos_file
        else set()
    )
    ocr = RapidOCREngine()
    elements = extract_elements(corpus, ocr, excluded_photos=excluded_photos)
    text_encoder = BgeM3Encoder()
    image_encoder = MultilingualClipEncoder()
    object_store = ObjectStore()
    object_count = upload_originals(
        corpus,
        object_store,
        excluded_photos=excluded_photos,
    )
    from qdrant_client import QdrantClient

    client = QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"))
    count = index_elements(
        elements,
        text_encoder=text_encoder,
        image_encoder=image_encoder,
        qdrant_client=client,
        metadata_store=MetadataStore(),
        object_store=object_store,
        collection_name=args.collection,
    )
    print(f"Ingestion terminée : {count} éléments, {object_count} originaux chargés dans MinIO.")


if __name__ == "__main__":
    main()
