"""Indexe le corpus. Exemple : python -m scripts.ingest --exclude-photos-file ..."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

from dotenv import load_dotenv

from src.indexation.storage import upload_originals
from src.ingestion.extraction import extract_elements, index_elements
from src.ingestion.ocr import RapidOCREngine
from src.recherche.moteur import MARQUEUR_INDEX, creer_moteur, mode_local

ROOT = Path(__file__).resolve().parents[1]


class EncodeurReprenable:
    """Garde les vecteurs déjà calculés : une indexation interrompue peut reprendre."""

    def __init__(self, encodeur, chemin: Path, total: int) -> None:
        self.encodeur, self.dimension, self.total = encodeur, encodeur.dimension, total
        self.modele = getattr(encodeur, "name", type(encodeur).__name__)
        self.faits = 0
        chemin.parent.mkdir(parents=True, exist_ok=True)
        self.cache = sqlite3.connect(chemin)
        self.cache.execute(
            "CREATE TABLE IF NOT EXISTS vecteurs (cle TEXT PRIMARY KEY, valeur TEXT)"
        )

    def encode(self, textes):
        cles = [
            hashlib.sha256(f"{self.modele}\0{texte}".encode()).hexdigest() for texte in textes
        ]
        lire = "SELECT valeur FROM vecteurs WHERE cle = ?"
        connus = {cle: self.cache.execute(lire, (cle,)).fetchone() for cle in cles}
        manquants = {
            cle: texte for cle, texte in zip(cles, textes, strict=True) if not connus[cle]
        }
        if manquants:
            vecteurs = self.encodeur.encode(list(manquants.values()))
            for cle, vecteur in zip(manquants, vecteurs, strict=True):
                connus[cle] = (json.dumps(vecteur),)
                self.cache.execute(
                    "INSERT OR REPLACE INTO vecteurs VALUES (?, ?)", (cle, connus[cle][0])
                )
            self.cache.commit()
        self.faits += len(textes)
        print(f"  {self.faits}/{self.total}", flush=True)
        return [json.loads(connus[cle][0]) for cle in cles]


def main() -> None:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description="Ingest the MaintiDoc source corpus.")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument(
        "--exclude-photos-file",
        type=Path,
        default=ROOT / "corpus" / "evaluation" / "photo_holdout.txt",
        help="Photos réservées à l'évaluation, une par ligne.",
    )
    parser.add_argument(
        "--si-vide",
        action="store_true",
        help="Ne rien faire si la collection contient déjà des éléments.",
    )
    args = parser.parse_args()
    corpus = args.corpus.resolve()
    moteur = creer_moteur()
    if (
        args.si_vide
        and moteur.client.collection_exists(moteur.collection)
        and moteur.client.count(moteur.collection).count
    ):
        print(f"Index déjà présent : {moteur.version_index}")
        return
    exclues = {
        ligne.strip()
        for ligne in args.exclude_photos_file.read_text("utf-8").splitlines()
        if ligne.strip()
    }
    elements = extract_elements(corpus, RapidOCREngine(), excluded_photos=exclues)
    print(f"{len(elements)} éléments extraits, calcul des vecteurs...", flush=True)
    if not mode_local():
        upload_originals(corpus, moteur.fichiers, excluded_photos=exclues)
    MARQUEUR_INDEX.unlink(missing_ok=True)
    index_elements(
        elements,
        text_encoder=EncodeurReprenable(
            moteur.encodeur_texte, ROOT / "data" / "vecteurs_cache.sqlite3", len(elements)
        ),
        image_encoder=moteur.encodeur_image,
        qdrant_client=moteur.client,
        metadata_store=moteur.metadonnees,
        object_store=moteur.fichiers,
        collection_name=moteur.collection,
        batch_size=16,
    )
    if mode_local():
        MARQUEUR_INDEX.write_text(moteur.version_index, encoding="utf-8")
    print(f"Ingestion terminée : {moteur.version_index}")


if __name__ == "__main__":
    main()
