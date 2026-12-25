from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.acces.acl import Principal
from src.recherche.multimodale import MultimodalSearch

if TYPE_CHECKING:  # évite de charger PyTorch pour de simples annotations
    from src.indexation.embeddings import ImageTextEncoder, TextEncoder


def create_qdrant_client(url: str | None = None, path: str | None = None) -> Any:
    from qdrant_client import QdrantClient

    if path == ":memory:":
        return QdrantClient(":memory:")
    if path:
        return QdrantClient(path=path)
    if not url:
        raise ValueError("A Qdrant URL or local path is required.")
    return QdrantClient(url=url)


def remove_document_points(client: Any, collection_name: str, document_ids: set[str]) -> None:
    from qdrant_client import models

    if not client.collection_exists(collection_name) or not document_ids:
        return
    for document_id in sorted(document_ids):
        client.delete(
            collection_name=collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id",
                            match=models.MatchValue(value=document_id),
                        )
                    ]
                )
            ),
            wait=True,
        )


def search_engine(
    client: Any,
    text_encoder: TextEncoder,
    image_encoder: ImageTextEncoder,
    *,
    collection_name: str,
) -> MultimodalSearch:
    return MultimodalSearch(
        client,
        text_encoder,
        image_encoder,
        collection_name=collection_name,
    )

