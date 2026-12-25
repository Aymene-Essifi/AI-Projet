"""Exporte le graphe produit par LangGraph : python -m scripts.dessiner_graphe

Écrit docs/diagrammes/graphe_agent.mmd et, avec --mermaid et --chrome, l'image PNG.
Le rendu est local : LangGraph passerait sinon par le service en ligne mermaid.ink.
"""

from __future__ import annotations

import argparse
import html
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

from src.agent.graphe import AgentMaintiDoc

SORTIE = Path(__file__).resolve().parents[1] / "docs" / "diagrammes"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mermaid", type=Path, help="Fichier mermaid.min.js local")
    parser.add_argument("--chrome", type=Path, help="Exécutable Chrome")
    args = parser.parse_args()
    # Le dessin ne lance aucune étape : les services ne sont pas nécessaires.
    source = AgentMaintiDoc(None, None, None, lambda _: "").graphe.get_graph().draw_mermaid()
    SORTIE.mkdir(parents=True, exist_ok=True)
    (SORTIE / "graphe_agent.mmd").write_text(source, encoding="utf-8")
    if not (args.mermaid and args.chrome):
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as dossier:
        page = Path(dossier) / "graphe.html"
        page.write_text(
            "<!doctype html><meta charset=utf-8><style>body{margin:16px;background:#fff}"
            ".mermaid svg{height:1500px!important;max-width:none!important;width:auto}</style>"
            f"<pre class=mermaid>{html.escape(source)}</pre>"
            f'<script src="{args.mermaid.resolve().as_uri()}"></script>'
            "<script>mermaid.initialize({startOnLoad:true})</script>",
            encoding="utf-8",
        )
        subprocess.run(
            [
                str(args.chrome), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                f"--user-data-dir={dossier}/profil", "--window-size=1100,1540",
                "--virtual-time-budget=8000",
                f"--screenshot={SORTIE / 'graphe_agent.png'}", page.as_uri(),
            ],
            check=True, timeout=90,
        )
    # Retire le blanc autour du dessin.
    with Image.open(SORTIE / "graphe_agent.png") as image:
        dessin = image.convert("RGB")
    cadre = ImageChops.difference(dessin, Image.new("RGB", dessin.size, "white")).getbbox()
    ImageOps.expand(dessin.crop(cadre), 16, "white").save(SORTIE / "graphe_agent.png")


if __name__ == "__main__":
    main()
