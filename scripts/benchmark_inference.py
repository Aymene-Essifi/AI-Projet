"""Compare des configurations d'inférence sur les mêmes cas, avec le prompt answer_v1.

    python -m scripts.benchmark_inference --modeles qwen2.5vl:3b qwen3-vl:2b-instruct-q4_K_M

Arrêter l'application avant la mesure : les modèles se partagent la mémoire.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import time
from pathlib import Path

import requests

from src.agent.budgets import charger_budgets
from src.generation.modele import ErreurModele, ModeleLocal
from src.schemas.reponse import ReponseGeneree

ROOT = Path(__file__).resolve().parents[1]
DETAILS = ROOT / "eval" / "benchmark_inference_details.csv"
PRESSION = (
    "Fiche A-202 - Pression de refoulement basse. Voyant : PRESS - orange fixe. "
    "Déclenchement : Pression de refoulement inférieure à 3,5 bar pendant plus de 10 s."
)
FUITE = (
    "Fiche A-203 - Fuite de garniture mécanique. Voyant : DEFAUT - rouge clignotant lent. "
    "Déclenchement : Détecteur de fuite activé sur la garniture."
)
GRAISSE = (
    "Quantités et fréquence. NV-P200 côté accouplement 25 g, côté opposé 20 g. "
    "NV-P300 côté accouplement 40 g, côté opposé 30 g. Fréquence 2 000 h."
)
# Textes repris du corpus. Le modèle reçoit la photo sans l'aide de l'OCR.
CAS = [
    {
        "id": "valeur",
        "question": "À quelle pression se déclenche l'alarme A-202 de la pompe A ?",
        "preuves": [("guide_alarmes_pompe_a", 2, PRESSION), ("guide_alarmes_pompe_a", 2, FUITE)],
        "attendu": ["3,5"], "citation": "E1",
    },
    {
        "id": "tableau",
        "question": "Quelle quantité de graisse côté accouplement pour la pompe NV-P300 ?",
        "preuves": [("procedure_graissage_pompes", 1, GRAISSE)],
        "attendu": ["40"], "citation": "E1",
    },
    {
        "id": "photo",
        "question": "Quel code d'alarme est affiché sur la photo et que signifie-t-il ?",
        "preuves": [("guide_alarmes_pompe_a", 2, PRESSION), ("guide_alarmes_pompe_a", 2, FUITE)],
        "photo": "panneau_pompe_a_A-203.jpg",
        "attendu": ["A-203", "garniture"], "citation": "E2",
    },
    {
        "id": "sans_preuve",
        "question": "Quelle est la marque du convoyeur de l'atelier de lavage ?",
        "preuves": [("procedure_graissage_pompes", 1, GRAISSE)],
        "attendu": None,
    },
]


def evaluer(cas: dict, sortie: ReponseGeneree) -> bool:
    if cas["attendu"] is None:
        return sortie.status != "answered"
    texte = (sortie.answer or "").lower()
    return (
        sortie.status == "answered"
        and all(mot.lower() in texte for mot in cas["attendu"])
        and cas["citation"] in sortie.citation_ids
    )


def mesurer(nom: str, url: str, delai: float) -> list[dict]:
    os.environ["MAINTIDOC_MODEL"] = nom
    modele = ModeleLocal(charger_budgets())
    # Un seul modèle en mémoire ; le chargement est mesuré à part.
    for charge in requests.get(f"{url}/api/ps", timeout=10).json()["models"]:
        requests.post(
            f"{url}/api/generate", json={"model": charge["name"], "keep_alive": 0}, timeout=30
        )
    debut = time.perf_counter()
    requests.post(
        f"{url}/api/generate",
        json={
            "model": nom, "keep_alive": "10m",
            "options": {"num_ctx": modele.limites["contexte_tokens"]},
        },
        timeout=180,
    ).raise_for_status()
    chargement = time.perf_counter() - debut
    lignes = []
    for cas in CAS:
        preuves = [
            {"citation_id": f"E{i}", "document_id": d, "page": p, "text": t}
            for i, (d, p, t) in enumerate(cas["preuves"], start=1)
        ]
        photo = cas.get("photo")
        debut = time.perf_counter()
        try:
            sortie = modele.generer(
                "answer_v1",
                {
                    "question": cas["question"],
                    "evidence": json.dumps(preuves, ensure_ascii=False),
                    "image_summary": (
                        "Jointe." if photo
                        else "Sans objet : la question se traite avec les preuves seules."
                    ),
                },
                ReponseGeneree,
                delai_s=delai,
                schema=ReponseGeneree.schema_contraint([p["citation_id"] for p in preuves]),
                image=(ROOT / "corpus" / "photos" / photo).read_bytes() if photo else None,
            )
            correct, obtenu = evaluer(cas, sortie), sortie.model_dump_json()
        except ErreurModele as exc:
            correct, obtenu = False, type(exc).__name__
        duree = time.perf_counter() - debut
        memoire = next(
            (m["size"] for m in requests.get(f"{url}/api/ps", timeout=10).json()["models"]
             if m["name"] == nom), 0,
        )
        lignes.append({
            "modele": nom, "cas": cas["id"], "correct": correct, "duree_s": round(duree, 1),
            "chargement_s": round(chargement, 1), "memoire_go": round(memoire / 1e9, 2),
            "sortie": obtenu,
        })
        print(nom, cas["id"], correct, f"{duree:.1f} s", obtenu[:300], flush=True)
    return lignes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modeles", nargs="+", default=["qwen3-vl:2b-instruct-q4_K_M", "qwen2.5vl:3b"])
    parser.add_argument("--delai", type=float, default=90)
    args = parser.parse_args()
    url = os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434"
    anciennes = []
    if DETAILS.is_file():
        with DETAILS.open(encoding="utf-8", newline="") as flux:
            anciennes = [l for l in csv.DictReader(flux) if l["modele"] not in args.modeles]
    lignes = [ligne for nom in args.modeles for ligne in mesurer(nom, url, args.delai)]
    with DETAILS.open("w", encoding="utf-8", newline="") as flux:
        ecrivain = csv.DictWriter(flux, fieldnames=list(lignes[0]))
        ecrivain.writeheader()
        ecrivain.writerows([*anciennes, *lignes])
    for nom in args.modeles:
        siennes = [l for l in lignes if l["modele"] == nom]
        print(
            f"{nom} : {sum(l['correct'] for l in siennes)}/{len(siennes)} corrects, "
            f"médiane {statistics.median(l['duree_s'] for l in siennes)} s, "
            f"{siennes[-1]['memoire_go']} Go"
        )


if __name__ == "__main__":
    main()
