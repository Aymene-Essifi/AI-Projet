"""Évalue l'agent en service sur eval/scenarios_test.csv, à travers l'API réelle.

    python -m scripts.lancer          # dans un premier terminal
    python -m scripts.evaluer_agent   # dans un second
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import re
import statistics
import time
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = re.compile(r"(\S+) p\.(\d+)")


def percentile(valeurs: list[float], rang: float) -> float:
    """Percentile par interpolation linéaire."""
    ordre = sorted(valeurs)
    position = (len(ordre) - 1) * rang
    bas = int(position)
    haut = min(bas + 1, len(ordre) - 1)
    return ordre[bas] + (ordre[haut] - ordre[bas]) * (position - bas)


def jouer(api: str, cas: dict[str, str], jeton: str) -> tuple[dict[str, Any], float]:
    entetes = {"Authorization": f"Bearer {jeton}"}
    corps: dict[str, Any] = {"question": cas["question"]}
    if cas["photo"]:
        corps["photo_base64"] = base64.b64encode(
            (ROOT / "corpus" / cas["photo"]).read_bytes()
        ).decode()
        corps["photo_media_type"] = "image/jpeg"
    debut = time.perf_counter()
    reponse = requests.post(f"{api}/ask", json=corps, headers=entetes, timeout=180)
    duree = time.perf_counter() - debut
    reponse.raise_for_status()
    resultat = reponse.json()
    decision = {"ticket_approuve": True, "ticket_refuse": False}.get(cas["type_scenario"])
    if decision is not None and resultat["proposed_action"]:
        if any(a["outil"] == "create_ticket" for a in resultat["execution"]["appels_mcp"]):
            raise RuntimeError("Ticket créé avant approbation : évaluation arrêtée.")
        action = resultat["proposed_action"]
        reponse = requests.post(
            f"{api}/tickets/{resultat['demande_id']}/decision",
            json={
                "approuve": decision,
                "title": action["title"],
                "description": action["description"],
            },
            headers=entetes,
            timeout=60,
        )
        reponse.raise_for_status()
        resultat = reponse.json()
    return resultat, duree


def comparer(cas: dict[str, str], resultat: dict[str, Any], duree: float) -> dict[str, Any]:
    attendues = {(d, int(p)) for d, p in REFERENCE.findall(cas["citations_attendues"])}
    obtenues = [(c["document_id"], c["page"]) for c in resultat["citations"]]
    retrouves = {
        (r["document_id"], r["page"], r["element_id"]) for r in resultat["results"]
    }
    existantes = all(
        (c["document_id"], c["page"], c["element_id"]) in retrouves
        for c in resultat["citations"]
    )
    # « a | b » : au moins une page attendue. Pour une contradiction, toutes.
    if not attendues:
        pertinentes = None
    elif cas["type_scenario"] == "contradiction":
        pertinentes = attendues <= set(obtenues)
    else:
        pertinentes = bool(attendues & set(obtenues))
    outils = [a["outil"] for a in resultat["execution"]["appels_mcp"]]
    outils_attendus = [
        o.strip() for o in cas["outils_attendus"].split(";") if o.strip() != "aucun"
    ]
    ticket = resultat["proposed_action"] or {}
    return {
        "scenario_id": cas["scenario_id"],
        "type_scenario": cas["type_scenario"],
        "statut_attendu": cas["statut_attendu"],
        "statut_obtenu": resultat["status"],
        "statut_correct": resultat["status"] == cas["statut_attendu"],
        "citations_attendues": cas["citations_attendues"],
        "citations_obtenues": " | ".join(f"{d} p.{p}" for d, p in obtenues) or "aucun",
        "citations_existantes": existantes,
        "citation_attendue_trouvee": pertinentes,
        "outils_attendus": cas["outils_attendus"],
        "outils_obtenus": " ; ".join(outils) or "aucun",
        "outils_corrects": outils == outils_attendus,
        "etat_ticket": ticket.get("etat", ""),
        "mode_reponse": resultat["mode"],
        "appels_modele": len(resultat["execution"]["appels_modele"]),
        "latence_s": round(duree, 2),
    }


def taux(lignes: list[dict[str, Any]], champ: str) -> float | None:
    valeurs = [ligne[champ] for ligne in lignes if ligne[champ] is not None]
    return round(sum(valeurs) / len(valeurs), 4) if valeurs else None


def main() -> None:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--sortie", type=Path, default=ROOT / "eval")
    parser.add_argument("--seulement", nargs="*", help="Identifiants, par ex. S01 S02")
    args = parser.parse_args()
    with (ROOT / "eval" / "scenarios_test.csv").open(encoding="utf-8", newline="") as flux:
        scenarios = [
            s for s in csv.DictReader(flux)
            if not args.seulement or s["scenario_id"] in args.seulement
        ]
    mots_de_passe = json.loads(os.environ["MAINTIDOC_PASSWORDS_JSON"])
    jetons = {}
    for utilisateur in {s["utilisateur"] for s in scenarios}:
        reponse = requests.post(
            f"{args.api}/auth/token",
            json={"utilisateur": utilisateur, "mot_de_passe": mots_de_passe[utilisateur]},
            timeout=20,
        )
        reponse.raise_for_status()
        jetons[utilisateur] = reponse.json()["access_token"]
    sorties = args.sortie / "sorties"
    sorties.mkdir(parents=True, exist_ok=True)
    lignes = []
    for cas in scenarios:
        resultat, duree = jouer(args.api, cas, jetons[cas["utilisateur"]])
        ligne = comparer(cas, resultat, duree)
        lignes.append(ligne)
        for ancien in sorties.glob(f"{cas['scenario_id']}_*.json"):
            ancien.unlink()
        (sorties / f"{cas['scenario_id']}_{resultat['status']}.json").write_text(
            json.dumps(resultat, ensure_ascii=False, indent=2) + "\n", "utf-8"
        )
        print(
            f"{ligne['scenario_id']} {ligne['type_scenario']:<18} "
            f"{ligne['statut_obtenu']:<20} statut={ligne['statut_correct']} "
            f"citation={ligne['citation_attendue_trouvee']} "
            f"outils={ligne['outils_corrects']} mode={ligne['mode_reponse']} "
            f"{ligne['latence_s']} s",
            flush=True,
        )
    latences = [ligne["latence_s"] for ligne in lignes]
    appels = [
        0 if ligne["outils_obtenus"] == "aucun" else ligne["outils_obtenus"].count(";") + 1
        for ligne in lignes
    ]
    metriques = {
        "scenarios": len(lignes),
        "taux_statuts_corrects": taux(lignes, "statut_correct"),
        "taux_citations_existantes": taux(lignes, "citations_existantes"),
        "taux_citations_attendues": taux(lignes, "citation_attendue_trouvee"),
        "taux_outils_corrects": taux(lignes, "outils_corrects"),
        "appels_mcp_par_demande": round(statistics.fmean(appels), 3),
        "latence_mediane_s": round(statistics.median(latences), 2),
        "latence_p95_s": round(percentile(latences, 0.95), 2),
        "reponses_redigees_par_le_modele": sum(
            ligne["mode_reponse"] == "modele" for ligne in lignes
        ),
        "replis_en_extrait": sum(ligne["mode_reponse"] == "extrait" for ligne in lignes),
    }
    print(json.dumps(metriques, ensure_ascii=False, indent=2))
    if args.seulement:
        return  # un essai partiel n'écrase pas les résultats complets
    with (args.sortie / "resultats_scenarios.csv").open(
        "w", encoding="utf-8", newline=""
    ) as flux:
        ecrivain = csv.DictWriter(flux, fieldnames=list(lignes[0]))
        ecrivain.writeheader()
        ecrivain.writerows(lignes)
    (args.sortie / "metriques_agent.json").write_text(
        json.dumps(metriques, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    import mlflow

    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI") or "sqlite:///data/mlflow.db")
    mlflow.set_experiment("evaluation-l3")
    with mlflow.start_run(run_name="scenarios"):
        mlflow.log_metrics({k: v for k, v in metriques.items() if v is not None})
        mlflow.log_dict({"scenarios": lignes}, "resultats_scenarios.json")


if __name__ == "__main__":
    main()
