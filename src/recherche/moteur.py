"""Assemble encodeurs, index et stockage selon MAINTIDOC_MODE (serveurs ou local)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient

from src.recherche.multimodale import MultimodalSearch

RACINE = Path(__file__).resolve().parents[2]
# Écrit seulement quand l'index local est complet.
MARQUEUR_INDEX = RACINE / "data" / "qdrant_local.complet"


@dataclass
class Moteur:
    client: Any
    collection: str
    encodeur_texte: Any
    encodeur_image: Any
    metadonnees: Any
    fichiers: Any
    recherche: MultimodalSearch

    @property
    def version_index(self) -> str:
        nombre = self.client.count(self.collection).count
        return f"{self.collection}:{nombre}"


def mode_local() -> bool:
    return os.getenv("MAINTIDOC_MODE", "serveurs") == "local"


def creer_moteur() -> Moteur:
    from src.indexation.embeddings import (
        BgeM3Encoder,
        MultilingualClipEncoder,
        OllamaTextEncoder,
    )

    ollama = os.getenv("TEXT_ENCODER", "bge-m3") == "ollama"
    encodeur_texte = OllamaTextEncoder() if ollama else BgeM3Encoder()
    encodeur_image = MultilingualClipEncoder()
    # Le nom de collection dépend de l'encodeur : deux espaces vectoriels différents
    # ne peuvent donc pas être mélangés.
    collection = os.getenv("QDRANT_COLLECTION") or "maintidoc_elements"
    if ollama:
        collection += "_qwen3"
    if mode_local():
        from src.indexation.local import FichiersLocaux, MetadonneesQdrant

        client = QdrantClient(path=str(RACINE / "data" / "qdrant_local"))
        metadonnees: Any = MetadonneesQdrant(client, collection)
        fichiers: Any = FichiersLocaux(RACINE / "corpus", RACINE / "data" / "ajouts")
    else:
        from src.indexation.storage import MetadataStore, ObjectStore

        client = QdrantClient(url=os.getenv("QDRANT_URL") or "http://localhost:6333")
        metadonnees, fichiers = MetadataStore(), ObjectStore()
    return Moteur(
        client, collection, encodeur_texte, encodeur_image, metadonnees, fichiers,
        MultimodalSearch(
            client, encodeur_texte, encodeur_image, collection_name=collection
        ),
    )
