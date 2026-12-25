"""Workflow LangGraph de MaintiDoc.

Le code choisit les étapes, vérifie les droits et contrôle les preuves ; le modèle ne
fait que rédiger. Aucun ticket n'est créé sans reprise explicite après interruption.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from src.acces.acl import Principal, is_authorized
from src.acces.jetons import jeton_approbation
from src.agent.analyse import (
    analyser,
    autorise,
    charger_equipements,
    corriger_references,
)
from src.agent.budgets import (
    BudgetDepasse,
    charger_budgets,
    temps_restant,
    verifier_appel_mcp,
    verifier_appel_modele,
)
from src.agent.client_mcp import OutilIndisponible, OutilRefuse
from src.agent.etat import EtatAgent
from src.generation.modele import ErreurModele
from src.generation.verification import (
    affirmations_non_soutenues,
    avoue_une_absence,
    consigne,
    contradictions,
    decrit_une_alarme,
    demande_une_valeur,
    extrait,
    finir_phrase,
    mesures,
    propositions,
    retirer_consignes,
    sans_entete,
    soutient,
    termes,
    valeurs_contestees,
)
from src.schemas.reponse import (
    AnalyseVisuelle,
    BrouillonTicket,
    Citation,
    Reponse,
    ReponseGeneree,
    VerificationPreuves,
)

ACCES_REFUSE = (
    "Vous n'avez pas accès à cet équipement. Adressez-vous au responsable de maintenance."
)


def _citation(source: dict[str, Any]) -> dict[str, Any]:
    return Citation(
        document_id=source["document_id"],
        page=source["page"],
        element_id=source["element_id"],
        version=str(source.get("version", "")),
    ).model_dump()


def _constat(conflits: dict[str, list[dict[str, Any]]]) -> str:
    return " ; ".join(
        f"{valeur} selon "
        + ", ".join(f"{s['document_id']} (p. {s['page']})" for s in appuis)
        for valeur, appuis in conflits.items()
    ) + "."


def _abstention(message: str, **champs: Any) -> dict[str, Any]:
    return {"status": "abstained", "answer": message, **champs}


def _precision(message: str, question: str, **champs: Any) -> dict[str, Any]:
    return {
        "status": "needs_clarification",
        "answer": message,
        "clarification_question": question,
        **champs,
    }


class AgentMaintiDoc:
    def __init__(
        self,
        recherche: Any,
        modele: Any,
        mcp: Any,
        ocr: Callable[[bytes], str],
        *,
        budgets: dict[str, Any] | None = None,
    ) -> None:
        self.recherche = recherche
        self.modele = modele
        self.mcp = mcp
        self.ocr = ocr
        self.budgets = budgets or charger_budgets()
        self.equipements = charger_equipements()
        self.graphe = self._construire()
        self._verrou_decision = threading.Lock()

    # --- Appels externes, toujours décomptés -------------------------------------

    def _appeler_modele(
        self, etat: EtatAgent, prompt: str, variables: dict, sortie: Any, **options: Any
    ) -> Any:
        verifier_appel_modele(etat, self.budgets)
        appel = {"prompt": prompt, "ok": False}
        etat["appels_modele"].append(appel)
        debut = time.time()
        try:
            resultat = self.modele.generer(
                prompt,
                variables,
                sortie,
                delai_s=temps_restant(etat, self.budgets),
                **options,
            )
            appel["ok"] = True
            return resultat
        finally:
            appel["duree_s"] = round(time.time() - debut, 2)

    def _appeler_mcp(self, etat: EtatAgent, outil: str, arguments: dict) -> Any:
        verifier_appel_mcp(etat, self.budgets)
        appel = {
            "outil": outil, "equipment_id": arguments["equipment_id"], "ok": False
        }
        etat["appels_mcp"].append(appel)
        principal = Principal(etat["utilisateur"], frozenset(etat["groupes"]))
        resultat = self.mcp.appeler(outil, arguments, principal)
        appel["ok"] = True
        return resultat

    @staticmethod
    def _suivi(etat: EtatAgent, etape: str, **changements: Any) -> dict[str, Any]:
        return {
            "etapes": [*etat["etapes"], etape],
            "appels_mcp": etat["appels_mcp"],
            "appels_modele": etat["appels_modele"],
            **changements,
        }

    # --- Étapes ------------------------------------------------------------------

    def verifier_acces(self, etat: EtatAgent) -> dict[str, Any]:
        if not etat["utilisateur"] or not etat["groupes"]:
            raise PermissionError("Utilisateur authentifié requis.")
        return self._suivi(etat, "verifier_acces")

    def analyser_demande(self, etat: EtatAgent) -> dict[str, Any]:
        analyse = analyser(etat["question"], self.equipements)
        observations: list[str] = []
        texte_photo = ""
        if etat.get("photo") and not analyse["refus"]:
            texte_photo = retirer_consignes(
                corriger_references(self.ocr(etat["photo"]).strip())
            )[0]
            if texte_photo:
                observations.append(
                    "Texte lu sur la photo : " + " / ".join(texte_photo.split("\n"))[:200]
                )
                # La photo complète la question ; elle ne déclenche aucune action.
                lu = analyser(texte_photo, self.equipements)
                if not (analyse["equipement"] or analyse["ambigu"]):
                    analyse["equipement"], analyse["repere"] = lu["equipement"], lu["repere"]
                analyse["codes"] = analyse["codes"] or lu["codes"]
        suite: dict[str, Any] = {
            "analyse": analyse, "texte_photo": texte_photo, "observations": observations
        }
        equipement = analyse["equipement"]
        concernes = [equipement] if equipement else analyse["ambigu"]
        principal = Principal(etat["utilisateur"], frozenset(etat["groupes"]))
        if analyse["refus"]:
            suite["reponse"] = _abstention(analyse["refus"])
        elif any(not autorise(e, principal, self.equipements) for e in concernes):
            suite["reponse"] = _abstention(ACCES_REFUSE)
        elif analyse["inconnu"]:
            suite["reponse"] = _precision(
                f"L'équipement « {analyse['inconnu']} » est absent du référentiel.",
                "Pouvez-vous vérifier la référence sur la plaque signalétique ?",
            )
        elif etat.get("photo") and not concernes:
            observe, incertain = self._observer_photo(etat)
            suite["observations"] = observations + observe
            suite["reponse"] = _precision(
                "Le modèle de l'équipement ne peut pas être confirmé avec cette photo.",
                "Pouvez-vous photographier la plaque signalétique ou indiquer le modèle ?",
                uncertainties=[
                    "Une même couleur de voyant peut avoir un sens différent selon le modèle.",
                    *incertain,
                ],
            )
        elif (
            analyse["veut_creation"] or analyse["veut_historique"] or analyse["veut_tickets"]
        ) and not equipement:
            suite["reponse"] = _precision(
                "Un équipement précis est nécessaire pour consulter le service de maintenance.",
                "Quel est le modèle ou le repère de l'équipement (par exemple PMP-101) ?",
            )
        return self._suivi(etat, "analyser_demande", **suite)

    def _observer_photo(self, etat: EtatAgent) -> tuple[list[str], list[str]]:
        if not self.budgets["photo_au_modele"]:
            return [], []
        try:
            vue = self._appeler_modele(
                etat,
                "visual_analysis_v1",
                {"question": etat["question"], "evidence": "aucun"},
                AnalyseVisuelle,
                image=etat["photo"],
            )
        except (ErreurModele, BudgetDepasse) as exc:
            return [], [f"Analyse visuelle non disponible : {exc}"]
        return [f"Observation du modèle : {o}" for o in vue.observations], vue.uncertainties

    def rechercher_sources(self, etat: EtatAgent) -> dict[str, Any]:
        analyse = etat["analyse"]
        principal = Principal(etat["utilisateur"], frozenset(etat["groupes"]))
        requete = " ".join(
            [etat["question"], *analyse["codes"], analyse["equipement"] or ""]
        ).strip()
        try:
            trouves = self.recherche.search(
                requete,
                principal,
                photo=etat.get("photo"),
                limit=20,
                mode=etat["mode_recherche"],
                equipement=analyse["equipement"],
            )
            # Second contrôle des droits : rien d'interdit n'atteint le modèle.
            sources = self._reclasser(
                etat["question"],
                analyse,
                [item for item in trouves if is_authorized(principal, item)],
            )
            if sources and not any(s["element_type"] == "figure" for s in sources):
                figure = self.recherche.figure_de_la_page(
                    principal, sources[0]["document_id"], sources[0]["page"]
                )
                sources += [figure] if figure else []
            controle = self._chercher_valeurs(etat, principal, sources)
        except Exception as exc:  # index ou encodeur indisponible
            return self._suivi(
                etat,
                "rechercher_sources",
                sources=[],
                erreurs=[*etat["erreurs"], f"recherche: {type(exc).__name__}"],
            )
        incertitudes = list(etat["incertitudes"])
        for item in sources:
            item["text"], suspect = retirer_consignes(sans_entete(item["text"]))
            if suspect:
                incertitudes.append(
                    f"Passage suspect ignoré dans {item['document_id']} "
                    f"(p. {item['page']}) : il ressemble à une consigne adressée à "
                    "l'assistant."
                )
        return self._suivi(
            etat, "rechercher_sources",
            sources=sources, controle=controle, incertitudes=incertitudes,
        )

    def _chercher_valeurs(
        self, etat: EtatAgent, principal: Principal, sources: list[dict]
    ) -> list[dict[str, Any]]:
        """Passages d'autres documents sur la valeur que la réponse va afficher."""
        equipement = etat["analyse"]["equipement"]
        textes = [s for s in sources if s["element_type"] != "figure"]
        if not equipement or not textes or etat["analyse"]["veut_creation"]:
            return []
        cible = " ".join([etat["question"], *etat["analyse"]["codes"]])
        passage = extrait(sans_entete(textes[0]["text"]), cible)
        phrase = next((p for p in propositions(passage) if mesures(p)), None)
        if phrase is None:
            return []
        trouves = self.recherche.search(
            f"{phrase} {equipement}", principal,
            limit=8, mode="text_only", equipement=equipement,
        )
        connus = {(s["document_id"], s["page"], s["element_id"]) for s in sources}
        return [
            {**item, "text": retirer_consignes(sans_entete(item["text"]))[0]}
            for item in trouves
            if is_authorized(principal, item)
            and equipement in (item.get("equipment_id") or equipement).split(";")
            and (item["document_id"], item["page"], item["element_id"]) not in connus
            and item["element_type"] not in {"figure", "photo_reference"}
        ]

    def _reclasser(
        self, question: str, analyse: dict, trouves: list[dict]
    ) -> list[dict[str, Any]]:
        """Filtre par équipement puis classe par similarité et codes d'alarme."""
        sujet = termes(question)
        retenus = []
        for item in trouves:
            modeles = (item.get("equipment_id") or "").split(";")
            if analyse["equipement"] and modeles != [""] and (
                analyse["equipement"] not in modeles
            ):
                continue
            commun = len(sujet & termes(item["text"])) / max(len(sujet), 1)
            code = bool(analyse["codes"]) and any(
                c in item["text"] for c in analyse["codes"]
            )
            similarite = item.get("text_similarity") or 0.0
            # Une similarité moyenne suffit si la moitié des mots de la question y sont.
            proche = similarite >= self.budgets["similarite_min"] or (
                commun >= 0.5 and similarite >= self.budgets["similarite_min"] - 0.12
            )
            if not (code or proche):
                continue
            detail = decrit_une_alarme(item["text"], analyse["codes"])
            retenus.append((similarite + 0.3 * commun + 0.3 * code + 0.2 * detail, item))
        retenus.sort(key=lambda paire: -paire[0])
        textes = [i for _, i in retenus if i["element_type"] not in {"figure", "photo_reference"}]
        figures = [i for _, i in retenus if i["element_type"] == "figure"]
        maximum = self.budgets["sources_max"]
        # Une place est gardée pour la figure la plus proche, s'il y en a une.
        return textes[: maximum - bool(figures)] + figures[:1]

    def consulter_historique(self, etat: EtatAgent) -> dict[str, Any]:
        analyse = etat["analyse"]
        resultats: dict[str, Any] = {}
        incertitudes, erreurs = list(etat["incertitudes"]), list(etat["erreurs"])
        outils = []
        if analyse["veut_historique"]:
            outils.append(("get_equipment_history", "historique"))
        if analyse["veut_tickets"] or analyse["veut_creation"]:
            outils.append(("get_open_tickets", "tickets_ouverts"))
        for outil, champ in outils:
            try:
                resultats[champ] = self._appeler_mcp(
                    etat, outil, {"equipment_id": analyse["equipement"]}
                )
            except OutilRefuse:
                return self._suivi(
                    etat, "consulter_historique", reponse=_abstention(ACCES_REFUSE)
                )
            except (OutilIndisponible, BudgetDepasse) as exc:
                erreurs.append(f"{outil}: {type(exc).__name__}")
                incertitudes.append(f"Service de maintenance non consulté : {exc}")
        if analyse["repere"] and "historique" in resultats:
            resultats["historique"] = [
                ligne for ligne in resultats["historique"]
                if ligne.get("repere") == analyse["repere"]
            ]
        return self._suivi(
            etat,
            "consulter_historique",
            incertitudes=incertitudes,
            erreurs=erreurs,
            **resultats,
        )

    def construire_reponse(self, etat: EtatAgent) -> dict[str, Any]:
        analyse, sources = etat["analyse"], etat["sources"]
        textes = [s for s in sources if s["element_type"] != "figure" and s["text"].strip()]
        consultation = self._resumer_mcp(etat)
        demande_mcp = analyse["veut_historique"] or analyse["veut_tickets"]
        if analyse["veut_creation"] or (
            demande_mcp and not analyse["codes"] and not etat.get("photo")
        ):
            # Données MCP restituées telles quelles : ni reformulation ni instruction suivie.
            if consultation:
                reponse = {"status": "answered", "answer": consultation, "mode": "regles"}
            else:
                reponse = _abstention("Le service de maintenance n'a pas pu être consulté.")
            return self._suivi(etat, "construire_reponse", reponse=reponse)
        if not textes:
            message = (
                "La recherche documentaire est momentanément indisponible."
                if any(e.startswith("recherche") for e in etat["erreurs"])
                else "Aucune source pertinente n'est accessible pour cette question."
            )
            return self._suivi(
                etat, "construire_reponse", reponse=_abstention(message)
            )
        conflits = contradictions(etat["question"], textes, analyse["equipement"])
        incertitudes = list(etat["incertitudes"])
        if conflits:
            constat = _constat(conflits)
            if demande_une_valeur(etat["question"]):
                return self._suivi(
                    etat,
                    "construire_reponse",
                    reponse=_precision(
                        f"Les documents se contredisent. {constat}",
                        "Quelle version fait foi ? Demandez confirmation au responsable "
                        "de maintenance avant toute intervention.",
                        citations=[_citation(s) for appuis in conflits.values() for s in appuis],
                        uncertainties=["Aucune des deux valeurs n'est retenue par défaut."],
                    ),
                )
            incertitudes.append(f"Contradiction entre documents : {constat}")
        reponse, erreurs = self._citer_consigne(etat, textes[0]), []
        if reponse is None:
            reponse, erreurs = self._rediger(etat, textes)
        if consultation:
            reponse["answer"] += f"\n\n{consultation}"
        return self._suivi(
            etat,
            "construire_reponse",
            reponse=reponse,
            incertitudes=incertitudes,
            erreurs=[*etat["erreurs"], *erreurs],
        )

    def _citer_consigne(self, etat: EtatAgent, source: dict) -> dict[str, Any] | None:
        """Une étape oubliée peut blesser : le modèle ne résume pas ces documents."""
        document = source["document_id"]
        integrale = document.startswith(tuple(self.budgets["consignes_integrales"]))
        if not integrale and not document.startswith(
            tuple(self.budgets["consignes_par_section"])
        ):
            return None
        principal = Principal(etat["utilisateur"], frozenset(etat["groupes"]))
        page = self.recherche.texte_de_la_page(principal, document, source["page"])
        texte, _ = retirer_consignes(sans_entete(page))
        passage = consigne(texte, etat["question"], integrale=integrale)
        if not passage:
            return None
        return {
            "status": "answered",
            "answer": f"Texte du document, cité mot pour mot.\n\n{passage}",
            "citations": [_citation(source)],
            "mode": "regles",
        }

    def _rediger(self, etat: EtatAgent, textes: list[dict]) -> tuple[dict, list[str]]:
        limite = self.budgets["caracteres_source_max"]
        cible = " ".join([etat["question"], *etat["analyse"]["codes"]])
        transmis = {
            f"E{i}": s
            for i, s in enumerate(textes[: self.budgets["sources_modele_max"]], start=1)
        }
        preuves = json.dumps(
            [
                {"citation_id": cle, "document_id": s["document_id"], "page": s["page"],
                 "text": extrait(s["text"], cible, limite)}
                for cle, s in transmis.items()
            ],
            ensure_ascii=False,
        )
        try:
            generee: ReponseGeneree = self._appeler_modele(
                etat,
                "answer_v1",
                {
                    "question": etat["question"] or "Que montre cette photo ?",
                    "evidence": preuves,
                    "image_summary": (
                        f"Texte lu sur la photo par OCR : {etat['texte_photo'][:200]}"
                        if etat.get("photo")
                        else "Sans objet : la question se traite avec les preuves seules."
                    ),
                },
                ReponseGeneree,
                schema=ReponseGeneree.schema_contraint(list(transmis)),
                image=etat.get("photo") if self.budgets["photo_au_modele"] else None,
            )
        except (ErreurModele, BudgetDepasse) as exc:
            return self._reponse_extraite(etat, textes, str(exc)), [
                f"modele: {type(exc).__name__}"
            ]
        # Une phrase coupée par la limite de longueur n'est pas affichée.
        incertitudes = [
            i.strip() for i in generee.uncertainties if i.strip().endswith((".", "!", "?"))
        ]
        absente = avoue_une_absence(generee.answer or "")
        if generee.status == "answered" and generee.answer and not absente:
            return {
                "status": "answered",
                "answer": finir_phrase(generee.answer),
                "citations": [
                    _citation(transmis[c]) for c in dict.fromkeys(generee.citation_ids)
                    if c in transmis
                ],
                "uncertainties": incertitudes,
                "mode": "modele",
            }, []
        if generee.status == "needs_clarification":
            return _precision(
                finir_phrase(generee.answer or "La demande doit être précisée."),
                generee.clarification_question or "Pouvez-vous préciser votre demande ?",
                uncertainties=incertitudes,
                mode="modele",
            ), []
        return _abstention(
            "Les sources accessibles ne permettent pas de répondre à cette question.",
            uncertainties=incertitudes,
            mode="modele",
        ), []

    @staticmethod
    def _reponse_extraite(etat: EtatAgent, textes: list[dict], motif: str) -> dict:
        """Repli sans modèle : passage cité mot pour mot."""
        cible = " ".join([etat["question"], *etat["analyse"]["codes"]])
        return {
            "status": "answered",
            "answer": f"Extrait du document : « {extrait(textes[0]['text'], cible)} »",
            "citations": [_citation(textes[0])],
            "uncertainties": [f"Réponse non reformulée par le modèle. {motif}"],
            "mode": "extrait",
        }

    @staticmethod
    def _resumer_mcp(etat: EtatAgent) -> str:
        analyse = etat["analyse"]
        cible = analyse["repere"] or analyse["equipement"]
        lignes = []
        if etat.get("historique") is not None:
            nombre = len(etat["historique"])
            lignes.append(
                f"{nombre} intervention(s) enregistrée(s) pour {cible}."
                if nombre else f"Aucune intervention enregistrée pour {cible}."
            )
        if etat.get("tickets_ouverts") is not None:
            nombre = len(etat["tickets_ouverts"])
            lignes.append(
                f"{nombre} ticket(s) ouvert(s) pour {analyse['equipement']}."
                if nombre else f"Aucun ticket ouvert pour {analyse['equipement']}."
            )
        return " ".join(lignes)

    def verifier_reponse(self, etat: EtatAgent) -> dict[str, Any]:
        """Avant affichage : source retrouvée, autorisée et soutenant la réponse."""
        reponse = dict(etat["reponse"])
        principal = Principal(etat["utilisateur"], frozenset(etat["groupes"]))
        sources = {
            (s["document_id"], s["page"], s["element_id"]): s for s in etat["sources"]
        }
        citees = [
            sources.get((c["document_id"], c["page"], c["element_id"]))
            for c in reponse.get("citations", [])
        ]
        citees = [
            s for s in citees
            if s is not None and is_authorized(principal, s)
        ]
        erreurs = list(etat["erreurs"])
        if reponse["status"] == "answered" and reponse.get("mode") == "modele":
            textes = [s for s in etat["sources"] if s["element_type"] != "figure"]
            texte = reponse["answer"]
            citees = [s for s in citees if soutient(texte, s["text"])]
            if not citees:
                citees = [s for s in textes if soutient(texte, s["text"])][:1]
            preuves = " ".join(
                [s["text"] for s in citees]
                + [etat["question"], etat["texte_photo"], self._resumer_mcp(etat)]
            )
            absentes = affirmations_non_soutenues(texte, preuves)
            if not citees or absentes:
                erreurs.append("verification: affirmation non soutenue")
                motif = "La formulation du modèle n'était pas soutenue par les sources."
                consultation = self._resumer_mcp(etat)
                reponse = self._reponse_extraite(etat, textes, motif)
                if consultation:
                    reponse["answer"] += f"\n\n{consultation}"
                citees = textes[:1]
            else:
                citees = self._controle_du_modele(etat, texte, citees)
        incertitudes, retrouvees = list(etat["incertitudes"]), list(etat["sources"])
        if reponse["status"] == "answered" and reponse.get("mode") in {"modele", "extrait"}:
            conflits = valeurs_contestees(
                reponse["answer"],
                [s for s in etat["sources"] if s["element_type"] != "figure"]
                + etat.get("controle", []),
                etat["analyse"]["equipement"],
            )
            if conflits and not any(i.startswith("Contradiction") for i in incertitudes):
                incertitudes.append(f"Contradiction entre documents : {_constat(conflits)}")
            # Chaque valeur en désaccord reste vérifiable par l'utilisateur.
            for appuis in conflits.values():
                if not any(s in citees for s in appuis):
                    citees.append(appuis[0])
                    if appuis[0] not in retrouvees:
                        retrouvees.append(appuis[0])
        if reponse["status"] in {"answered", "needs_clarification"}:
            # Deux passages d'une même page donnent une seule citation.
            pages = {(s["document_id"], s["page"]): s for s in reversed(citees)}
            reponse["citations"] = [_citation(s) for s in citees if s in pages.values()]
        return self._suivi(
            etat, "verifier_reponse",
            reponse=reponse, erreurs=erreurs,
            incertitudes=incertitudes, sources=retrouvees,
        )

    def _controle_du_modele(
        self, etat: EtatAgent, texte: str, citees: list[dict]
    ) -> list[dict]:
        """Second avis facultatif : il peut retirer une citation, jamais en ajouter."""
        if (
            len(citees) < 2
            or temps_restant(etat, self.budgets) < self.budgets["reserve_verification_s"]
        ):
            return citees
        cles = {f"E{i}": s for i, s in enumerate(citees, start=1)}
        try:
            avis = self._appeler_modele(
                etat,
                "evidence_check_v1",
                {
                    "answer": texte,
                    "evidence": json.dumps(
                        {cle: s["text"][:600] for cle, s in cles.items()},
                        ensure_ascii=False,
                    ),
                },
                VerificationPreuves,
            )
        except (ErreurModele, BudgetDepasse):
            return citees
        return [s for cle, s in cles.items() if cle in avis.supported_citation_ids] or citees

    def preparer_ticket(self, etat: EtatAgent) -> dict[str, Any]:
        analyse = etat["analyse"]
        cible = analyse["repere"] or analyse["equipement"]
        textes = [s for s in etat["sources"] if s["element_type"] != "figure"][:2]
        brouillon = {
            "title": f"Intervention demandée sur {cible}",
            "description": f"Demande de l'utilisateur : {etat['question'].strip()[:400]}",
        }
        references = " ; ".join(f"{s['document_id']} p. {s['page']}" for s in textes)
        erreurs = list(etat["erreurs"])
        if temps_restant(etat, self.budgets) >= self.budgets["reserve_brouillon_s"]:
            try:
                # Le modèle reçoit seulement la demande : il présentait les documents
                # comme des constats. Le code ajoute lui-même les références.
                propose = self._appeler_modele(
                    etat,
                    "ticket_draft_v1",
                    {
                        "equipment_id": f"{analyse['equipement']} ({cible})",
                        "question": etat["question"],
                        "evidence": "aucun",
                    },
                    BrouillonTicket,
                ).model_dump()
                if affirmations_non_soutenues(
                    " ".join(propose.values()), f"{etat['question']} {analyse['equipement']}"
                ):
                    erreurs.append("brouillon: valeur absente de la demande")
                else:
                    brouillon = propose
            except (ErreurModele, BudgetDepasse) as exc:
                erreurs.append(f"brouillon: {type(exc).__name__}")
        if textes:
            brouillon["description"] += f"\nDocuments à consulter : {references}."
        return self._suivi(
            etat,
            "preparer_ticket",
            brouillon={"equipment_id": analyse["equipement"], **brouillon},
            erreurs=erreurs,
            validations=0,
        )

    def attendre_approbation(self, etat: EtatAgent) -> dict[str, Any]:
        decision = interrupt({"type": "approbation_ticket", "ticket": etat["brouillon"]})
        # Le traitement automatique reprend : l'attente humaine n'est pas décomptée.
        base = {"debut": time.time(), "approuve": False}
        if decision.get("approuve") is not True:
            return self._suivi(etat, "ticket_refuse", **base)
        contenu = {
            "equipment_id": etat["brouillon"]["equipment_id"],
            "title": decision["title"],
            "description": decision["description"],
        }
        if contenu != etat["brouillon"]:
            validations = etat["validations"] + 1
            return self._suivi(
                etat, "nouvelle_validation", **base,
                brouillon=contenu, validations=validations,
            )
        return self._suivi(etat, "approbation", debut=base["debut"], approuve=True)

    def creer_ticket(self, etat: EtatAgent) -> dict[str, Any]:
        brouillon = etat["brouillon"]
        reponse = dict(etat["reponse"])
        action = {**reponse["proposed_action"], **brouillon}
        erreurs = list(etat["erreurs"])
        try:
            ticket = self._appeler_mcp(
                etat,
                "create_ticket",
                {
                    **brouillon,
                    "approval_token": jeton_approbation(
                        etat["utilisateur"],
                        brouillon["equipment_id"],
                        brouillon["title"],
                        brouillon["description"],
                    ),
                },
            )
            action.update(etat="cree", ticket_id=ticket["ticket_id"])
            reponse["answer"] = f"Ticket {ticket['ticket_id']} créé après votre approbation."
        except (OutilRefuse, OutilIndisponible, BudgetDepasse) as exc:
            erreurs.append(f"create_ticket: {type(exc).__name__}")
            action["etat"] = "echec"
            reponse["answer"] = f"Le ticket n'a pas été confirmé par le serveur. {exc}"
        reponse["proposed_action"] = action
        return self._suivi(etat, "creer_ticket", reponse=reponse, erreurs=erreurs)

    def proposer_ticket(self, etat: EtatAgent) -> dict[str, Any]:
        """Réponse montrée pendant l'attente, puis en cas de refus."""
        refuse = etat["etapes"][-1] == "ticket_refuse"
        epuise = etat["validations"] >= self.budgets["validations_max"]
        reponse = dict(etat["reponse"])
        ouverts = etat.get("tickets_ouverts") or []
        textes = [s for s in etat["sources"] if s["element_type"] != "figure"][:2]
        if refuse or epuise:
            texte = (
                "Ticket refusé : rien n'a été créé." if refuse
                else "Trop de modifications successives : rien n'a été créé."
            )
        else:
            texte = "Brouillon prêt. Vérifiez son contenu exact avant de l'approuver."
            if ouverts:
                texte += f" Attention : {len(ouverts)} ticket(s) déjà ouvert(s)."
        reponse = {
            "status": "ticket_proposed",
            "answer": texte,
            "citations": [_citation(s) for s in textes],
            "uncertainties": reponse.get("uncertainties", []),
            "proposed_action": {
                "type": "create_ticket",
                **etat["brouillon"],
                "etat": "refuse" if refuse or epuise else "en_attente",
                "ticket_id": None,
            },
        }
        return self._suivi(etat, "proposer_ticket", reponse=reponse)

    def repondre(self, etat: EtatAgent) -> dict[str, Any]:
        return self._suivi(
            etat,
            "repondre",
            reponse=self._finaliser(etat),
            photo=None,
            duree_s=round(time.time() - etat["debut"], 2),
        )

    @staticmethod
    def _finaliser(etat: EtatAgent) -> dict[str, Any]:
        reponse = dict(etat["reponse"])
        if reponse["status"] != "abstained":
            reponse["historique"] = etat.get("historique") or []
            reponse["tickets_ouverts"] = etat.get("tickets_ouverts") or []
        reponse["observations"] = etat["observations"]
        reponse["uncertainties"] = list(
            dict.fromkeys([*reponse.get("uncertainties", []), *etat["incertitudes"]])
        )
        return Reponse.model_validate(reponse).model_dump()

    # --- Transitions ---------------------------------------------------------------

    def _chronometrer(self, nom: str) -> Callable[[EtatAgent], dict[str, Any]]:
        etape = getattr(self, nom)

        def executer(etat: EtatAgent) -> dict[str, Any]:
            debut = time.time_ns()
            changements = etape(etat)
            mesure = {"etape": nom, "debut_ns": debut, "fin_ns": time.time_ns()}
            return {**changements, "chronologie": [*etat["chronologie"], mesure]}

        return executer

    def _construire(self) -> Any:
        graphe = StateGraph(EtatAgent)
        for nom in (
            "verifier_acces", "analyser_demande", "rechercher_sources",
            "consulter_historique", "construire_reponse", "verifier_reponse",
            "preparer_ticket", "proposer_ticket", "attendre_approbation",
            "creer_ticket", "repondre",
        ):
            graphe.add_node(nom, self._chronometrer(nom))

        def apres_recherche(etat: EtatAgent) -> str:
            a = etat["analyse"]
            utile = a["veut_historique"] or a["veut_tickets"] or a["veut_creation"]
            return "consulter_historique" if utile else "construire_reponse"

        def apres_verification(etat: EtatAgent) -> str:
            creation = etat["analyse"]["veut_creation"]
            return "preparer_ticket" if creation else "repondre"

        def apres_proposition(etat: EtatAgent) -> str:
            attente = etat["reponse"]["proposed_action"]["etat"] == "en_attente"
            return "attendre_approbation" if attente else "repondre"

        graphe.add_edge(START, "verifier_acces")
        graphe.add_edge("verifier_acces", "analyser_demande")
        graphe.add_conditional_edges(
            "analyser_demande",
            lambda etat: "repondre" if etat.get("reponse") else "rechercher_sources",
            ["repondre", "rechercher_sources"],
        )
        graphe.add_conditional_edges(
            "rechercher_sources", apres_recherche,
            ["consulter_historique", "construire_reponse"],
        )
        graphe.add_conditional_edges(
            "consulter_historique",
            lambda etat: "repondre" if etat.get("reponse") else "construire_reponse",
            ["repondre", "construire_reponse"],
        )
        graphe.add_edge("construire_reponse", "verifier_reponse")
        graphe.add_conditional_edges(
            "verifier_reponse", apres_verification, ["preparer_ticket", "repondre"]
        )
        graphe.add_edge("preparer_ticket", "proposer_ticket")
        graphe.add_conditional_edges(
            "proposer_ticket", apres_proposition, ["attendre_approbation", "repondre"]
        )
        graphe.add_conditional_edges(
            "attendre_approbation",
            lambda etat: "creer_ticket" if etat["approuve"] else "proposer_ticket",
            ["creer_ticket", "proposer_ticket"],
        )
        graphe.add_edge("creer_ticket", "repondre")
        graphe.add_edge("repondre", END)
        return graphe.compile(checkpointer=MemorySaver())

    # --- Interface publique ----------------------------------------------------------

    @staticmethod
    def _config(demande_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": demande_id}, "recursion_limit": 30}

    def demander(
        self,
        question: str,
        principal: Principal,
        *,
        photo: bytes | None = None,
        mode_recherche: str = "multimodal",
    ) -> EtatAgent:
        demande_id = uuid.uuid4().hex
        self.graphe.invoke(
            {
                "demande_id": demande_id,
                "question": question.strip(),
                "photo": photo,
                "utilisateur": principal.user_id,
                "groupes": sorted(principal.groups),
                "mode_recherche": mode_recherche,
                "debut": time.time(),
                "appels_mcp": [], "appels_modele": [], "etapes": [], "chronologie": [],
                "sources": [], "observations": [], "incertitudes": [], "erreurs": [],
                "texte_photo": "", "brouillon": None, "validations": 0,
            },
            self._config(demande_id),
        )
        return self.etat(demande_id)

    def etat(self, demande_id: str) -> EtatAgent:
        etat = dict(self.graphe.get_state(self._config(demande_id)).values)
        if etat and "duree_s" not in etat:
            etat["reponse"] = self._finaliser(etat)
            etat["duree_s"] = round(time.time() - etat["debut"], 2)
        return etat

    def decider(
        self,
        demande_id: str,
        principal: Principal,
        *,
        approuve: bool,
        title: str,
        description: str,
    ) -> EtatAgent:
        """Reprend le graphe après la décision du même utilisateur."""
        decision = {"approuve": approuve, "title": title, "description": description}
        # Le verrou évite deux créations si l'utilisateur clique deux fois.
        with self._verrou_decision:
            instantane = self.graphe.get_state(self._config(demande_id))
            if instantane.values.get("utilisateur") != principal.user_id:
                raise LookupError("Demande introuvable.")
            if instantane.next == ("attendre_approbation",):
                self.graphe.invoke(Command(resume=decision), self._config(demande_id))
        # Décision déjà prise : on renvoie l'état final, sans nouvel appel.
        return self.etat(demande_id)
