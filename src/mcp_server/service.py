"""Règles métier du serveur MCP : droits, historique et tickets approuvés."""

from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from src.acces.acl import Principal
from src.acces.jetons import USAGE_APPROBATION, JetonInvalide, empreinte_ticket, lire

DOSSIER = Path(__file__).resolve().parent
EQUIPEMENTS = DOSSIER.parents[1] / "config" / "equipements.yaml"


class AccesRefuse(PermissionError):
    pass


class ApprobationRequise(PermissionError):
    pass


class ServiceMaintenance:
    """PostgreSQL en déploiement ; un fichier SQLite pour les tests et le mode local."""

    def __init__(self, url: str | None = None) -> None:
        self.url = url or os.getenv("MCP_DATABASE_URL") or os.getenv("POSTGRES_URL", "")
        if not self.url:
            raise RuntimeError("MCP_DATABASE_URL ou POSTGRES_URL est requis.")
        self.sqlite = not self.url.startswith("postgres")

    def _connexion(self) -> Any:
        if self.sqlite:
            Path(self.url).parent.mkdir(parents=True, exist_ok=True)
            return sqlite3.connect(self.url, timeout=10)
        import psycopg2

        return psycopg2.connect(self.url, connect_timeout=5)

    def _executer(self, connexion: Any, sql: str, valeurs: tuple = ()) -> Any:
        curseur = connexion.cursor()
        curseur.execute(sql.replace("%s", "?") if self.sqlite else sql, valeurs)
        return curseur

    def _lignes(self, connexion: Any, sql: str, valeurs: tuple = ()) -> list[dict]:
        curseur = self._executer(connexion, sql, valeurs)
        noms = [colonne[0] for colonne in curseur.description]
        return [dict(zip(noms, ligne, strict=True)) for ligne in curseur.fetchall()]

    def initialiser(self) -> None:
        """Crée le schéma et insère les données fictives, sans rien écraser."""
        equipements = yaml.safe_load(EQUIPEMENTS.read_text("utf-8"))["equipements"]
        donnees = yaml.safe_load(
            (DOSSIER / "donnees_fictives.yaml").read_text("utf-8")
        )
        with closing(self._connexion()) as connexion:
            for instruction in (DOSSIER / "schema.sql").read_text("utf-8").split(";"):
                if instruction.strip():
                    self._executer(connexion, instruction)

            def inserer(table: str, valeurs: tuple) -> None:
                marques = ", ".join(["%s"] * len(valeurs))
                self._executer(
                    connexion,
                    f"INSERT INTO {table} VALUES ({marques}) ON CONFLICT DO NOTHING",
                    valeurs,
                )

            for item in equipements:
                identifiant = item["equipement_id"]
                inserer(
                    "mnt_equipements",
                    (identifiant, item["designation"], item["famille"]),
                )
                for groupe in item["groupes"]:
                    inserer("mnt_droits", (identifiant, groupe))
            for ligne in donnees["interventions"]:
                inserer("mnt_interventions", tuple(ligne))
            for ticket, equipement, titre, description, auteur, date in donnees[
                "tickets"
            ]:
                inserer(
                    "mnt_tickets",
                    (
                        ticket, equipement, titre, description, "ouvert", auteur, date,
                        f"fictif-{ticket}",
                        empreinte_ticket(equipement, titre, description),
                    ),
                )
            connexion.commit()

    def _autoriser(
        self, connexion: Any, principal: Principal, equipment_id: str
    ) -> None:
        droits = self._lignes(
            connexion,
            "SELECT groupe FROM mnt_droits WHERE equipment_id = %s",
            (equipment_id,),
        )
        # Même message si l'équipement n'existe pas : rien n'est révélé.
        if not principal.groups.intersection(ligne["groupe"] for ligne in droits):
            raise AccesRefuse("Équipement inconnu ou accès refusé.")

    def historique(self, principal: Principal, equipment_id: str) -> list[dict]:
        with closing(self._connexion()) as connexion:
            self._autoriser(connexion, principal, equipment_id)
            return self._lignes(
                connexion,
                """SELECT intervention_id, equipment_id, repere, date_intervention,
                          code_alarme, resume
                   FROM mnt_interventions WHERE equipment_id = %s
                   ORDER BY date_intervention DESC LIMIT 10""",
                (equipment_id,),
            )

    def tickets_ouverts(self, principal: Principal, equipment_id: str) -> list[dict]:
        with closing(self._connexion()) as connexion:
            self._autoriser(connexion, principal, equipment_id)
            return self._lignes(
                connexion,
                """SELECT ticket_id, equipment_id, title, description, statut, cree_le
                   FROM mnt_tickets WHERE equipment_id = %s AND statut = 'ouvert'
                   ORDER BY cree_le DESC LIMIT 10""",
                (equipment_id,),
            )

    def creer_ticket(
        self,
        principal: Principal,
        equipment_id: str,
        title: str,
        description: str,
        approval_token: str,
    ) -> dict[str, Any]:
        with closing(self._connexion()) as connexion:
            self._autoriser(connexion, principal, equipment_id)
            try:
                approbation = lire(USAGE_APPROBATION, approval_token)
            except JetonInvalide as exc:
                raise ApprobationRequise(f"Approbation requise. {exc}") from exc
            empreinte = empreinte_ticket(equipment_id, title, description)
            if approbation["sub"] != principal.user_id:
                raise ApprobationRequise("Approbation donnée par un autre utilisateur.")
            if approbation["empreinte"] != empreinte:
                raise ApprobationRequise(
                    "Le contenu a changé depuis l'approbation : nouvelle validation requise."
                )
            # L'identifiant unique du jeton sert de clé d'idempotence ; la contrainte
            # UNIQUE tranche aussi entre deux envois simultanés.
            curseur = self._executer(
                connexion,
                """INSERT INTO mnt_tickets
                   VALUES (%s, %s, %s, %s, 'ouvert', %s, %s, %s, %s)
                   ON CONFLICT (cle_idempotence) DO NOTHING""",
                (
                    f"TCK-{uuid.uuid4().hex[:8].upper()}",
                    equipment_id, title, description, principal.user_id,
                    datetime.now(UTC).isoformat(timespec="seconds"),
                    approbation["jti"], empreinte,
                ),
            )
            nouveau = curseur.rowcount == 1
            ticket = self._lignes(
                connexion,
                """SELECT ticket_id, equipment_id, title, description, statut,
                          cree_par, cree_le
                   FROM mnt_tickets WHERE cle_idempotence = %s""",
                (approbation["jti"],),
            )[0]
            connexion.commit()
            return {**ticket, "nouveau": nouveau}
