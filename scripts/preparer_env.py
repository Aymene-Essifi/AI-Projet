"""Crée un fichier .env local avec des secrets aléatoires (jamais écrasé)."""

from __future__ import annotations

import json
import secrets
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    cible = ROOT / ".env"
    if cible.exists():
        raise SystemExit(".env existe déjà : aucune modification.")
    comptes = yaml.safe_load(
        (ROOT / "config" / "utilisateurs.yaml").read_text("utf-8")
    )["utilisateurs"]
    postgres, minio = secrets.token_hex(16), secrets.token_hex(16)
    valeurs = {
        "APP_AUTH_SECRET": secrets.token_hex(32),
        "POSTGRES_PASSWORD": postgres,
        "POSTGRES_URL": f"postgresql://maintidoc:{postgres}@localhost:5432/maintidoc",
        "MINIO_ACCESS_KEY": "maintidoc",
        "MINIO_SECRET_KEY": minio,
        "MINIO_ROOT_USER": "maintidoc",
        "MINIO_ROOT_PASSWORD": minio,
        "MAINTIDOC_PASSWORDS_JSON": json.dumps(
            {c["utilisateur"]: secrets.token_urlsafe(12) for c in comptes}
        ),
    }
    lignes = []
    for ligne in (ROOT / ".env.example").read_text("utf-8").splitlines():
        nom = ligne.split("=", 1)[0]
        lignes.append(f"{nom}={valeurs[nom]}" if nom in valeurs else ligne)
    cible.write_text("\n".join(lignes) + "\n", "utf-8")
    print(".env créé. Les comptes sont dans MAINTIDOC_PASSWORDS_JSON.")


if __name__ == "__main__":
    main()
