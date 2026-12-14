from __future__ import annotations

from typing import Any

from src.maintidoc_l2.acl import Principal, allowed_groups, is_authorized
from src.maintidoc_l2.embeddings import ImageTextEncoder, TextEncoder
from src.maintidoc_l2.storage import MetadataStore


RRF_K = 60


class PgVectorSearch:
    def __init__(
        self,
        metadata_store: MetadataStore,
        text_encoder: TextEncoder,
        image_encoder: ImageTextEncoder,
    ) -> None:
        self.metadata_store = metadata_store
        self.text_encoder = text_encoder
        self.image_encoder = image_encoder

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

        groups = allowed_groups(principal)
        ranked_lists: list[tuple[str, list[dict[str, Any]]]] = []
        if question.strip():
            ranked_lists.append(
                (
                    "text",
                    self.metadata_store.search_vectors(
                        "text",
                        self.text_encoder.encode([question])[0],
                        groups,
                        limit * 5,
                    ),
                )
            )
            if mode == "multimodal":
                ranked_lists.append(
                    (
                        "text_to_image",
                        self.metadata_store.search_vectors(
                            "visual",
                            self.image_encoder.encode_text([question])[0],
                            groups,
                            limit * 5,
                        ),
                    )
                )
        if photo is not None and mode == "multimodal":
            ranked_lists.append(
                (
                    "photo",
                    self.metadata_store.search_vectors(
                        "visual",
                        self.image_encoder.encode_images([photo])[0],
                        groups,
                        limit * 5,
                    ),
                )
            )

        fused: dict[str, dict[str, Any]] = {}
        for modality, ranked in ranked_lists:
            for rank, payload in enumerate(ranked, start=1):
                point_id = str(payload.get("point_id", ""))
                if not point_id or not is_authorized(principal, payload):
                    continue
                entry = fused.setdefault(
                    point_id,
                    {"payload": payload, "score": 0.0, "modalities": []},
                )
                entry["score"] += 1 / (RRF_K + rank)
                if modality not in entry["modalities"]:
                    entry["modalities"].append(modality)

        ordered = sorted(
            fused.values(),
            key=lambda item: (
                -item["score"],
                item["payload"]["document_id"],
                item["payload"]["page"],
            ),
        )
        results = []
        for item in ordered[:limit]:
            payload = item["payload"]
            results.append(
                {
                    "point_id": str(payload["point_id"]),
                    "document_id": payload["document_id"],
                    "version": payload["version"],
                    "page": payload["page"],
                    "element_id": payload["element_id"],
                    "element_type": payload["element_type"],
                    "family": payload["family"],
                    "equipment_id": payload["equipment_id"],
                    "text": payload["text_content"],
                    "score": item["score"],
                    "modalities": item["modalities"],
                    "document_url": (
                        f"/documents/{payload['document_id']}#page={payload['page']}"
                    ),
                    "asset_url": (
                        f"/assets/{payload['point_id']}"
                        if payload.get("object_key")
                        else None
                    ),
                }
            )
        return results
