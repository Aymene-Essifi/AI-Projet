"""Mode local : mêmes interfaces que PostgreSQL et MinIO, sans serveur à lancer."""

from __future__ import annotations

import mimetypes
from collections.abc import Iterable
from pathlib import Path
from typing import Any


class MetadonneesQdrant:
    """Lit les métadonnées dans Qdrant ; les droits font partie de la requête."""

    def __init__(self, client: Any, collection: str) -> None:
        self.client = client
        self.collection = collection

    def initialize(self) -> None:
        """Rien à créer : la collection porte déjà les métadonnées."""

    def upsert(self, payloads: Iterable[dict[str, Any]]) -> None:
        """Les métadonnées sont écrites avec les vecteurs."""

    def _premier(self, champ: str, valeur: str, groups: list[str]) -> dict | None:
        from qdrant_client import models

        points, _ = self.client.scroll(
            self.collection,
            scroll_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key=champ, match=models.MatchValue(value=valeur)
                    ),
                    models.FieldCondition(
                        key="access_groups", match=models.MatchAny(any=groups)
                    ),
                ]
            ),
            limit=1,
        )
        return points[0].payload if points else None

    def get_authorized_source(self, document_id: str, groups: list[str]) -> dict | None:
        ligne = self._premier("document_id", document_id, groups)
        return ligne and {
            "point_id": ligne["point_id"], "source_file": ligne["source_file"]
        }

    def get_authorized_asset(self, point_id: str, groups: list[str]) -> dict | None:
        ligne = self._premier("point_id", point_id, groups)
        return {"object_key": ligne["object_key"]} if ligne and ligne["object_key"] else None


class FichiersLocaux:
    """Lit le corpus sur disque ; les ajouts vont dans un dossier séparé."""

    def __init__(self, corpus: Path, ajouts: Path) -> None:
        self.corpus = corpus.resolve()
        self.ajouts = ajouts.resolve()

    def put(self, key: str, data: bytes, content_type: str) -> None:
        if self._chemin(self.corpus, key).is_file():
            return
        cible = self._chemin(self.ajouts, key)
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_bytes(data)

    def read(self, key: str) -> tuple[bytes, str]:
        for racine in (self.corpus, self.ajouts):
            chemin = self._chemin(racine, key)
            if chemin.is_file():
                return chemin.read_bytes(), (
                    mimetypes.guess_type(key)[0] or "application/octet-stream"
                )
        raise FileNotFoundError("Fichier introuvable.")

    @staticmethod
    def _chemin(racine: Path, key: str) -> Path:
        chemin = (racine / key).resolve()
        if not chemin.is_relative_to(racine):
            raise FileNotFoundError("Chemin invalide.")
        return chemin
