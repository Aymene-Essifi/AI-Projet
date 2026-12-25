"""Convertit un document Markdown en PDF avec Chrome, sans service en ligne.

    python -m scripts.generer_pdf docs/veille/veille_agents.md sortie.pdf --chrome <chrome.exe>
"""

from __future__ import annotations

import argparse
import re
import subprocess
import tempfile
from pathlib import Path

import markdown

STYLE = """
@page { size: A4; margin: 20mm 18mm 18mm;
  @bottom-left { content: "MaintiDoc · Livrable 3 · ESSIFI et BANANI"; font: 8pt 'Segoe UI'; color: #5b6673 }
  @bottom-right { content: counter(page) " / " counter(pages); font: 8pt 'Segoe UI'; color: #5b6673 } }
body { font: 10pt/1.45 'Segoe UI', Arial, sans-serif; color: #1b232c; margin: 0 }
h1 { font-size: 21pt; line-height: 1.2; margin: 0 0 4mm; color: #12395b }
h2 { font-size: 14pt; margin: 7mm 0 2.5mm; color: #12395b; border-bottom: .5pt solid #b9c4cf; padding-bottom: 1mm }
h3 { font-size: 11pt; margin: 4.5mm 0 1.5mm; color: #12395b }
h1, h2, h3 { break-after: avoid }
p { margin: 0 0 2.2mm; orphans: 3; widows: 3 }
ul, ol { margin: 0 0 2.5mm; padding-left: 5.5mm } li { margin-bottom: .8mm }
table { break-inside: avoid; border-collapse: collapse; width: 100%; margin: 2mm 0 4mm; font-size: 8.4pt; line-height: 1.35 }
th { background: #12395b; color: #fff; text-align: left; font-weight: 600 }
th, td { border: .5pt solid #b9c4cf; padding: 1.2mm 1.8mm; vertical-align: top }
tr { break-inside: avoid } thead { display: table-header-group }
code { font: 8.6pt Consolas, monospace; background: #eef2f5; padding: 0 .6mm; overflow-wrap: anywhere }
pre { background: #eef2f5; padding: 2.5mm; font-size: 8pt; white-space: pre-wrap; break-inside: avoid }
pre code { background: none; padding: 0 }
figure { margin: 3mm 0 4mm; break-inside: avoid; text-align: center }
img { max-width: 100%; max-height: 150mm; border: .5pt solid #b9c4cf }
figcaption { font-size: 8.4pt; color: #5b6673; margin-top: 1mm }
blockquote { margin: 2mm 0 3mm; padding: 1.5mm 3mm; background: #f3f6f8; border: .5pt solid #b9c4cf }
blockquote p:last-child { margin: 0 }
.deux { display: grid; grid-template-columns: 1fr 1fr; gap: 5mm; align-items: start }
"""


def convertir(source: Path, sortie: Path, chrome: Path) -> None:
    texte = source.read_text("utf-8")
    corps = markdown.markdown(texte, extensions=["tables", "fenced_code", "md_in_html"])
    # Une image seule dans un paragraphe devient une figure légendée.
    corps = re.sub(
        r'<p><img alt="([^"]*)" src="([^"]*)" ?/?></p>',
        r'<figure><img alt="\1" src="\2"><figcaption>\1</figcaption></figure>',
        corps,
    )
    titre = texte.splitlines()[0].lstrip("# ")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as dossier:
        page = Path(dossier) / "document.html"
        page.write_text(
            f'<!doctype html><html lang="fr"><meta charset="utf-8"><title>{titre}</title>'
            f'<base href="{source.resolve().parent.as_uri()}/"><style>{STYLE}</style>{corps}',
            encoding="utf-8",
        )
        sortie.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                str(chrome), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                f"--user-data-dir={dossier}/profil", f"--print-to-pdf={sortie.resolve()}",
                page.as_uri(),
            ],
            check=True, timeout=90, capture_output=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("sortie", type=Path)
    parser.add_argument("--chrome", type=Path, required=True)
    args = parser.parse_args()
    convertir(args.source, args.sortie, args.chrome)
    print(f"Écrit : {args.sortie}")


if __name__ == "__main__":
    main()
