from __future__ import annotations

import csv
import hashlib
import io
import json
import mimetypes
import re
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import pymupdf
from PIL import Image

from src.indexation.storage import MetadataStore, ObjectStore

if TYPE_CHECKING:  # évite de charger PyTorch pour de simples annotations
    from src.indexation.embeddings import ImageTextEncoder, TextEncoder


POINT_NAMESPACE = uuid.UUID("f316a0bf-68e9-4c0a-a3a6-42c6f631d8b8")
MAX_CHARS = 1000
CHUNK_OVERLAP = 120


class OCR(Protocol):
    def __call__(self, image: bytes) -> str: ...


@dataclass(frozen=True)
class Element:
    document_id: str
    version: str
    page: int
    element_id: str
    element_type: str
    family: str
    equipment_id: str | None
    access_groups: list[str]
    text: str
    source_file: str
    object_key: str | None = None
    image: bytes | None = None

    @property
    def point_id(self) -> str:
        return str(
            uuid.uuid5(
                POINT_NAMESPACE,
                f"{self.document_id}|{self.version}|{self.page}|{self.element_id}",
            )
        )


def load_inventory(corpus: Path) -> dict[str, dict[str, str]]:
    path = corpus / "inventaire.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    required = {
        "document_id",
        "fichier",
        "version",
        "famille_equipement",
        "equipement_id",
        "groupe_acces",
    }
    if not rows or not required.issubset(rows[0]):
        raise ValueError("inventaire.csv is missing required metadata columns.")
    inventory = {row["document_id"]: row for row in rows}
    if len(inventory) != len(rows):
        raise ValueError("inventaire.csv contains duplicate document IDs.")
    for row in rows:
        source = corpus / row["fichier"]
        if not source.is_file():
            raise FileNotFoundError(f"Inventory source does not exist: {source}")
        if not row["groupe_acces"].strip():
            raise ValueError(f"Document {row['document_id']} has no access group.")
    return inventory


def _chunks(
    text: str,
    max_chars: int = MAX_CHARS,
    overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    paragraphs = [re.sub(r"\s+", " ", part).strip() for part in text.splitlines()]
    paragraphs = [part for part in paragraphs if part]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            start = 0
            while start < len(paragraph):
                end = min(len(paragraph), start + max_chars)
                chunks.append(paragraph[start:end])
                if end == len(paragraph):
                    break
                start = end - overlap
            continue
        candidate = f"{current}\n{paragraph}" if current else paragraph
        if len(candidate) > max_chars:
            chunks.append(current)
            current = f"{current[-overlap:]}\n{paragraph}" if overlap else paragraph
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _image_bytes(path: Path) -> bytes:
    with Image.open(path) as image:
        image.verify()
    return path.read_bytes()


def extract_elements(
    corpus: Path,
    ocr: OCR,
    *,
    excluded_photos: set[str] | None = None,
) -> list[Element]:
    inventory = load_inventory(corpus)
    excluded_photos = excluded_photos or set()
    elements: list[Element] = []
    for document_id, row in inventory.items():
        pdf_path = corpus / row["fichier"]
        family = row["famille_equipement"]
        equipment_id = row["equipement_id"] or None
        groups = [part.strip() for part in row["groupe_acces"].split(";") if part.strip()]
        from llama_index.readers.file import PyMuPDFReader

        llama_documents = PyMuPDFReader().load_data(file_path=pdf_path)
        if len(llama_documents) != int(row["nb_pages"]):
            raise ValueError(f"LlamaIndex page count mismatch for {document_id}.")
        with pymupdf.open(pdf_path) as document:
            if len(document) != int(row["nb_pages"]):
                raise ValueError(f"Page count mismatch for {document_id}.")
            for page_index, page in enumerate(document):
                page_number = page_index + 1
                text = llama_documents[page_index].text.strip()
                element_type = "texte"
                if not text:
                    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
                    text = ocr(pixmap.tobytes("png")).strip()
                    element_type = "ocr"
                if not text:
                    raise ValueError(
                        f"No text could be extracted from {document_id}, page {page_number}."
                    )
                for index, chunk in enumerate(_chunks(text), start=1):
                    elements.append(
                        Element(
                            document_id,
                            row["version"],
                            page_number,
                            f"p{page_number}-chunk{index}",
                            element_type,
                            family,
                            equipment_id,
                            groups,
                            chunk,
                            row["fichier"],
                        )
                    )
                try:
                    tables = page.find_tables()
                except (AttributeError, RuntimeError):
                    tables = None
                if tables:
                    for index, table in enumerate(tables.tables, start=1):
                        table_text = "\n".join(
                            " | ".join(str(cell or "") for cell in line)
                            for line in table.extract()
                        ).strip()
                        if table_text:
                            elements.append(
                                Element(
                                    document_id,
                                    row["version"],
                                    page_number,
                                    f"p{page_number}-table{index}",
                                    "tableau",
                                    family,
                                    equipment_id,
                                    groups,
                                    table_text,
                                    row["fichier"],
                                )
                            )

    photos_manifest = corpus / "photos" / "photos_manifest.csv"
    if photos_manifest.is_file():
        with photos_manifest.open(encoding="utf-8-sig", newline="") as stream:
            for record in csv.DictReader(stream):
                            image_name = record["file"]
                            if image_name in excluded_photos:
                                continue
                            equipment_key = record["equipment_key"]
                            if not equipment_key:
                                if record.get("expected") != "unidentifiable":
                                    raise ValueError(f"Photo {image_name} has no equipment mapping.")
                                continue
                            document_id = f"manuel_{equipment_key}"
                            row = inventory.get(document_id)
                            if row is None:
                                raise ValueError(
                                    f"Photo {image_name} references unknown document {document_id}."
                                )
                            page = (
                                6
                                if record["scenario"].startswith("plaque")
                                else 10
                                if record["scenario"] == "nominal"
                                else 12
                            )
                            image_path = corpus / "photos" / image_name
                            if not image_path.is_file():
                                raise FileNotFoundError(f"Photo referenced by manifest is missing: {image_name}")
                            label_parts = [
                                f"Photo de référence {record['scenario']} du modèle {record['model']}.",
                            ]
                            if record.get("alarm_code"):
                                label_parts.append(f"Code alarme {record['alarm_code']}.")
                            if record.get("notes"):
                                label_parts.append(record["notes"])
                            elements.append(
                                Element(
                                    document_id,
                                    row["version"],
                                    page,
                                    f"photo-{Path(image_name).stem}",
                                    "photo_reference",
                                    row["famille_equipement"],
                                    row["equipement_id"] or None,
                                    [
                                        part.strip()
                                        for part in row["groupe_acces"].split(";")
                                        if part.strip()
                                    ],
                                    " ".join(label_parts),
                                    row["fichier"],
                                    f"photos/{image_name}",
                                    _image_bytes(image_path),
                                )
                            )

    manifest_path = corpus / "manifest" / "elements.jsonl"
    records = [
        json.loads(line)
        for line in manifest_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    seen: set[tuple[str, int, str]] = set()
    for record in records:
        image_name = record.get("image")
        if not image_name:
            continue
        key = (record["document_id"], int(record["page"]), record["element_id"])
        if key in seen:
            continue
        seen.add(key)
        row = inventory[record["document_id"]]
        figure_path = corpus / "figures" / image_name
        if not figure_path.is_file():
            raise FileNotFoundError(f"Figure referenced by manifest is missing: {image_name}")
        elements.append(
            Element(
                record["document_id"],
                row["version"],
                int(record["page"]),
                record["element_id"],
                "figure",
                row["famille_equipement"],
                row["equipement_id"] or None,
                [part.strip() for part in row["groupe_acces"].split(";") if part.strip()],
                (record.get("text") or record.get("section") or "").strip(),
                row["fichier"],
                f"figures/{image_name}",
                _image_bytes(figure_path),
            )
        )
    return elements


def extract_uploaded_pdf(
    content: bytes,
    document_id: str,
    access_groups: list[str],
    ocr: OCR,
) -> list[Element]:
    from llama_index.readers.file import PyMuPDFReader

    with tempfile.TemporaryDirectory() as temporary_directory:
        temporary_pdf = Path(temporary_directory) / "upload.pdf"
        temporary_pdf.write_bytes(content)
        pages = PyMuPDFReader().load_data(file_path=temporary_pdf)

    elements: list[Element] = []
    with pymupdf.open(stream=content, filetype="pdf") as document:
        if not document or len(document) != len(pages):
            raise ValueError("The uploaded PDF could not be parsed page by page.")
        for page_index, page in enumerate(document):
            page_number = page_index + 1
            text = pages[page_index].text.strip()
            element_type = "texte"
            if not text:
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
                text = ocr(pixmap.tobytes("png")).strip()
                element_type = "ocr"
            for index, chunk in enumerate(_chunks(text), start=1):
                elements.append(
                    Element(
                        document_id,
                        "1.0",
                        page_number,
                        f"p{page_number}-chunk{index}",
                        element_type,
                        "non_classee",
                        None,
                        access_groups,
                        chunk,
                        f"pdf/{document_id}.pdf",
                    )
                )

            try:
                tables = page.find_tables()
            except (AttributeError, RuntimeError):
                tables = None
            if tables:
                for index, table in enumerate(tables.tables, start=1):
                    table_text = "\n".join(
                        " | ".join(str(cell or "") for cell in line)
                        for line in table.extract()
                    ).strip()
                    if table_text:
                        elements.append(
                            Element(
                                document_id,
                                "1.0",
                                page_number,
                                f"p{page_number}-table{index}",
                                "tableau",
                                "non_classee",
                                None,
                                access_groups,
                                table_text,
                                f"pdf/{document_id}.pdf",
                            )
                        )

            seen_xrefs: set[int] = set()
            for image_index, image_info in enumerate(page.get_images(full=True), start=1):
                xref = int(image_info[0])
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)
                raw_image = document.extract_image(xref)["image"]
                with Image.open(io.BytesIO(raw_image)) as source_image:
                    normalized = io.BytesIO()
                    source_image.convert("RGB").save(normalized, format="PNG")
                image_bytes = normalized.getvalue()
                visible_text = ocr(image_bytes).strip()
                description = (
                    f"Illustration de la page {page_number} du document importé."
                )
                if visible_text:
                    description += f" Texte détecté dans l'image : {visible_text}"
                element_id = f"p{page_number}-figure{image_index}"
                elements.append(
                    Element(
                        document_id,
                        "1.0",
                        page_number,
                        element_id,
                        "figure",
                        "non_classee",
                        None,
                        access_groups,
                        description,
                        f"pdf/{document_id}.pdf",
                        f"uploads/{document_id}/{element_id}.png",
                        image_bytes,
                    )
                )

    if not elements:
        raise ValueError("The uploaded PDF contains no extractable text or images.")
    return elements


def index_elements(
    elements: list[Element],
    *,
    text_encoder: TextEncoder,
    image_encoder: ImageTextEncoder,
    qdrant_client: Any,
    metadata_store: MetadataStore,
    object_store: ObjectStore,
    collection_name: str,
    batch_size: int = 32,
    replace_collection: bool = True,
) -> int:
    models = None
    if qdrant_client is not None:
        from qdrant_client import models

    if not elements:
        raise ValueError("No searchable elements were extracted.")
    if qdrant_client is not None:
        collection_exists = qdrant_client.collection_exists(collection_name)
        if collection_exists and replace_collection:
            qdrant_client.delete_collection(collection_name)
            collection_exists = False
        if not collection_exists:
            qdrant_client.create_collection(
                collection_name=collection_name,
                vectors_config={
                    "text": models.VectorParams(
                        size=text_encoder.dimension,
                        distance=models.Distance.COSINE,
                    ),
                    "visual": models.VectorParams(
                        size=image_encoder.dimension,
                        distance=models.Distance.COSINE,
                    ),
                },
                on_disk_payload=True,
            )
    payload_rows: list[dict[str, Any]] = []
    all_text_vectors: list[list[float]] = []
    all_visual_vectors: list[list[float]] = []
    for offset in range(0, len(elements), batch_size):
        batch = elements[offset : offset + batch_size]
        text_vectors = text_encoder.encode([item.text or item.element_id for item in batch])
        image_positions = [index for index, item in enumerate(batch) if item.image is not None]
        visual_vectors = image_encoder.encode_text(
            [
                item.text or f"Figure {item.element_id} pour {item.equipment_id or item.family}"
                for item in batch
            ]
        )
        if image_positions:
            encoded_images = image_encoder.encode_images(
                [batch[index].image for index in image_positions if batch[index].image]
            )
            for position, vector in zip(image_positions, encoded_images, strict=True):
                visual_vectors[position] = vector
        all_text_vectors.extend(text_vectors)
        all_visual_vectors.extend(visual_vectors)
        points = []
        for item, text_vector, visual_vector in zip(
            batch, text_vectors, visual_vectors, strict=True
        ):
            if item.image is not None and item.object_key:
                content_type = mimetypes.guess_type(item.object_key)[0] or "image/png"
                object_store.put(item.object_key, item.image, content_type)
            payload = {
                "point_id": item.point_id,
                "document_id": item.document_id,
                "version": item.version,
                "page": item.page,
                "element_id": item.element_id,
                "element_type": item.element_type,
                "family": item.family,
                "equipment_id": item.equipment_id,
                "access_groups": item.access_groups,
                "text": item.text,
                "source_file": item.source_file,
                "object_key": item.object_key,
                "content_sha256": hashlib.sha256(item.text.encode("utf-8")).hexdigest(),
            }
            if qdrant_client is not None:
                points.append(
                    models.PointStruct(
                        id=item.point_id,
                        vector={"text": text_vector, "visual": visual_vector},
                        payload=payload,
                    )
                )
            payload_rows.append(payload)
    metadata_store.initialize()
    clear = getattr(metadata_store, "clear", None)
    if replace_collection and callable(clear):
        clear()
    metadata_store.upsert(payload_rows)
    upsert_vectors = getattr(metadata_store, "upsert_vectors", None)
    if callable(upsert_vectors):
        upsert_vectors(
            payload_rows,
            all_text_vectors,
            all_visual_vectors,
        )
    if qdrant_client is not None:
        for offset in range(0, len(elements), batch_size):
            batch = elements[offset : offset + batch_size]
            points = []
            for index, item in enumerate(batch):
                position = offset + index
                points.append(
                    models.PointStruct(
                        id=item.point_id,
                        vector={
                            "text": all_text_vectors[position],
                            "visual": all_visual_vectors[position],
                        },
                        payload=payload_rows[position],
                    )
                )
            qdrant_client.upsert(
                collection_name=collection_name,
                points=points,
                wait=True,
            )
    return len(payload_rows)
