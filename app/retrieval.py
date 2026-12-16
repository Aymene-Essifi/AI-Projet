from __future__ import annotations

import io
import json
import math
import re
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from app.security import (
    AuthenticatedPrincipal,
    authorized_group_ids,
    is_authorized,
)
from ingestion.pdf_ingestion import DocumentBlock


_TOKEN = re.compile(r"\w+", flags=re.UNICODE)
_RRF_K = 60


def _image_descriptor(image_bytes: bytes) -> list[float]:
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            image = source.convert("RGB").resize((16, 16))
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("The uploaded file is not a readable image.") from exc

    pixels = list(image.getdata())
    centered_pixels: list[float] = []
    for channel in range(3):
        values = [pixel[channel] for pixel in pixels]
        mean = sum(values) / len(values)
        centered_pixels.extend((value - mean) / 255 for value in values)

    color_histogram = [0.0] * 24
    for pixel in pixels:
        for channel, value in enumerate(pixel):
            bucket = min(7, value // 32)
            color_histogram[channel * 8 + bucket] += 1 / len(pixels)

    return centered_pixels + [value * 0.25 for value in color_histogram]


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    dot_product = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return max(0.0, min(1.0, (dot_product / (left_norm * right_norm) + 1) / 2))


class RetrievalIndex:
    """Local SQLite FTS index with ACL-filtered text and page-image search."""

    def __init__(
        self,
        database_path: str | Path,
        *,
        visual_min_similarity: float = 0.85,
    ) -> None:
        if not 0 <= visual_min_similarity <= 1:
            raise ValueError("visual_min_similarity must be between 0 and 1.")
        self.database_path = Path(database_path)
        self.visual_min_similarity = visual_min_similarity

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _initialize(connection: sqlite3.Connection) -> None:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS blocks (
                id INTEGER PRIMARY KEY,
                document_id TEXT NOT NULL,
                version TEXT NOT NULL,
                page INTEGER NOT NULL CHECK (page > 0),
                element_id TEXT NOT NULL,
                block_type TEXT NOT NULL,
                text TEXT NOT NULL,
                equipment_type TEXT,
                metadata_json TEXT NOT NULL,
                UNIQUE(document_id, version, page, element_id)
            );
            CREATE TABLE IF NOT EXISTS block_access (
                block_id INTEGER NOT NULL REFERENCES blocks(id) ON DELETE CASCADE,
                group_id TEXT NOT NULL,
                PRIMARY KEY(block_id, group_id)
            );
            CREATE INDEX IF NOT EXISTS idx_block_access_group
                ON block_access(group_id, block_id);
            CREATE VIRTUAL TABLE IF NOT EXISTS blocks_fts USING fts5(
                text, content='blocks', content_rowid='id'
            );
            CREATE TRIGGER IF NOT EXISTS blocks_ai AFTER INSERT ON blocks BEGIN
                INSERT INTO blocks_fts(rowid, text) VALUES (new.id, new.text);
            END;
            CREATE TRIGGER IF NOT EXISTS blocks_ad AFTER DELETE ON blocks BEGIN
                INSERT INTO blocks_fts(blocks_fts, rowid, text)
                VALUES ('delete', old.id, old.text);
            END;
            CREATE TABLE IF NOT EXISTS page_images (
                id INTEGER PRIMARY KEY,
                document_id TEXT NOT NULL,
                version TEXT NOT NULL,
                page INTEGER NOT NULL CHECK (page > 0),
                image BLOB NOT NULL,
                descriptor_json TEXT NOT NULL,
                UNIQUE(document_id, version, page)
            );
            CREATE TABLE IF NOT EXISTS image_access (
                image_id INTEGER NOT NULL REFERENCES page_images(id) ON DELETE CASCADE,
                group_id TEXT NOT NULL,
                PRIMARY KEY(image_id, group_id)
            );
            CREATE INDEX IF NOT EXISTS idx_image_access_group
                ON image_access(group_id, image_id);
            """
        )

    def index_document(self, blocks: list[DocumentBlock]) -> int:
        if not blocks:
            raise ValueError("A document must contain at least one indexable block.")

        identity = {(block.document_id, block.version) for block in blocks}
        if len(identity) != 1:
            raise ValueError("A single index operation must contain one document version.")
        document_id, version = next(iter(identity))
        groups = frozenset(blocks[0].access_groups)
        if not document_id.strip() or not version.strip():
            raise ValueError("Document IDs and versions must not be empty.")
        if not groups or any(not group.strip() for group in groups):
            raise ValueError(
                f"Document {document_id} must have explicit access groups."
            )

        seen_elements: set[tuple[int, str]] = set()
        page_images: dict[int, bytes] = {}
        for block in blocks:
            if block.page <= 0 or not block.element_id.strip():
                raise ValueError("Each block must have a positive page and element ID.")
            if frozenset(block.access_groups) != groups:
                raise ValueError(
                    f"Access groups must be consistent within {document_id}."
                )
            key = (block.page, block.element_id)
            if key in seen_elements:
                raise ValueError(
                    f"Duplicate element {block.element_id} on page {block.page}."
                )
            seen_elements.add(key)
            if block.page_image is not None:
                previous = page_images.setdefault(block.page, block.page_image)
                if previous != block.page_image:
                    raise ValueError(
                        f"Different page images were supplied for page {block.page}."
                    )

        connection = self._connect()
        try:
            self._initialize(connection)
            with connection:
                connection.execute(
                    "DELETE FROM blocks WHERE document_id = ? AND version = ?",
                    (document_id, version),
                )
                connection.execute(
                    "DELETE FROM page_images WHERE document_id = ? AND version = ?",
                    (document_id, version),
                )
                for block in blocks:
                    cursor = connection.execute(
                        """
                        INSERT INTO blocks (
                            document_id, version, page, element_id, block_type,
                            text, equipment_type, metadata_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            block.document_id,
                            block.version,
                            block.page,
                            block.element_id,
                            block.block_type,
                            block.text,
                            block.equipment_type,
                            json.dumps(block.metadata, ensure_ascii=False),
                        ),
                    )
                    connection.executemany(
                        "INSERT INTO block_access(block_id, group_id) VALUES (?, ?)",
                        [
                            (cursor.lastrowid, group)
                            for group in sorted(groups)
                        ],
                    )

                for page, image_bytes in page_images.items():
                    cursor = connection.execute(
                        """
                        INSERT INTO page_images (
                            document_id, version, page, image, descriptor_json
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            document_id,
                            version,
                            page,
                            image_bytes,
                            json.dumps(_image_descriptor(image_bytes)),
                        ),
                    )
                    connection.executemany(
                        "INSERT INTO image_access(image_id, group_id) VALUES (?, ?)",
                        [
                            (cursor.lastrowid, group)
                            for group in sorted(groups)
                        ],
                    )
        finally:
            connection.close()
        return len(blocks)

    def search(
        self,
        query: str,
        principal: AuthenticatedPrincipal,
        *,
        image_bytes: bytes | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        groups = authorized_group_ids(principal)
        if not query.strip() and image_bytes is None:
            raise ValueError("A text question or an image is required.")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")

        text_hits = self._search_text(query, groups, limit * 5) if query.strip() else []
        visual_hits = (
            self._search_image(image_bytes, groups, limit * 5)
            if image_bytes is not None
            else []
        )
        merged: dict[tuple[str, str, int], dict[str, Any]] = {}
        for modality, hits in (("text", text_hits), ("image", visual_hits)):
            for rank, hit in enumerate(hits, start=1):
                key = (hit["document_id"], hit["version"], hit["page"])
                result = merged.get(key)
                if result is None:
                    result = {**hit, "modalities": [], "score": 0.0}
                    merged[key] = result
                if modality not in result["modalities"]:
                    result["modalities"].append(modality)
                result["score"] += 1 / (_RRF_K + rank)
                if modality == "text":
                    result.update(
                        {
                            "element_id": hit["element_id"],
                            "block_type": hit["block_type"],
                            "text": hit["text"],
                        }
                    )
                elif result.get("text") is None:
                    result.update(
                        {
                            "element_id": hit["element_id"],
                            "block_type": "image",
                            "text": hit["text"],
                        }
                    )
                if "visual_similarity" in hit:
                    result["visual_similarity"] = hit["visual_similarity"]

        allowed = [
            item for item in merged.values() if is_authorized(principal, item)
        ]
        allowed.sort(key=lambda item: item["score"], reverse=True)
        return [
            {key: value for key, value in item.items() if key != "access_groups"}
            for item in allowed[:limit]
        ]

    def _search_text(
        self,
        query: str,
        groups: frozenset[str],
        limit: int,
    ) -> list[dict[str, Any]]:
        terms = list(dict.fromkeys(_TOKEN.findall(query)))
        if not terms:
            return []
        match_query = " OR ".join(f'"{term}"' for term in terms)
        placeholders = ",".join("?" for _ in groups)
        connection = self._connect()
        try:
            self._initialize(connection)
            rows = connection.execute(
                f"""
                SELECT b.*, bm25(blocks_fts) AS rank
                FROM blocks_fts
                JOIN blocks b ON b.id = blocks_fts.rowid
                WHERE blocks_fts MATCH ?
                  AND EXISTS (
                      SELECT 1 FROM block_access a
                      WHERE a.block_id = b.id AND a.group_id IN ({placeholders})
                  )
                ORDER BY rank
                LIMIT ?
                """,
                (match_query, *sorted(groups), limit),
            ).fetchall()
            return [self._row_to_hit(connection, row) for row in rows]
        finally:
            connection.close()

    def _search_image(
        self,
        image_bytes: bytes,
        groups: frozenset[str],
        limit: int,
    ) -> list[dict[str, Any]]:
        query_descriptor = _image_descriptor(image_bytes)
        placeholders = ",".join("?" for _ in groups)
        connection = self._connect()
        try:
            self._initialize(connection)
            rows = connection.execute(
                f"""
                SELECT i.document_id, i.version, i.page, i.descriptor_json,
                       (SELECT group_concat(a.group_id, char(31))
                        FROM image_access a WHERE a.image_id = i.id) AS access_groups,
                       (SELECT group_concat(b.text, ' ')
                        FROM blocks b
                        WHERE b.document_id = i.document_id
                          AND b.version = i.version AND b.page = i.page) AS text
                FROM page_images i
                WHERE EXISTS (
                    SELECT 1 FROM image_access a
                    WHERE a.image_id = i.id AND a.group_id IN ({placeholders})
                )
                """,
                sorted(groups),
            ).fetchall()
            hits = []
            for row in rows:
                similarity = _cosine_similarity(
                    query_descriptor,
                    json.loads(row["descriptor_json"]),
                )
                if similarity < self.visual_min_similarity:
                    continue
                hits.append(
                    {
                        "document_id": row["document_id"],
                        "version": row["version"],
                        "page": row["page"],
                        "element_id": f"image:page:{row['page']}",
                        "block_type": "image",
                        "text": (row["text"] or "")[:5000],
                        "access_groups": row["access_groups"].split(chr(31)),
                        "visual_similarity": similarity,
                        "modalities": ["image"],
                    }
                )
            hits.sort(
                key=lambda item: item["visual_similarity"],
                reverse=True,
            )
            return hits[:limit]
        finally:
            connection.close()

    @staticmethod
    def _row_to_hit(
        connection: sqlite3.Connection,
        row: sqlite3.Row,
    ) -> dict[str, Any]:
        groups = connection.execute(
            "SELECT group_id FROM block_access WHERE block_id = ?",
            (row["id"],),
        ).fetchall()
        return {
            "document_id": row["document_id"],
            "version": row["version"],
            "page": row["page"],
            "element_id": row["element_id"],
            "block_type": row["block_type"],
            "text": row["text"],
            "equipment_type": row["equipment_type"],
            "metadata": json.loads(row["metadata_json"]),
            "access_groups": [group["group_id"] for group in groups],
        }
