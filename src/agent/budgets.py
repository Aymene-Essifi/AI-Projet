"""Limites par demande, lues dans config/budgets.yaml et appliquées par le code."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import yaml

CHEMIN = Path(__file__).resolve().parents[2] / "config" / "budgets.yaml"


class BudgetDepasse(RuntimeError):
    pass


def charger_budgets(chemin: Path = CHEMIN) -> dict[str, Any]:
    budgets = yaml.safe_load(chemin.read_text("utf-8"))
    if os.getenv("BUDGET_DUREE_MAX_S"):
        budgets["duree_max_s"] = float(os.environ["BUDGET_DUREE_MAX_S"])
    for nom in ("appels_mcp_max", "appels_modele_max", "duree_max_s"):
        if not budgets.get(nom, 0) > 0:
            raise ValueError(f"Budget invalide : {nom}.")
    return budgets


def temps_restant(etat: dict[str, Any], budgets: dict[str, Any]) -> float:
    return budgets["duree_max_s"] - (time.time() - etat["debut"])


def verifier_appel_mcp(etat: dict[str, Any], budgets: dict[str, Any]) -> None:
    if len(etat["appels_mcp"]) >= budgets["appels_mcp_max"]:
        raise BudgetDepasse("Nombre maximal d'appels MCP atteint.")
    if temps_restant(etat, budgets) <= 0:
        raise BudgetDepasse("Temps de traitement épuisé.")


def verifier_appel_modele(etat: dict[str, Any], budgets: dict[str, Any]) -> None:
    if len(etat["appels_modele"]) >= budgets["appels_modele_max"]:
        raise BudgetDepasse("Nombre maximal d'appels au modèle atteint.")
    if temps_restant(etat, budgets) <= 1:
        raise BudgetDepasse("Temps de traitement épuisé.")
