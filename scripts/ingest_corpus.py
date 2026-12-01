from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.retrieval import RetrievalIndex
from app.settings import settings
from ingestion.ocr import TesseractOCR
from ingestion.pdf_ingestion import DocumentBlock, split_pdf_into_blocks
from scripts.generate_documents import DEFAULT_UNIVERSE, load_universe


def _access_groups(
    document_id: str,
    blocks: list[DocumentBlock],
    family_ids: set[str],
) -> list[str]:
    source_text = " ".join(
        [document_id, *(block.text for block in blocks)]
    ).upper()
    matched = sorted(
        family_id
        for family_id in family_ids
        if re.search(rf"(?<![A-Z0-9]){re.escape(family_id)}(?![A-Z0-9])", source_text)
    )
    if not matched:
        raise ValueError(
            f"No equipment family could be established for {document_id}; "
            "refusing to assign a default access group."
        )
    return [f"GRP-{family_id}" for family_id in matched]


def ingest_directory(
    source_directory: Path,
    database_path: Path,
    *,
    universe_path: Path = DEFAULT_UNIVERSE,
    use_ocr: bool = False,
) -> tuple[int, int, int]:
    pdf_paths = sorted(source_directory.glob("*.pdf"))
    if not pdf_paths:
        raise FileNotFoundError(f"No PDF documents found in {source_directory}.")

    universe = load_universe(universe_path)
    family_ids = {family["id"] for family in universe["families"]}
    ocr = TesseractOCR() if use_ocr else None
    index = RetrievalIndex(
        database_path,
        visual_min_similarity=settings.search_visual_min_similarity,
    )
    document_count = 0
    block_count = 0
    image_count = 0

    for pdf_path in pdf_paths:
        blocks = split_pdf_into_blocks(
            pdf_path,
            ocr_page=ocr,
        )
        document_id = blocks[0].document_id
        groups = _access_groups(document_id, blocks, family_ids)
        for block in blocks:
            block.access_groups = groups
            block.equipment_type = ",".join(
                group.removeprefix("GRP-") for group in groups
            )
        block_count += index.index_document(blocks)
        image_count += len({block.page for block in blocks if block.page_image is not None})
        document_count += 1

    return document_count, block_count, image_count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract and index the MaintiDoc PDF corpus locally."
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=ROOT / "data" / "generated",
        help="Directory containing the PDFs to ingest.",
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=Path(settings.retrieval_index_path),
        help="SQLite index path (default: RETRIEVAL_INDEX_PATH).",
    )
    parser.add_argument(
        "--universe",
        type=Path,
        default=DEFAULT_UNIVERSE,
        help="Universe file used to determine the known equipment families.",
    )
    parser.add_argument(
        "--ocr",
        action="store_true",
        help="Use local Tesseract for pages without selectable text.",
    )
    arguments = parser.parse_args()

    documents, blocks, images = ingest_directory(
        arguments.source_dir,
        arguments.database,
        universe_path=arguments.universe,
        use_ocr=arguments.ocr,
    )
    print(
        f"Index built: {documents} documents, {blocks} text blocks, "
        f"{images} page images in {arguments.database}."
    )


if __name__ == "__main__":
    main()
