from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import psycopg2
from minio import Minio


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
