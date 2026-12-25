from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import psycopg2
from minio import Minio
from pgvector.psycopg2 import register_vector


class ObjectStore:
    def __init__(self, endpoint: str | None = None) -> None:
        raw_endpoint = endpoint or os.getenv("MINIO_ENDPOINT", "localhost:9000")
        secure = raw_endpoint.startswith("https://")
        self.client = Minio(
            raw_endpoint.removeprefix("https://").removeprefix("http://"),
            access_key=os.getenv("MINIO_ACCESS_KEY", ""),
            secret_key=os.getenv("MINIO_SECRET_KEY", ""),
            secure=secure,
        )
        self.bucket = os.getenv("MINIO_BUCKET", "maintidoc-corpus")

    def ensure_bucket(self) -> None:
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        from io import BytesIO

        self.ensure_bucket()
        self.client.put_object(
            self.bucket,
            key,
            BytesIO(data),
            length=len(data),
            content_type=content_type,
        )

    def read(self, key: str) -> tuple[bytes, str]:
        response = self.client.get_object(self.bucket, key)
        try:
            return response.read(), response.headers.get(
                "Content-Type", "application/octet-stream"
            )
        finally:
            response.close()
            response.release_conn()


class MetadataStore:
    def __init__(self, dsn: str | None = None) -> None:
        self.dsn = dsn or os.getenv("POSTGRES_URL", "")
        if not self.dsn:
            raise RuntimeError("POSTGRES_URL is required for corpus ingestion.")

    def initialize(self) -> None:
        schema_path = Path(__file__).with_name("schema.sql")
        with psycopg2.connect(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(schema_path.read_text(encoding="utf-8"))

    def clear(self) -> None:
        with psycopg2.connect(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM maintidoc_elements")

    def upsert(self, payloads: Iterable[dict[str, Any]]) -> None:
        with psycopg2.connect(self.dsn) as connection:
            with connection.cursor() as cursor:
                for payload in payloads:
                    cursor.execute(
                        """
                        INSERT INTO maintidoc_elements
                          (point_id, document_id, version, page, element_id,
                           element_type, family, equipment_id, access_groups,
                           text_content, object_key, source_file)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (point_id) DO UPDATE SET
                          document_id = EXCLUDED.document_id,
                          version = EXCLUDED.version,
                          page = EXCLUDED.page,
                          element_id = EXCLUDED.element_id,
                          element_type = EXCLUDED.element_type,
                          family = EXCLUDED.family,
                          equipment_id = EXCLUDED.equipment_id,
                          access_groups = EXCLUDED.access_groups,
                          text_content = EXCLUDED.text_content,
                          object_key = EXCLUDED.object_key,
                          source_file = EXCLUDED.source_file
                        """,
                        (
                            payload["point_id"],
                            payload["document_id"],
                            payload["version"],
                            payload["page"],
                            payload["element_id"],
                            payload["element_type"],
                            payload["family"],
                            payload["equipment_id"],
                            payload["access_groups"],
                            payload.get("text", ""),
                            payload.get("object_key"),
                            payload["source_file"],
                        ),
                    )

    def upsert_vectors(
        self,
        payloads: Iterable[dict[str, Any]],
        text_vectors: Iterable[list[float]],
        visual_vectors: Iterable[list[float]],
    ) -> None:
        rows = list(zip(payloads, text_vectors, visual_vectors, strict=True))
        with psycopg2.connect(self.dsn) as connection:
            register_vector(connection)
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    INSERT INTO maintidoc_element_vectors
                      (point_id, text_embedding, visual_embedding)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (point_id) DO UPDATE SET
                      text_embedding = EXCLUDED.text_embedding,
                      visual_embedding = EXCLUDED.visual_embedding
                    """,
                    [
                        (row["point_id"], text_vector, visual_vector)
                        for row, text_vector, visual_vector in rows
                    ],
                )

    def search_vectors(
        self,
        vector_name: str,
        vector: list[float],
        groups: list[str],
        limit: int,
    ) -> list[dict[str, Any]]:
        columns = {
            "text": "text_embedding",
            "visual": "visual_embedding",
        }
        try:
            column = columns[vector_name]
        except KeyError as exc:
            raise ValueError(f"Unsupported vector name: {vector_name}.") from exc
        with psycopg2.connect(self.dsn) as connection:
            register_vector(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT e.point_id, e.document_id, e.version, e.page, e.element_id,
                           e.element_type, e.family, e.equipment_id, e.access_groups,
                           e.text_content, e.source_file, e.object_key,
                           v.{column} <=> %s AS distance
                    FROM maintidoc_elements e
                    JOIN maintidoc_element_vectors v USING (point_id)
                    WHERE e.access_groups && %s
                    ORDER BY v.{column} <=> %s, e.document_id, e.page
                    LIMIT %s
                    """,
                    (vector, groups, vector, limit),
                )
                names = [item[0] for item in cursor.description]
                return [
                    {**dict(zip(names, row, strict=True)), "score": 1.0 - row[-1]}
                    for row in cursor.fetchall()
                ]

    def get_authorized_source(
        self,
        document_id: str,
        groups: list[str],
    ) -> dict[str, Any] | None:
        with psycopg2.connect(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT point_id, source_file
                    FROM maintidoc_elements
                    WHERE document_id = %s AND access_groups && %s
                    ORDER BY page, element_id
                    LIMIT 1
                    """,
                    (document_id, groups),
                )
                row = cursor.fetchone()
        if row is None:
            return None
        return {"point_id": str(row[0]), "source_file": row[1]}

    def get_authorized_asset(
        self,
        point_id: str,
        groups: list[str],
    ) -> dict[str, Any] | None:
        with psycopg2.connect(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT object_key
                    FROM maintidoc_elements
                    WHERE point_id = %s AND access_groups && %s
                    """,
                    (point_id, groups),
                )
                row = cursor.fetchone()
        return {"object_key": row[0]} if row and row[0] else None


def upload_originals(
    corpus: Path,
    object_store: ObjectStore,
    *,
    excluded_photos: set[str] | None = None,
) -> int:
    object_store.ensure_bucket()
    excluded_photos = excluded_photos or set()
    count = 0
    for subdir in ("pdf", "figures", "photos"):
        directory = corpus / subdir
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if path.is_file() and not (
                subdir == "photos" and path.name in excluded_photos
            ) and path.suffix.lower() != ".csv":
                suffix = path.suffix.lower()
                media = (
                    "application/pdf"
                    if suffix == ".pdf"
                    else "image/jpeg"
                    if suffix in {".jpg", ".jpeg"}
                    else "image/png"
                )
                object_store.put(f"{subdir}/{path.name}", path.read_bytes(), media)
                count += 1
    return count
