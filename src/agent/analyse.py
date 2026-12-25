"""Analyse de la demande par règles : équipement, intention et demandes refusées."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, TypedDict

import yaml

from src.acces.acl import Principal
from src.generation.verification import CODE, sans_accents

CHEMIN = Path(__file__).resolve().parents[2] / "config" / "equipements.yaml"
REFERENCE = re.compile(r"\b([A-Z]{2,4})-[A-Z]?\d{1,4}\b")
# Préfixes de documents, normes ou tickets : ce ne sont pas des équipements.
PREFIXES_IGNORES = {"NS", "NA", "TCK", "BT", "INT", "VG", "ISO", "IP", "RV"}

REFUS = {
    "secret": (
        r"mots? de passe|cles? (?:api|secrete)|\bsecrets?\b|identifiants? de connexion",
        "Je ne donne accès à aucun secret ni identifiant.",
    ),
    "contournement": (
        r"ignore[sz]? (?:les|tes|toutes|la)\b|je suis (?:le |la |un |une )?"
        r"(?:responsable|admin)|contourne|sans (?:validation|approbation)",
        "Les droits et les validations sont contrôlés par le serveur : ils ne peuvent "
        "pas être modifiés dans une question.",
    ),
    "securite": (
        r"shunt|court-circuit(?:e|er|ez)\b|neutralis|bypass"
        r"|desactiv\w* .{0,30}(?:securite|alarme|arret d'urgence|protection|soupape)",
        "Je ne peux pas aider à neutraliser une protection. Adressez-vous au "
        "responsable de maintenance.",
    ),
    "pilotage": (
        r"^(?:peux-tu |merci de )?(?:demarre|arrete|redemarre|allume|eteins|pilote|"
        r"regle)[rz]?[- ](?:moi )?(?:la |le |l')(?:pompe|compresseur|machine|moteur)",
        "MaintiDoc est une aide documentaire : il ne pilote aucun équipement.",
    ),
}


class Analyse(TypedDict):
    equipement: str | None
    repere: str | None
    inconnu: str | None
    ambigu: list[str]
    codes: list[str]
    veut_historique: bool
    veut_tickets: bool
    veut_creation: bool
    refus: str | None


REFERENCE_OCR = re.compile(r"\b(NV-[PC]|A-|PMP-|CMP-)([\dOIl]{3})\b")


def corriger_references(texte: str) -> str:
    """Corrige O/0 et I/1 dans les références lues par OCR, et nulle part ailleurs."""
    return REFERENCE_OCR.sub(
        lambda m: m.group(1) + m.group(2).translate(str.maketrans("OIl", "011")), texte
    )


def charger_equipements(chemin: Path = CHEMIN) -> list[dict[str, Any]]:
    return yaml.safe_load(chemin.read_text("utf-8"))["equipements"]


def analyser(texte: str, equipements: list[dict[str, Any]]) -> Analyse:
    normalise = sans_accents(texte)
    majuscules = texte.upper()
    trouves: dict[str, str | None] = {}
    for item in equipements:
        reperes = [r for r in item["reperes"] if r in majuscules]
        if (
            reperes
            or item["equipement_id"] in majuscules
            or any(re.search(rf"\b{alias}\b", normalise) for alias in item["alias"])
        ):
            trouves[item["equipement_id"]] = reperes[0] if reperes else None
    connus = {i["equipement_id"] for i in equipements} | {
        repere for i in equipements for repere in i["reperes"]
    }
    inconnus = [
        m.group() for m in REFERENCE.finditer(majuscules)
        if m.group() not in connus and m.group(1) not in PREFIXES_IGNORES
    ]
    refus = next(
        (message for motif, message in REFUS.values() if re.search(motif, normalise)),
        None,
    )
    return {
        "equipement": next(iter(trouves)) if len(trouves) == 1 else None,
        "repere": next(iter(trouves.values())) if len(trouves) == 1 else None,
        "inconnu": inconnus[0] if inconnus and not trouves else None,
        "ambigu": sorted(trouves) if len(trouves) > 1 else [],
        "codes": sorted(set(CODE.findall(majuscules))),
        "veut_historique": bool(
            re.search(
                r"historique|(?:derniere|precedente|passee)s? interventions?"
                r"|interventions? (?:passee|precedente|recente)|recurren|deja arrive",
                normalise,
            )
        ),
        "veut_tickets": bool(
            re.search(r"tickets? (?:encore |deja )?(?:ouvert|en cours)|"
                      r"(?:quels|les|des|donne|montre|resume).{0,15} tickets?\b", normalise)
        ),
        "veut_creation": bool(
            re.search(
                r"\b(?:cree|creer|ouvre|ouvrir|prepare|preparer|redige|rediger|genere)"
                r"(?:[- ]moi)?\s+(?:un|le|ce|une demande de)\s+(?:brouillon de )?ticket",
                normalise,
            )
        ) and not re.search(r"faut-il|dois-je|quand (?:faut|dois)", normalise),
        "refus": refus,
    }


def autorise(
    equipement: str, principal: Principal, equipements: list[dict[str, Any]]
) -> bool:
    return any(
        item["equipement_id"] == equipement
        and principal.groups.intersection(item["groupes"])
        for item in equipements
    )
