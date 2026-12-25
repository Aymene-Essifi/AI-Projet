"""Indexe le corpus. Exemple : python -m scripts.ingest --exclude-photos-file ..."""

from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from src.indexation.storage import upload_originals
from src.ingestion.extraction import extract_elements, index_elements
from src.ingestion.ocr import RapidOCREngine
from src.recherche.moteur import creer_moteur, mode_local

ROOT = Path(__file__).resolve().parents[1]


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
    index_elements(
        elements,
        text_encoder=moteur.encodeur_texte,
        image_encoder=moteur.encodeur_image,
        qdrant_client=moteur.client,
        metadata_store=moteur.metadonnees,
        object_store=moteur.fichiers,
        collection_name=moteur.collection,
        batch_size=16,
    )
    print(f"Ingestion terminée : {moteur.version_index}")


if __name__ == "__main__":
    main()
