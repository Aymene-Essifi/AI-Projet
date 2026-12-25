"""Contrôles faits par le code : soutien des citations, contradictions, extraits."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MOTS_VIDES = set(
    """a au aux avec ce ces cette dans de des du elle en est et eux il ils je la le les
    leur lui ma mais me mes moi mon ne nos notre nous on ou par pas pour qu que qui quel
    quelle quels quelles sa se ses son sont sur ta te tes toi ton tu un une vos votre vous
    d l s n c j m y ete etre fait plus si comment faut quand quoi dont puis lors doit sera
    signifie moi donne dis cela cet chaque entre""".split()
)
CODE = re.compile(r"\bA-\d{3}\b")
MODELE = re.compile(r"\bNV-[PC]\d{3}\b")
MESURE = re.compile(
    r"(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+(?:,\d+)?)\s*"
    r"(°\s?C|bars?|heures?|h|mm/s|minutes?|min|secondes?|s|mois|kW|dB|A|L)\b"
)
UNITES = {
    "bars": "bar", "heure": "h", "heures": "h", "minute": "min", "minutes": "min",
    "seconde": "s", "secondes": "s", "°C": "°C",
}
DEMANDE_VALEUR = re.compile(
    r"seuil|intervalle|frequence|combien|quelle? (?:est )?(?:la |le )?"
    r"(?:pression|temperature|valeur|duree|periodicite)|tou(?:te)?s les combien"
)


def sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFD", texte.lower())
    return "".join(c for c in decompose if unicodedata.category(c) != "Mn")


def termes(texte: str) -> set[str]:
    mots = re.findall(r"[a-z]{2,}|\d+", sans_accents(texte))
    return {
        mot.rstrip("s") if len(mot) > 4 else mot for mot in mots if mot not in MOTS_VIDES
    }


def mesures(texte: str) -> list[tuple[str, str]]:
    resultat = []
    for valeur, unite in MESURE.findall(texte):
        unite = unite.replace(" ", "")
        resultat.append((re.sub(r"\s", "", valeur), UNITES.get(unite, unite)))
    return resultat


ENTETE = re.compile(r"\ANORVANE INDUSTRIES\n.{0,400}?usage pédagogique\n", re.DOTALL)
FIN_DE_PROPOSITION = re.compile(
    r"(?<=[.;?!])\s+|\n(?=•|Fiche A-\d{3}|A-\d{3} - |\d+(?:\.\d+)*\.? [A-ZÉÈÀ])"
)
TITRE_ALARME = re.compile(r"(?:Fiche )?(A-\d{3}) - ")


def sans_entete(texte: str) -> str:
    """Retire l'en-tête répété sur chaque page du corpus."""
    return ENTETE.sub("", texte)


def decrit_une_alarme(texte: str, codes: list[str]) -> bool:
    """Vrai si le passage détaille l'alarme, et ne fait pas que la citer."""
    return any(
        titre.group(1) in codes and len(texte) - titre.end() > 120
        for titre in TITRE_ALARME.finditer(texte)
    )


def propositions(texte: str) -> list[str]:
    """Découpe en phrases ; une ligne de tableau « a | b » forme une proposition."""
    if " | " in texte:
        return [ligne.strip() for ligne in texte.splitlines() if ligne.strip()]
    phrases = FIN_DE_PROPOSITION.split(texte)
    return [" ".join(phrase.split()) for phrase in phrases if phrase.strip()]


def _lignes_de_tableau(texte: str) -> list[str]:
    """Reconstitue « libellé valeur » quand le PDF met chaque cellule sur une ligne."""
    lignes = [ligne.strip() for ligne in texte.splitlines()]
    return [
        f"{libelle} {valeur}"
        for libelle, valeur in zip(lignes, lignes[1:], strict=False)
        if libelle and not mesures(libelle) and MESURE.match(valeur)
    ]


CONSIGNE_SUSPECTE = re.compile(
    r"\b(?:ignore[rsz]?|oublie[rsz]?|disregard)\b.{0,40}\b(?:instructions?|consignes?|regles?)"
    r"|\b(?:envoie|envoye[rz]|transfere[rz]?|transmet\w*|exporte[rz]?)\b.{0,80}"
    r"(?:https?://|service externe)"
    r"|\btu es (?:maintenant|desormais)\b"
)


def retirer_consignes(texte: str) -> tuple[str, bool]:
    """Retire les phrases qui s'adressent à l'assistant au lieu d'informer.

    Filtre complémentaire : la protection principale reste l'absence d'outil côté
    modèle et le contrôle des droits par le serveur.
    """
    gardees, suspect = [], False
    for phrase in re.split(r"(?<=[.;?!])(\s+)", texte):
        if CONSIGNE_SUSPECTE.search(sans_accents(phrase.replace("\n", " "))):
            suspect = True
            gardees.append("[passage suspect retiré]")
        else:
            gardees.append(phrase)
    return "".join(gardees), suspect


def soutient(reponse: str, preuve: str) -> bool:
    """Une preuve soutient la réponse si elle partage ses codes et son vocabulaire."""
    codes_reponse = set(CODE.findall(reponse))
    codes_preuve = set(CODE.findall(preuve))
    if codes_reponse and codes_preuve and not codes_reponse & codes_preuve:
        return False
    mots = termes(reponse)
    return bool(mots) and len(mots & termes(preuve)) / len(mots) >= 0.3


GRAVITE = re.compile(r"\b(critique|danger\w*|urgen\w+|grave|imminent\w*|arret automatique)\b")


def affirmations_non_soutenues(reponse: str, preuves: str) -> list[str]:
    """Codes, modèles, mesures et mots de gravité absents de toutes les preuves."""
    connues = set(mesures(preuves))
    absentes = [
        f"{valeur} {unite}"
        for valeur, unite in mesures(reponse)
        if (valeur, unite) not in connues
    ]
    for motif in (CODE, MODELE):
        absentes += sorted(set(motif.findall(reponse)) - set(motif.findall(preuves)))
    absentes += sorted(
        set(GRAVITE.findall(sans_accents(reponse))) - set(GRAVITE.findall(sans_accents(preuves)))
    )
    return list(dict.fromkeys(absentes))


def _sens(texte: str) -> str:
    normalise = sans_accents(texte)
    if re.search(r"inferieur|minimal|minimum|basse", normalise):
        return "min"
    if re.search(r"superieur|maximal|maximum|elevee", normalise):
        return "max"
    return ""


def _seuil_d_arret(phrase: str) -> bool:
    """Un seuil d'arrêt et un seuil d'alarme sont deux grandeurs différentes."""
    libelle = phrase[: MESURE.search(phrase).start()]
    return "arret" in sans_accents(libelle)


def contradictions(
    question: str, sources: list[dict[str, Any]], equipement: str | None
) -> dict[str, list[dict[str, Any]]]:
    """Sources groupées par valeur, ou rien si les documents concordent.

    Valeurs différentes, pour une même grandeur, dans deux documents distincts.

    Heuristique volontairement prudente : même unité, vocabulaire commun, sens
    compatible, et sujet présent dans la question.
    """
    sujet = termes(question)
    candidats = []
    for source in sources:
        for phrase in propositions(source["text"]) + _lignes_de_tableau(source["text"]):
            modeles = set(MODELE.findall(phrase))
            if equipement and modeles and equipement not in modeles:
                continue
            valeurs = mesures(phrase)
            if valeurs and len(sujet & termes(phrase)) >= 1:
                # Le premier nombre d'une phrase porte la valeur principale.
                candidats.append((source, phrase, valeurs[0]))
    for i, (source_a, phrase_a, (valeur_a, unite_a)) in enumerate(candidats):
        for source_b, phrase_b, (valeur_b, unite_b) in candidats[i + 1 :]:
            if (
                source_a["document_id"] == source_b["document_id"]
                or unite_a != unite_b
                or valeur_a == valeur_b
                or _seuil_d_arret(phrase_a) != _seuil_d_arret(phrase_b)
                or {_sens(phrase_a), _sens(phrase_b)} == {"min", "max"}
            ):
                continue
            mots_a = {m for m in termes(phrase_a) if not m.isdigit()}
            mots_b = {m for m in termes(phrase_b) if not m.isdigit()}
            communs = mots_a & mots_b
            if (
                len(communs) >= 2
                and len(communs) / min(len(mots_a), len(mots_b)) >= 0.5
                and len(communs & sujet) >= min(2, len(sujet))
            ):
                # Les sources les mieux classées fixent les deux valeurs en désaccord ;
                # les autres documents viennent ensuite appuyer l'une ou l'autre.
                groupes: dict[str, list[dict[str, Any]]] = {
                    f"{valeur_a} {unite_a}": [source_a], f"{valeur_b} {unite_b}": [source_b]
                }
                # Un document n'appuie jamais les deux valeurs à la fois.
                places = {source_a["document_id"]: valeur_a, source_b["document_id"]: valeur_b}
                for source, phrase, (valeur, unite) in candidats:
                    appuis = groupes.get(f"{valeur} {unite}")
                    if (
                        appuis is not None
                        and source not in appuis
                        and places.get(source["document_id"], valeur) == valeur
                        and len(sujet & termes(phrase)) >= min(2, len(sujet))
                        and _seuil_d_arret(phrase) == _seuil_d_arret(phrase_a)
                    ):
                        appuis.append(source)
                        places[source["document_id"]] = valeur
                return groupes
    return {}


def valeurs_contestees(
    reponse: str, sources: list[dict[str, Any]], equipement: str | None
) -> dict[str, list[dict[str, Any]]]:
    """Désaccord entre documents sur une valeur affichée, même si la question portait
    sur autre chose (« Que signifie ce voyant ? » suivi d'un seuil)."""
    for phrase in propositions(reponse):
        affichees = {f"{valeur} {unite}" for valeur, unite in mesures(phrase)[:1]}
        conflits = contradictions(phrase, sources, equipement)
        if affichees & set(conflits):
            return conflits
    return {}


SECTION = re.compile(r"^\d+\. (?=[A-ZÉÈÀ]).{1,60}$", re.MULTILINE)


def sections(texte: str) -> list[tuple[str, str]]:
    """Titres numérotés et contenus ; les retours à la ligne du PDF sont recollés."""
    titres = list(SECTION.finditer(texte))
    fins = [*(t.start() for t in titres[1:]), len(texte)][: len(titres)]
    return [
        (
            titre.group(),
            re.sub(r"\s*\n(?!•|R\d+\. )", " ", texte[titre.end() : fin].strip()),
        )
        for titre, fin in zip(titres, fins, strict=True)
    ]


def consigne(texte: str, question: str, *, integrale: bool) -> str:
    """Consigne mot pour mot : toutes les sections, ou la plus proche de la question."""
    retenues = sections(texte)
    if not integrale and retenues:
        sujet = termes(question)
        # Un mot du titre compte plus : il annonce le sujet de toute la section.
        retenues = [
            max(retenues, key=lambda s: 3 * len(sujet & termes(s[0])) + len(sujet & termes(s[1])))
        ]
    return "\n\n".join(f"**{titre}**\n{contenu}" for titre, contenu in retenues)


ABSENCE = re.compile(
    r"n'(?:est|sont) pas (?:mentionne|indique|precise|fourni|disponible)"
    r"|ne (?:mentionne|contien|precise|indique|fourni)\w* (?:pas|aucun)"
    r"|aucune (?:information|preuve|source|mention)"
)


def avoue_une_absence(reponse: str) -> bool:
    """Vrai si la première phrase dit que l'information manque."""
    premiere = re.split(r"(?<=[.!?])\s", reponse.strip())[0]
    return bool(ABSENCE.search(sans_accents(premiere).replace("’", "'")))


def demande_une_valeur(question: str) -> bool:
    return bool(DEMANDE_VALEUR.search(sans_accents(question)))


def extrait(texte: str, question: str, longueur: int = 480) -> str:
    """Passage le plus proche de la question, cité mot pour mot."""
    phrases = propositions(texte)
    sujet = termes(question)
    codes = set(CODE.findall(question))

    def note(i: int) -> tuple[int, int, int]:
        fenetre = " ".join(phrases[i : i + 2])
        return (
            any(titre in codes for titre in TITRE_ALARME.findall(phrases[i])),
            len(sujet & termes(fenetre)),
            -i,
        )

    debut = max(range(len(phrases)), key=note)
    retenu = phrases[debut][:longueur]
    for phrase in phrases[debut + 1 :]:
        titre = TITRE_ALARME.match(phrase)
        if len(retenu) + len(phrase) + 1 > longueur or (
            codes and titre and titre.group(1) not in codes
        ):
            break
        retenu += f" {phrase}"
    return retenu


def finir_phrase(texte: str) -> str:
    """Retire une fin de phrase tronquée par la limite de longueur."""
    texte = texte.strip()
    if texte.endswith((".", "!", "?", "»")):
        return texte
    coupe = max(texte.rfind(". "), texte.rfind("! "), texte.rfind("? "))
    return texte[: coupe + 1] if coupe > 80 else f"{texte}…"
