from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the L1 inventory from the supplied manifest.")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument("--reviewer", default="À confirmer par l'équipe")
    args = parser.parse_args()
    corpus = args.corpus
    documents = json.loads((corpus / "manifest" / "documents.json").read_text(encoding="utf-8"))
    elements = [
        json.loads(line)
        for line in (corpus / "manifest" / "elements.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    figures: dict[str, set[str]] = defaultdict(set)
    for element in elements:
        if element.get("image"):
            figures[element["document_id"]].add(f"{element['image']} p.{element['page']}")

    fields = [
        "document_id",
        "fichier",
        "titre",
        "famille_equipement",
        "equipement_id",
        "type_document",
        "version",
        "nb_pages",
        "langue",
        "format",
        "elements_visuels",
        "provenance",
        "licence",
        "genere_par_ia",
        "outil_ia",
        "verifie_par",
        "corrections",
        "groupe_acces",
        "usage_test",
        "remarques",
    ]
    output = corpus / "inventaire.csv"
    with output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for document in documents:
            doc_id = document["document_id"]
            writer.writerow(
                {
                    "document_id": doc_id,
                    "fichier": document["file"],
                    "titre": document["title"],
                    "famille_equipement": document["famille"],
                    "equipement_id": ";".join(document.get("equipment_types", [])),
                    "type_document": document["doc_type"],
                    "version": document["version"],
                    "nb_pages": document["n_pages"],
                    "langue": "fr",
                    "format": "pdf_scanne" if document["scanned"] else "pdf_texte",
                    "elements_visuels": "; ".join(sorted(figures.get(doc_id, set()))) or "aucun",
                    "provenance": "Jeu synthétique MaintiDoc remis avec le projet; manifest source",
                    "licence": (
                        "Synthétique; autorisation de publication confirmée par l'équipe; "
                        "licence d'origine non fournie"
                    ),
                    "genere_par_ia": "oui",
                    "outil_ia": "Jeu fourni; prompt d'origine non livré (voir prompts_corpus.md)",
                    "verifie_par": args.reviewer,
                    "corrections": "Contrôle automatisé de cohérence réalisé; validation humaine à consigner",
                    "groupe_acces": ";".join(document["access_groups"]),
                    "usage_test": (
                        "injection" if document["contains_injection"] else
                        "contradictoire" if document["planted_contradiction"] else
                        "normal"
                    ),
                    "remarques": (
                        f"Contradiction volontaire {document['planted_contradiction']}"
                        if document["planted_contradiction"] else
                        "Contient une injection à traiter comme donnée"
                        if document["contains_injection"] else ""
                    ),
                }
            )
    if len(documents) != 35:
        raise ValueError(f"Expected 35 source documents, got {len(documents)}.")
    print(f"Inventaire créé : {output} ({len(documents)} documents).")


if __name__ == "__main__":
    main()
