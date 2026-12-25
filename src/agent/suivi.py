"""Traçabilité MLflow : versions, compteurs et durées, sans aucun contenu brut."""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

LOGGER = logging.getLogger("maintidoc.suivi")


class SuiviMLflow:
    def __init__(self, versions: dict[str, str], *, experience: str = "agent-l3") -> None:
        self.versions = versions
        self.experience = experience
        self.uri = os.getenv("MLFLOW_TRACKING_URI") or "sqlite:///data/mlflow.db"
        self._file = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mlflow")

    def enregistrer(self, etat: dict[str, Any], **etiquettes: str) -> None:
        """Écriture en arrière-plan : le suivi ne ralentit ni ne bloque une réponse."""
        reponse = etat["reponse"]
        parametres = {
            **self.versions,
            "mode_reponse": reponse["mode"],
            "statut": reponse["status"],
            "etapes": " > ".join(etat["etapes"])[:500],
            "avec_photo": str("Texte lu" in " ".join(etat["observations"])),
        }
        mesures = {
            "duree_s": etat["duree_s"],
            "appels_modele": len(etat["appels_modele"]),
            "appels_mcp": len(etat["appels_mcp"]),
            "citations": len(reponse["citations"]),
            "erreurs": len(etat["erreurs"]),
        }
        etiquettes = {"demande_id": etat["demande_id"], **etiquettes}
        self._file.submit(self._ecrire, parametres, mesures, etiquettes)

    def _ecrire(self, parametres: dict, mesures: dict, etiquettes: dict) -> None:
        try:
            import mlflow

            mlflow.set_tracking_uri(self.uri)
            mlflow.set_experiment(self.experience)
            with mlflow.start_run(run_name=etiquettes["demande_id"][:8]):
                mlflow.log_params(parametres)
                mlflow.log_metrics(mesures)
                mlflow.set_tags(etiquettes)
        except Exception:
            LOGGER.exception("Suivi MLflow indisponible.")

    def terminer(self) -> None:
        self._file.shutdown(wait=True)
