from __future__ import annotations

from typing import Any, TypedDict

from src.agent.analyse import Analyse


class EtatAgent(TypedDict, total=False):
    """État partagé entre les étapes du graphe."""

    demande_id: str
    question: str
    photo: bytes | None
    utilisateur: str
    groupes: list[str]
    mode_recherche: str
    debut: float
    # Compteurs de budget : chaque appel est conservé, réussi ou non.
    appels_mcp: list[dict[str, Any]]
    appels_modele: list[dict[str, Any]]
    etapes: list[str]
    # Début et fin de chaque étape, pour les traces MLflow.
    chronologie: list[dict[str, Any]]
    analyse: Analyse
    texte_photo: str
    sources: list[dict[str, Any]]
    # Passages lus seulement pour vérifier les valeurs affichées.
    controle: list[dict[str, Any]]
    historique: list[dict[str, Any]]
    tickets_ouverts: list[dict[str, Any]]
    observations: list[str]
    incertitudes: list[str]
    erreurs: list[str]
    brouillon: dict[str, str] | None
    validations: int
    approuve: bool
    reponse: dict[str, Any]
    duree_s: float
