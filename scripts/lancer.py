"""Lance MaintiDoc sans Docker (MCP, API, Streamlit) : python -m scripts.lancer

Mode léger pour une machine sans GPU et avec peu de mémoire : index Qdrant embarqué,
données de maintenance dans SQLite et modèles servis par Ollama.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

from src.recherche.moteur import MARQUEUR_INDEX

ROOT = Path(__file__).resolve().parents[1]
JOURNAUX = ROOT / "data" / "journaux"
SERVICES = {
    "mcp": ["src.mcp_server.server"],
    "api": ["uvicorn", "src.interface.api:app", "--host", "127.0.0.1", "--port", "8000"],
    "streamlit": [
        "streamlit", "run", "src/interface/streamlit_app.py",
        "--server.address=127.0.0.1", "--server.port=8501", "--server.headless=true",
    ],
}


def environnement() -> dict[str, str]:
    load_dotenv(ROOT / ".env")
    return {
        **os.environ,
        "MAINTIDOC_MODE": "local",
        "TEXT_ENCODER": "ollama",
        "MCP_DATABASE_URL": str(ROOT / "data" / "maintenance.sqlite3"),
        "MLFLOW_TRACKING_URI": "sqlite:///data/mlflow.db",
        "HF_HUB_OFFLINE": os.getenv("HF_HUB_OFFLINE", "1"),
        "PYTHONIOENCODING": "utf-8",
    }


def main() -> None:
    env = environnement()
    if not MARQUEUR_INDEX.is_file():
        # Premier lancement : téléchargement des encodeurs autorisé, puis indexation.
        subprocess.run(
            [sys.executable, "-m", "scripts.ingest"],
            cwd=ROOT, env={**env, "HF_HUB_OFFLINE": "0"}, check=True,
        )
    JOURNAUX.mkdir(parents=True, exist_ok=True)
    processus = {}
    try:
        for nom, arguments in SERVICES.items():
            journal = (JOURNAUX / f"{nom}.log").open("w", encoding="utf-8")
            processus[nom] = subprocess.Popen(
                [sys.executable, "-m", *arguments],
                cwd=ROOT, env=env, stdout=journal, stderr=subprocess.STDOUT,
            )
        print("Chargement de l'assistant...", flush=True)
        pret = False
        while True:
            for nom, service in processus.items():
                if service.poll() is not None:
                    raise SystemExit(f"{nom} s'est arrêté : voir data/journaux/{nom}.log")
            if not pret:
                try:
                    with urllib.request.urlopen(
                        "http://127.0.0.1:8000/health", timeout=3
                    ) as reponse:
                        pret = json.load(reponse)["agent"] == "pret"
                except OSError:
                    pass
                if pret:
                    print("MaintiDoc est prêt : http://localhost:8501", flush=True)
            time.sleep(2)
    except KeyboardInterrupt:
        print("Arrêt de MaintiDoc.")
    finally:
        for service in processus.values():
            service.terminate()


if __name__ == "__main__":
    main()
