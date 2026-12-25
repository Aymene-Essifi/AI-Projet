"""Contrôle d'accès : jetons par usage, index local et référentiel d'équipements."""

from __future__ import annotations

import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qdrant_client import QdrantClient, models

from src.acces.acl import Principal
from src.acces.jetons import (
    JetonInvalide,
    jeton_approbation,
    jeton_identite,
    principal_mcp,
)
from src.agent.analyse import autorise, charger_equipements
from src.indexation.local import FichiersLocaux, MetadonneesQdrant

ROOT = Path(__file__).resolve().parents[1]


class AccesTests(unittest.TestCase):
    def test_jeton_d_identite_lie_a_son_usage(self) -> None:
        with patch.dict(os.environ, {"APP_AUTH_SECRET": "x" * 40}):
            principal = Principal("tech_pompes", frozenset({"grp_pompes"}))
            jeton = jeton_identite(principal)
            self.assertEqual(principal_mcp(jeton), principal)
            for faux in ("", jeton + "0", jeton_approbation("tech_pompes", "a", "b", "c")):
                with self.assertRaises(JetonInvalide):
                    principal_mcp(faux)
        with patch.dict(os.environ, {"APP_AUTH_SECRET": "y" * 40}):
            with self.assertRaises(JetonInvalide):
                principal_mcp(jeton)

    def test_referentiel_coherent_avec_l_inventaire(self) -> None:
        with (ROOT / "corpus" / "inventaire.csv").open(
            encoding="utf-8-sig", newline=""
        ) as flux:
            inventaire = {
                identifiant
                for ligne in csv.DictReader(flux)
                for identifiant in ligne["equipement_id"].split(";") if identifiant
            }
        equipements = charger_equipements()
        self.assertEqual({e["equipement_id"] for e in equipements}, inventaire)
        sous_traitant = Principal("s", frozenset({"grp_soustraitants"}))
        self.assertFalse(
            any(autorise(e, sous_traitant, equipements) for e in inventaire)
        )

    def test_metadonnees_locales_filtrees_par_groupe(self) -> None:
        client = QdrantClient(":memory:")
        client.create_collection(
            "c", vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE)
        )
        client.upsert("c", [models.PointStruct(id=1, vector=[1, 0], payload={
            "point_id": "p1", "document_id": "doc", "source_file": "pdf/doc.pdf",
            "object_key": "figures/f.png", "access_groups": ["grp_pompes"],
        })])
        lecture = MetadonneesQdrant(client, "c")
        self.assertTrue(lecture.get_authorized_source("doc", ["grp_pompes"]))
        self.assertTrue(lecture.get_authorized_asset("p1", ["grp_pompes"]))
        self.assertIsNone(lecture.get_authorized_source("doc", ["grp_compresseurs"]))
        self.assertIsNone(lecture.get_authorized_asset("p1", ["grp_compresseurs"]))

    def test_chemin_hors_du_corpus_refuse(self) -> None:
        with tempfile.TemporaryDirectory() as dossier:
            fichiers = FichiersLocaux(ROOT / "corpus", Path(dossier))
            with self.assertRaises(FileNotFoundError):
                fichiers.read("../.env")
            with self.assertRaises(FileNotFoundError):
                fichiers.put("../intrus.txt", b"x", "text/plain")


if __name__ == "__main__":
    unittest.main()
