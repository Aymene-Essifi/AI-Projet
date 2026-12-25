from __future__ import annotations

import io
import os
from collections.abc import Sequence
from typing import Protocol

import torch
from PIL import Image
from sentence_transformers import SentenceTransformer
from transformers import AutoModel, AutoProcessor


BGE_MODEL = "BAAI/bge-m3"
BGE_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
CLIP_TEXT_MODEL = "sentence-transformers/clip-ViT-B-32-multilingual-v1"
CLIP_TEXT_REVISION = "58edf8cada9e398793dca955574a48cbb7f18be2"
CLIP_IMAGE_MODEL = "sentence-transformers/clip-ViT-B-32"
CLIP_IMAGE_REVISION = "327ab6726d33c0e22f920c83f2ff9e4bd38ca37f"
SIGLIP2_MODEL = "google/siglip2-base-patch16-224"
SIGLIP2_REVISION = "75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2"


class TextEncoder(Protocol):
    dimension: int

    def encode(self, texts: Sequence[str]) -> list[list[float]]: ...


class ImageTextEncoder(Protocol):
    dimension: int

    def encode_text(self, texts: Sequence[str]) -> list[list[float]]: ...

    def encode_images(self, images: Sequence[bytes]) -> list[list[float]]: ...


def _normalize(values: torch.Tensor) -> list[list[float]]:
    return torch.nn.functional.normalize(values.float(), p=2, dim=-1).cpu().tolist()


class BgeM3Encoder:
    def __init__(self, *, device: str = "cpu") -> None:
        self.model = SentenceTransformer(
            BGE_MODEL,
            revision=BGE_REVISION,
            device=device,
        )
        dimension = self.model.get_embedding_dimension()
        if dimension is None:
            raise RuntimeError("BGE-M3 did not expose an embedding dimension.")
        self.dimension = dimension

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        return self.model.encode(
            list(texts),
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        ).tolist()


class OllamaTextEncoder:
    """Alternative légère à BGE-M3 (même dimension), servie par Ollama."""

    dimension = 1024
    instruction = (
        "Instruct: Retrouver le passage de documentation de maintenance qui répond "
        "à la question\nQuery: "
    )

    def __init__(self, model: str | None = None, base_url: str | None = None) -> None:
        from ollama import Client

        self.name = model or os.getenv("OLLAMA_EMBED_MODEL") or "qwen3-embedding:0.6b"
        self.client = Client(
            host=base_url or os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434",
            timeout=120,
        )

    def encode(
        self, texts: Sequence[str], options: dict[str, int] | None = None
    ) -> list[list[float]]:
        return [
            list(vector)
            for vector in self.client.embed(
                model=self.name, input=list(texts), keep_alive="30m", options=options
            ).embeddings
        ]

    def encode_query(self, texts: Sequence[str]) -> list[list[float]]:
        # Une question est courte : un petit contexte libère environ 0,4 Go.
        return self.encode(
            [self.instruction + text[:2000] for text in texts], {"num_ctx": 1024}
        )


class MultilingualClipEncoder:
    def __init__(self, *, device: str = "cpu") -> None:
        self.text_model = SentenceTransformer(
            CLIP_TEXT_MODEL,
            revision=CLIP_TEXT_REVISION,
            device=device,
        )
        self.image_model = SentenceTransformer(
            CLIP_IMAGE_MODEL,
            revision=CLIP_IMAGE_REVISION,
            device=device,
        )
        # Le texte passe par le modèle multilingue : la partie texte de CLIP est inutile.
        self.image_model[0].model.text_model = None
        self.dimension = 512

    def encode_text(self, texts: Sequence[str]) -> list[list[float]]:
        return self.text_model.encode(
            list(texts),
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        ).tolist()

    def encode_images(self, images: Sequence[bytes]) -> list[list[float]]:
        pil_images = [Image.open(io.BytesIO(image)).convert("RGB") for image in images]
        try:
            return self.image_model.encode(
                pil_images,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            ).tolist()
        finally:
            for image in pil_images:
                image.close()


class Siglip2Encoder:
    def __init__(self, *, device: str = "cpu") -> None:
        self.device = torch.device(device)
        self.processor = AutoProcessor.from_pretrained(
            SIGLIP2_MODEL,
            revision=SIGLIP2_REVISION,
        )
        self.model = AutoModel.from_pretrained(
            SIGLIP2_MODEL,
            revision=SIGLIP2_REVISION,
        ).to(self.device).eval()
        projection_size = getattr(self.model.config, "projection_dim", None)
        if projection_size is None:
            projection_size = getattr(
                self.model.config.text_config,
                "projection_size",
                None,
            )
        if projection_size is None:
            raise RuntimeError("SigLIP2 did not expose its projection dimension.")
        self.dimension = int(projection_size)

    @torch.inference_mode()
    def encode_text(self, texts: Sequence[str]) -> list[list[float]]:
        inputs = self.processor(
            text=list(texts),
            padding="max_length",
            truncation=True,
            return_tensors="pt",
        ).to(self.device)
        outputs = self.model.get_text_features(**inputs)
        features = getattr(outputs, "pooler_output", outputs)
        if not isinstance(features, torch.Tensor):
            raise RuntimeError("SigLIP2 returned no pooled text features.")
        return _normalize(features)

    @torch.inference_mode()
    def encode_images(self, images: Sequence[bytes]) -> list[list[float]]:
        pil_images = [Image.open(io.BytesIO(image)).convert("RGB") for image in images]
        try:
            inputs = self.processor(images=pil_images, return_tensors="pt").to(self.device)
            outputs = self.model.get_image_features(**inputs)
            features = getattr(outputs, "pooler_output", outputs)
            if not isinstance(features, torch.Tensor):
                raise RuntimeError("SigLIP2 returned no pooled image features.")
            return _normalize(features)
        finally:
            for image in pil_images:
                image.close()


class DeterministicTestEncoder:
    dimension = 4

    @staticmethod
    def _vector(value: str) -> list[float]:
        import hashlib

        digest = hashlib.sha256(value.encode("utf-8")).digest()
        return [digest[index] / 255 for index in range(4)]

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def encode_text(self, texts: Sequence[str]) -> list[list[float]]:
        return self.encode(texts)

    def encode_images(self, images: Sequence[bytes]) -> list[list[float]]:
        return [self._vector(image.hex()) for image in images]
