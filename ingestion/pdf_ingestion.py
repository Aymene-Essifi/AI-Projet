from __future__ import annotations

import io
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium


_PAGE_METADATA = re.compile(
    r"document_id\s*=\s*(?P<document_id>[^|\r\n]+)\s*\|\s*"
    r"version\s*=\s*(?P<version>[^|\r\n]+)\s*\|\s*"
    r"page\s*=\s*(?P<page>\d+)"
)
_ELEMENT_METADATA = re.compile(
    _PAGE_METADATA.pattern
    + r"\s*\|\s*element_id\s*=\s*(?P<element_id>[^\r\n|]+)"
)


@dataclass
class DocumentBlock:
    document_id: str
    version: str
    page: int
    element_id: str
    block_type: str
    text: str = ""
    access_groups: list[str] = field(default_factory=list)
    equipment_type: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    page_image: bytes | None = None


def _render_page(page: Any) -> bytes:
    image = page.render(scale=1.0).to_pil()
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _clean_segment(text: str) -> str:
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or _PAGE_METADATA.fullmatch(stripped):
            continue
        if stripped.startswith("MAINTiDOC | "):
            continue
        lines.append(stripped)
    return "\n".join(lines).strip()


def _page_blocks(
    page_text: str,
    *,
    document_id: str,
    version: str,
    page_number: int,
    access_groups: list[str],
    equipment_type: str | None,
    page_image: bytes | None,
    extraction: str,
    source_name: str,
) -> list[DocumentBlock]:
    markers = list(_ELEMENT_METADATA.finditer(page_text))
    blocks: list[DocumentBlock] = []
    cursor = 0

    for marker in markers:
        marker_document_id = marker.group("document_id").strip()
        marker_version = marker.group("version").strip()
        marker_page = int(marker.group("page"))
        if marker_document_id != document_id or marker_version != version:
            raise ValueError(
                f"Conflicting PDF metadata on page {page_number} in {source_name}."
            )
        if marker_page != page_number:
            raise ValueError(
                f"PDF page metadata disagrees with page {page_number} in {source_name}."
            )
        element_id = marker.group("element_id").strip()
        if not element_id:
            raise ValueError(
                f"An empty element_id was found on page {page_number} in {source_name}."
            )
        content = _clean_segment(page_text[cursor : marker.start()])
        blocks.append(
            DocumentBlock(
                document_id=document_id,
                version=version,
                page=page_number,
                element_id=element_id,
                block_type="ocr" if extraction == "ocr" else "text",
                text=content,
                access_groups=list(access_groups),
                equipment_type=equipment_type,
                metadata={"source_name": source_name, "extraction": extraction},
                page_image=page_image,
            )
        )
        cursor = marker.end()

    tail = _clean_segment(page_text[cursor:])
    if tail:
        blocks.append(
            DocumentBlock(
                document_id=document_id,
                version=version,
                page=page_number,
                element_id=f"page:{page_number}:text",
                block_type="ocr" if extraction == "ocr" else "text",
                text=tail,
                access_groups=list(access_groups),
                equipment_type=equipment_type,
                metadata={"source_name": source_name, "extraction": extraction},
                page_image=page_image,
            )
        )

    if not markers and not blocks:
        content = _clean_segment(page_text)
        if content:
            blocks.append(
                DocumentBlock(
                    document_id=document_id,
                    version=version,
                    page=page_number,
                    element_id=f"page:{page_number}:text",
                    block_type="ocr" if extraction == "ocr" else "text",
                    text=content,
                    access_groups=list(access_groups),
                    equipment_type=equipment_type,
                    metadata={"source_name": source_name, "extraction": extraction},
                    page_image=page_image,
                )
            )
    return blocks


def split_pdf_into_blocks(
    path: str | Path,
    *,
    document_id: str | None = None,
    version: str | None = None,
    access_groups: Sequence[str] = (),
    equipment_type: str | None = None,
    include_page_images: bool = True,
    ocr_page: Callable[[bytes], str] | None = None,
) -> list[DocumentBlock]:
    """Extract citeable text blocks and optional page images from a PDF.

    Scanned pages require an explicit OCR callback. Document identity and version
    are read from page metadata unless the caller supplies them for a scan.
    """
    pdf_path = Path(path)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"Unknown PDF source: {pdf_path}")

    groups = list(dict.fromkeys(access_groups))
    if any(not group.strip() for group in groups):
        raise ValueError("Access group identifiers must not be empty.")

    pdf = pdfium.PdfDocument(str(pdf_path))
    blocks: list[DocumentBlock] = []
    resolved_document_id = document_id
    resolved_version = version
    try:
        for page_index in range(len(pdf)):
            page_number = page_index + 1
            page = pdf[page_index]
            page_text = page.get_textpage().get_text_range()
            extraction = "text"
            page_image: bytes | None = None

            if not page_text.strip():
                if ocr_page is None:
                    raise ValueError(
                        f"No selectable text on page {page_number} of {pdf_path.name}; "
                        "provide an OCR callback for scanned PDFs."
                    )
                page_image = _render_page(page)
                page_text = ocr_page(page_image)
                extraction = "ocr"
                if not page_text.strip():
                    raise ValueError(
                        f"OCR returned no text for page {page_number} of {pdf_path.name}."
                    )
            elif include_page_images:
                page_image = _render_page(page)

            page_metadata = _PAGE_METADATA.search(page_text)
            page_document_id = (
                page_metadata.group("document_id").strip()
                if page_metadata
                else resolved_document_id
            )
            page_version = (
                page_metadata.group("version").strip()
                if page_metadata
                else resolved_version
            )
            if not page_document_id or not page_version:
                raise ValueError(
                    f"Missing document_id or version on page {page_number} of "
                    f"{pdf_path.name}; supply explicit metadata for this PDF."
                )
            if resolved_document_id and page_document_id != resolved_document_id:
                raise ValueError(f"Document ID changed within {pdf_path.name}.")
            if resolved_version and page_version != resolved_version:
                raise ValueError(f"Document version changed within {pdf_path.name}.")
            resolved_document_id = page_document_id
            resolved_version = page_version

            metadata = _PAGE_METADATA.search(page_text)
            actual_page_number = (
                int(metadata.group("page")) if metadata else page_number
            )
            if actual_page_number != page_number:
                raise ValueError(
                    f"PDF page metadata disagrees with page {page_number} in "
                    f"{pdf_path.name}."
                )
            page_blocks = _page_blocks(
                page_text,
                document_id=page_document_id,
                version=page_version,
                page_number=actual_page_number,
                access_groups=groups,
                equipment_type=equipment_type,
                page_image=page_image,
                extraction=extraction,
                source_name=pdf_path.name,
            )
            blocks.extend(page_blocks)
    finally:
        pdf.close()

    if not blocks:
        raise ValueError(f"No indexable text was found in {pdf_path.name}.")
    return blocks


def collect_document_blocks(
    path: str | Path,
    **options: Any,
) -> list[DocumentBlock]:
    return split_pdf_into_blocks(path, **options)
