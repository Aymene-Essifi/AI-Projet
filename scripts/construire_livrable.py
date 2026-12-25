"""Construit le ZIP du livrable 3 avec les noms exacts demandés.

python -m scripts.construire_livrable --video https://...
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
DEPOT = "https://github.com/Aymene-Essifi/AI-VIsuelle-"
TAG = "v0.3-L3"
CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe"
VIDEO_ABSENTE = "LIEN DE LA VIDEO A COMPLETER"


def readme_autonome() -> str:
    """README commité, avec des liens absolus : les images ne sont pas dans le ZIP."""
    texte = subprocess.run(
        ["git", "show", "HEAD:README.md"], cwd=RACINE, capture_output=True, check=True
    ).stdout.decode("utf-8")
    brut = DEPOT.replace("github.com", "raw.githubusercontent.com")
    texte = re.sub(r"(!\[[^\]]*\]\()(?!https?:)", rf"\1{brut}/{TAG}/", texte)
    return re.sub(r"((?<!!)\[[^\]]*\]\()(?!https?:|#)", rf"\1{DEPOT}/blob/{TAG}/", texte)


def main() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--equipe", default="BANANI-ESSIFI")
    analyseur.add_argument("--video", default=VIDEO_ABSENTE)
    analyseur.add_argument("--chrome", default=CHROME)
    options = analyseur.parse_args()

    nom = f"L3_MaintiDoc_{options.equipe}"
    sortie = RACINE / "livrables"
    pdfs = {
        "Rapport": RACINE / "docs/rapport/rapport_l3.md",
        "Veille": RACINE / "docs/veille/veille_agents.md",
    }
    evaluation = RACINE / "eval"
    resultats = [
        evaluation / "scenarios_test.csv",
        evaluation / "resultats_scenarios.csv",
        evaluation / "benchmark_outils.csv",
        RACINE / "docs/veille/sources_veille.csv",
    ]
    with zipfile.ZipFile(sortie / f"{nom}.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for suffixe, source in pdfs.items():
            pdf = sortie / f"{nom}_{suffixe}.pdf"
            subprocess.run(
                [sys.executable, "-m", "scripts.generer_pdf", str(source), str(pdf),
                 "--chrome", options.chrome],
                cwd=RACINE, check=True,
            )
            archive.write(pdf, f"{nom}/{pdf.name}")
        archive.writestr(f"{nom}/{nom}_Liens.txt", f"{DEPOT}\n{TAG}\n{options.video}\n")
        archive.writestr(f"{nom}/README.md", readme_autonome())
        for fichier in resultats:
            archive.write(fichier, f"{nom}/{nom}_Resultats/{fichier.name}")
        for dossier, motif in (("sorties", "*.json"), ("captures", "*.png")):
            for fichier in sorted((evaluation / dossier).glob(motif)):
                archive.write(fichier, f"{nom}/{nom}_Resultats/{dossier}/{fichier.name}")
    print(f"Écrit : {sortie / (nom + '.zip')}")
    if options.video == VIDEO_ABSENTE:
        print("Attention : le lien de la vidéo reste à compléter (--video).")
    if "À compléter par l'équipe" in pdfs["Rapport"].read_text(encoding="utf-8"):
        print("Attention : la répartition du travail reste à compléter dans le rapport.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
