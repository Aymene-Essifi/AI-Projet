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
        # Après une décision, seules les étapes postérieures à la reprise sont tracées.
        etapes = [e for e in etat["chronologie"] if e["fin_ns"] >= etat["debut"] * 1e9]
        appels = {
            "outils_mcp": [a["outil"] for a in etat["appels_mcp"]],
            "prompts": [a["prompt"] for a in etat["appels_modele"]],
        }
        self._file.submit(
            self._ecrire, parametres, mesures, etiquettes, etapes, appels
        )

    def _ecrire(
        self, parametres: dict, mesures: dict, etiquettes: dict, etapes: list, appels: dict
    ) -> None:
        try:
            import mlflow

            mlflow.set_tracking_uri(self.uri)
            mlflow.set_experiment(self.experience)
            with mlflow.start_run(run_name=etiquettes["demande_id"][:8]):
                mlflow.log_params(parametres)
                mlflow.log_metrics(mesures)
                mlflow.set_tags(etiquettes)
            if etapes:
                racine = mlflow.start_span_no_context(
                    "demande",
                    attributes={**parametres, **mesures, **etiquettes, **appels},
                    start_time_ns=etapes[0]["debut_ns"],
                )
                for etape in etapes:
                    mlflow.start_span_no_context(
                        etape["etape"], parent_span=racine, start_time_ns=etape["debut_ns"]
                    ).end(end_time_ns=etape["fin_ns"])
                racine.end(end_time_ns=etapes[-1]["fin_ns"])
                mlflow.flush_trace_async_logging()
        except Exception:
            LOGGER.exception("Suivi MLflow indisponible.")

    def terminer(self) -> None:
        self._file.shutdown(wait=True)
