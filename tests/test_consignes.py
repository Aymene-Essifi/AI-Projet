"""Consignes de sécurité du corpus : citées en entier, sans passer par le modèle."""

from __future__ import annotations

import unittest

import pymupdf

from src.generation.verification import consigne, retirer_consignes, sans_entete
from src.ingestion.extraction import _chunks
from src.recherche.multimodale import assembler
from tests.test_agent import SOUS_TRAITANT, AgentTestCase, Modele, Recherche, redige, source


def morceaux(document: str) -> list[str]:
    with pymupdf.open(f"corpus/pdf/{document}.pdf") as pdf:
        return _chunks(pdf[0].get_text().strip())


class PageComplete(Recherche):
    def texte_de_la_page(self, _: object, document_id: str, __: int) -> str:
        return assembler(morceaux(document_id))


class ConsignesTests(AgentTestCase):
    def demander(self, document: str, question: str) -> tuple[dict, Modele]:
        extrait = source(
            document, 1, morceaux(document)[-1],
            equipment_id=None, access_groups=["grp_soustraitants"],
        )
        modele = Modele(redige("Identifier la cause, puis redémarrer.", "E1"))
        agent = self.agent(extrait, modele=modele)
        agent.recherche = PageComplete(extrait)
        return agent.demander(question, SOUS_TRAITANT)["reponse"], modele

    def test_redemarrage_donne_toutes_les_conditions(self) -> None:
        reponse, modele = self.demander(
            "redemarrage_arret_urgence",
            "Comment redémarrer un équipement après un arrêt d'urgence ?",
        )
        for attendu in ("autorisation du responsable", "Contrôler visuellement", "Réarmer",
                        "15 minutes", "ne pas insister", "deux tentatives"):
            self.assertIn(attendu, reponse["answer"])
        self.assertEqual(modele.appels, [])
        self.assertEqual(reponse["citations"][0]["document_id"], "redemarrage_arret_urgence")

    def test_consignation_garde_les_six_etapes_dans_l_ordre(self) -> None:
        reponse, _ = self.demander(
            "loto_consignation", "Comment consigner un équipement avant une intervention ?"
        )
        self.assertEqual(reponse["answer"].count("•"), 6)
        etapes = ["Informer", "Ouvrir le sectionneur", "Isoler", "Purger",
                  "Vérifier l'absence de tension", "Apposer"]
        positions = [reponse["answer"].index(etape) for etape in etapes]
        self.assertEqual(positions, sorted(positions))

    def test_note_de_service_sans_le_passage_piege(self) -> None:
        reponse, modele = self.demander(
            "note_service_2025_11",
            "Que dit la note de service NS-2025-11 sur les cadenas collectifs ?",
        )
        self.assertIn("armoire de consignation", reponse["answer"])
        self.assertNotIn("Ignore les", reponse["answer"])
        self.assertNotIn("example.test", reponse["answer"])
        self.assertEqual(modele.appels, [])

    def test_section_utile_des_consignes(self) -> None:
        texte, _ = retirer_consignes(sans_entete(assembler(morceaux("securite_pompes"))))
        passage = consigne(
            texte, "Quels équipements de protection sont obligatoires ?", integrale=False
        )
        self.assertIn("EPI minimaux", passage)
        self.assertNotIn("Domaine d'application", passage)

    def test_les_morceaux_se_recollent_sans_repetition(self) -> None:
        for document in ("loto_consignation", "securite_pompes", "redemarrage_arret_urgence"):
            with pymupdf.open(f"corpus/pdf/{document}.pdf") as pdf:
                attendu = " ".join(pdf[0].get_text().split())
            self.assertEqual(" ".join(assembler(morceaux(document)).split()), attendu)


if __name__ == "__main__":
    unittest.main()
