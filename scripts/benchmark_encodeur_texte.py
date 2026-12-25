"""Mesure l'encodeur texte actif sur les 20 questions du livrable 2.

    python -m scripts.benchmark_encodeur_texte   # application arrêtée en mode local
"""

from __future__ import annotations

import json
import os
import statistics
import time
from pathlib import Path

from dotenv import load_dotenv

from scripts.evaluate_l2 import USER_MAP, _metrics, _reference_key
from src.acces.acl import Principal, UserDirectory
from src.recherche.moteur import creer_moteur

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    load_dotenv(ROOT / ".env")
    moteur = creer_moteur()
    annuaire = UserDirectory(ROOT / "config" / "utilisateurs.yaml")
    cas = [
        json.loads(ligne)
        for ligne in (ROOT / "corpus" / "evaluation" / "evaluation_20.jsonl")
        .read_text("utf-8").splitlines()
        if ligne.strip()
    ]
    moteur.encodeur_texte.encode(["préchauffage"])
    mesures: dict[str, list[tuple[float, float]]] = {"text_only": [], "multimodal": []}
    durees = []
    for item in cas:
        utilisateur = USER_MAP[item["user_id"]]
        principal = Principal(utilisateur, annuaire.groups_for(utilisateur))
        photo = (ROOT / "corpus" / item["image"]).read_bytes() if item.get("image") else None
        attendues = {_reference_key(r) for r in item["expected_references"]}
        for mode in mesures:
            debut = time.perf_counter()
            trouves = moteur.recherche.search(
                item["question"], principal, photo=photo, limit=10, mode=mode
            )
            if mode == "text_only":
                durees.append(time.perf_counter() - debut)
            rappel, rang = _metrics(attendues, trouves)
            if rappel is not None:
                mesures[mode].append((rappel, rang))
    resultat = {
        "encodeur": os.getenv("TEXT_ENCODER", "bge-m3"),
        "index": moteur.version_index,
        "duree_recherche_texte_mediane_s": round(statistics.median(durees), 3),
        **{
            mode: {
                "questions": len(valeurs),
                "recall_at_5": round(statistics.fmean(v[0] for v in valeurs), 4),
                "mrr_at_10": round(statistics.fmean(v[1] for v in valeurs), 4),
            }
            for mode, valeurs in mesures.items()
        },
    }
    sortie = ROOT / "eval" / f"benchmark_encodeur_{resultat['encodeur']}.json"
    sortie.write_text(json.dumps(resultat, indent=2) + "\n", "utf-8")
    print(json.dumps(resultat, indent=2))


if __name__ == "__main__":
    main()
