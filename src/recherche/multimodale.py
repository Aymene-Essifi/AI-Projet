from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

from src.acces.acl import Principal, allowed_groups, is_authorized

if TYPE_CHECKING:  # évite de charger PyTorch pour de simples annotations
    from src.indexation.embeddings import ImageTextEncoder, TextEncoder


RRF_K = 60


class MultimodalSearch:
    def __init__(
        self,
        client: Any,
        text_encoder: TextEncoder,
        image_encoder: ImageTextEncoder,
        *,
        collection_name: str = "maintidoc_elements",
        fetch_asset_url: str = "/assets",
    ) -> None:
        self.client = client
        self.text_encoder = text_encoder
        self.image_encoder = image_encoder
        self.collection_name = collection_name
        self.fetch_asset_url = fetch_asset_url

    @staticmethod
    def access_filter(principal: Principal) -> Any:
        from qdrant_client import models

        return models.Filter(
            must=[
                models.FieldCondition(
                    key="access_groups",
                    match=models.MatchAny(any=allowed_groups(principal)),
                )
            ]
        )

    def _query(
        self,
        vector: list[float],
        vector_name: str,
        query_filter: Any,
        limit: int,
    ) -> list[dict[str, Any]]:
        response = self.client.query_points(
            collection_name=self.collection_name,
            query=vector,
            using=vector_name,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
            with_vectors=False,
        )
        return [
            {"payload": point.payload or {}, "score": float(point.score)}
            for point in response.points
        ]

    def search(
        self,
        question: str,
        principal: Principal,
        *,
        photo: bytes | None = None,
        limit: int = 5,
        mode: str = "multimodal",
    ) -> list[dict[str, Any]]:
        if mode not in {"text_only", "multimodal"}:
            raise ValueError("mode must be text_only or multimodal.")
        if not question.strip() and photo is None:
            raise ValueError("A question or a photo is required.")
        if not 1 <= limit <= 20:
            raise ValueError("limit must be between 1 and 20.")
        query_filter = self.access_filter(principal)
        ranked_lists: list[tuple[str, list[dict[str, Any]]]] = []
        if question.strip():
            ranked_lists.append(
                ("text", self._query(
                    getattr(
                        self.text_encoder, "encode_query", self.text_encoder.encode
                    )([question])[0],
                    "text",
                    query_filter,
                    limit * 5,
                ))
            )
            if mode == "multimodal":
                ranked_lists.append(
                    ("text_to_image", self._query(
                        self.image_encoder.encode_text([question])[0],
                        "visual",
                        query_filter,
                        limit * 5,
                    ))
                )
        if photo is not None and mode == "multimodal":
            ranked_lists.append(
                ("photo", self._query(
                    self.image_encoder.encode_images([photo])[0],
                    "visual",
                    query_filter,
                    limit * 5,
                ))
            )

        fused: dict[str, dict[str, Any]] = {}
        for modality, ranked in ranked_lists:
            for rank, result in enumerate(ranked, start=1):
                payload = result["payload"]
                point_id = str(payload.get("point_id", ""))
                if not point_id or not is_authorized(principal, payload):
                    continue
                entry = fused.setdefault(
                    point_id,
                    {"payload": payload, "score": 0.0, "modalities": []},
                )
                if modality == "text":
                    entry["text_similarity"] = result["score"]
                entry["score"] += 1 / (RRF_K + rank)
                if modality not in entry["modalities"]:
                    entry["modalities"].append(modality)
        sorted_items = sorted(
            fused.values(),
            key=lambda item: (-item["score"], item["payload"]["document_id"], item["payload"]["page"]),
        )
        results = []
        for item in sorted_items[:limit]:
            payload = item["payload"]
            results.append(
                {
                    "point_id": payload["point_id"],
                    "document_id": payload["document_id"],
                    "version": payload["version"],
                    "page": payload["page"],
                    "element_id": payload["element_id"],
                    "element_type": payload["element_type"],
                    "family": payload["family"],
                    "equipment_id": payload["equipment_id"],
                    "text": payload["text"],
                    "access_groups": payload["access_groups"],
                    "text_similarity": item.get("text_similarity"),
                    "score": item["score"],
                    "modalities": item["modalities"],
                    "document_url": (
                        f"/documents/{payload['document_id']}#page={payload['page']}"
                    ),
                    "asset_url": (
                        f"{self.fetch_asset_url}/{payload['point_id']}"
                        if payload.get("object_key")
                        else None
                    ),
                }
            )
        return results

