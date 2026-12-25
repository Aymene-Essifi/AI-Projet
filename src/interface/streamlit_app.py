"""Interface MaintiDoc : question, réponse sourcée et validation des tickets."""

from __future__ import annotations

import base64
import os
from typing import Any

import requests
import streamlit as st

API_URL = os.getenv("MAINTIDOC_API_URL", "http://localhost:8000").rstrip("/")
STATUTS = {
    "answered": ("Réponse sourcée", "green", ":material/verified:"),
    "needs_clarification": ("Précision demandée", "orange", ":material/help:"),
    "abstained": ("Abstention", "gray", ":material/block:"),
    "ticket_proposed": ("Ticket à valider", "blue", ":material/assignment:"),
}
ETATS_TICKET = {
    "cree": ("Ticket créé", "green", ":material/task_alt:"),
    "refuse": ("Ticket refusé", "gray", ":material/cancel:"),
    "echec": ("Création non confirmée", "red", ":material/error:"),
}
ETAPES = {
    "verifier_acces": "Accès vérifié",
    "analyser_demande": "Demande analysée",
    "rechercher_sources": "Sources recherchées",
    "consulter_historique": "Service de maintenance consulté (MCP)",
    "construire_reponse": "Réponse construite",
    "verifier_reponse": "Preuves vérifiées",
    "preparer_ticket": "Brouillon préparé",
    "proposer_ticket": "Validation demandée",
    "nouvelle_validation": "Contenu modifié : nouvelle validation",
    "approbation": "Contenu approuvé",
    "ticket_refuse": "Ticket refusé",
    "creer_ticket": "Création demandée au serveur MCP",
    "repondre": "Réponse contrôlée et envoyée",
}
EXEMPLES = [
    "Que signifie l'alarme A-201 sur la pompe A ?",
    "Quel est le seuil d'alarme de température du palier de la pompe A ?",
    "Quel est l'historique récent de PMP-101 ?",
    "Crée un ticket pour contrôler les vibrations de PMP-103.",
]

st.set_page_config(
    page_title="MaintiDoc", page_icon=":material/build:", layout="centered"
)
etat = st.session_state
for cle, valeur in {"token": "", "user_id": "", "echanges": []}.items():
    etat.setdefault(cle, valeur)


class SessionExpiree(Exception):
    pass


def appeler(methode: str, chemin: str, **options: Any) -> requests.Response:
    entetes = {"Authorization": f"Bearer {etat.token}"} if etat.token else {}
    options.setdefault("timeout", 180)
    reponse = requests.request(methode, f"{API_URL}{chemin}", headers=entetes, **options)
    if reponse.status_code == 401 and etat.token:
        raise SessionExpiree
    return reponse


def detail(reponse: requests.Response) -> str:
    try:
        message = reponse.json().get("detail")
    except ValueError:
        message = None
    return message if isinstance(message, str) else "La demande n'a pas pu être traitée."


def deconnecter() -> None:
    etat.token, etat.user_id, etat.echanges = "", "", []


def page_connexion() -> None:
    st.title("MaintiDoc")
    st.write("Assistant documentaire pour la maintenance des pompes et des compresseurs.")
    connexion, inscription = st.tabs(["Se connecter", "Créer un compte"])
    with connexion, st.form("connexion"):
        utilisateur = st.text_input("Identifiant")
        mot_de_passe = st.text_input("Mot de passe", type="password")
        if st.form_submit_button("Se connecter", type="primary"):
            ouvrir_session(
                "/auth/token", {"utilisateur": utilisateur, "mot_de_passe": mot_de_passe}
            )
    with inscription, st.form("inscription"):
        st.caption("Un nouveau compte accède aux documents du groupe sous-traitants.")
        utilisateur = st.text_input("Nouvel identifiant")
        mot_de_passe = st.text_input(
            "Mot de passe (12 caractères minimum)", type="password"
        )
        confirmation = st.text_input("Confirmer le mot de passe", type="password")
        if st.form_submit_button("Créer mon compte"):
            if mot_de_passe != confirmation:
                st.error("Les mots de passe ne correspondent pas.")
            else:
                ouvrir_session(
                    "/auth/register",
                    {"utilisateur": utilisateur, "mot_de_passe": mot_de_passe},
                )


def ouvrir_session(chemin: str, corps: dict[str, str]) -> None:
    try:
        reponse = appeler("POST", chemin, json=corps, timeout=20)
    except requests.RequestException:
        st.error("Le service ne répond pas. Vérifiez que l'API est lancée.")
        return
    if not reponse.ok:
        st.error(detail(reponse))
        return
    etat.token = reponse.json()["access_token"]
    etat.user_id = reponse.json().get("user_id", corps["utilisateur"])
    st.rerun()


@st.cache_data(ttl=600, show_spinner=False, max_entries=50)
def telecharger(chemin: str, _token: str, utilisateur: str) -> bytes | None:
    """Le nom d'utilisateur fait partie de la clé : pas de partage entre comptes."""
    reponse = requests.get(
        f"{API_URL}{chemin}", headers={"Authorization": f"Bearer {_token}"}, timeout=30
    )
    return reponse.content if reponse.ok else None


@st.cache_data(ttl=600, show_spinner=False, max_entries=50)
def rendre_page(document: str, page: int, _token: str, utilisateur: str) -> bytes | None:
    import pymupdf

    contenu = telecharger(f"/documents/{document}", _token, utilisateur)
    if contenu is None:
        return None
    with pymupdf.open(stream=contenu, filetype="pdf") as pdf:
        return pdf[page - 1].get_pixmap(dpi=110).tobytes("png")


def afficher_sources(reponse: dict[str, Any], numero: int) -> None:
    if not reponse["citations"]:
        return
    st.markdown("**Sources**")
    par_cle = {
        (r["document_id"], r["page"], r["element_id"]): r for r in reponse["results"]
    }
    for rang, citation in enumerate(reponse["citations"]):
        cle = (citation["document_id"], citation["page"], citation["element_id"])
        source = par_cle.get(cle, {})
        with st.expander(
            f"{citation['document_id']}, page {citation['page']}",
            icon=":material/description:",
        ):
            st.caption(f"Version {citation['version']} · élément {citation['element_id']}")
            if source.get("text"):
                st.text(source["text"])
            if st.toggle("Voir la page", key=f"page-{numero}-{rang}"):
                image = rendre_page(
                    citation["document_id"], citation["page"], etat.token, etat.user_id
                )
                if image:
                    st.image(image)
                else:
                    st.warning("Page indisponible.")
    figure = next(
        (r for r in reponse["results"] if r["element_type"] == "figure" and r["asset_url"]),
        None,
    )
    if figure and reponse["status"] == "answered":
        with st.expander(
            f"Figure associée : {figure['document_id']}, page {figure['page']}",
            icon=":material/image:",
        ):
            image = telecharger(figure["asset_url"], etat.token, etat.user_id)
            if image:
                st.image(image)


def afficher_ticket(reponse: dict[str, Any], numero: int) -> None:
    action = reponse["proposed_action"]
    if action["etat"] != "en_attente":
        libelle, couleur, icone = ETATS_TICKET[action["etat"]]
        st.badge(libelle, color=couleur, icon=icone)
        with st.container(border=True):
            if action["ticket_id"]:
                st.markdown(f"**{action['ticket_id']}**")
            st.text(f"{action['equipment_id']} : {action['title']}")
            st.text(action["description"])
        return
    # Le compteur d'étapes force un formulaire neuf à chaque nouvelle version.
    version = len(reponse["execution"]["etapes"])
    with st.form(f"ticket-{numero}-{version}"):
        st.markdown(f"**Brouillon de ticket pour {action['equipment_id']}**")
        titre = st.text_input("Titre", action["title"], max_chars=200)
        description = st.text_area(
            "Description", action["description"], height=160, max_chars=4000
        )
        st.caption("Si vous modifiez le contenu, une nouvelle validation sera demandée.")
        gauche, droite = st.columns(2)
        approuver = gauche.form_submit_button(
            "Approuver et créer", type="primary", width="stretch"
        )
        refuser = droite.form_submit_button("Refuser", width="stretch")
    if approuver or refuser:
        corps = {"approuve": approuver, "title": titre, "description": description}
        if refuser:
            corps.update(title=action["title"], description=action["description"])
        resultat = appeler(
            "POST", f"/tickets/{reponse['demande_id']}/decision", json=corps
        )
        if resultat.ok:
            etat.echanges[numero]["reponse"] = resultat.json()
            st.rerun()
        st.error(detail(resultat))


def afficher_reponse(reponse: dict[str, Any], numero: int) -> None:
    ticket = reponse["proposed_action"]
    if not ticket or ticket["etat"] == "en_attente":
        libelle, couleur, icone = STATUTS[reponse["status"]]
        st.badge(libelle, color=couleur, icon=icone)
    st.markdown(reponse["answer"].replace("\n", "  \n"))
    if reponse["clarification_question"]:
        st.info(reponse["clarification_question"], icon=":material/help:")
    if ticket:
        afficher_ticket(reponse, numero)
    if reponse["historique"]:
        st.markdown("**Interventions passées**")
        st.dataframe(
            [
                {
                    "Date": i["date_intervention"], "Repère": i["repere"],
                    "Alarme": i["code_alarme"] or "-", "Résumé": i["resume"],
                }
                for i in reponse["historique"]
            ],
            hide_index=True,
        )
    if reponse["tickets_ouverts"]:
        st.markdown("**Tickets ouverts**")
        st.dataframe(
            [
                {
                    "Ticket": t["ticket_id"], "Titre": t["title"],
                    "Description": t["description"], "Créé le": t["cree_le"][:10],
                }
                for t in reponse["tickets_ouverts"]
            ],
            hide_index=True,
        )
    if reponse["observations"]:
        st.markdown("**Observé sur la photo**")
        for observation in reponse["observations"]:
            st.text(observation)
    if reponse["uncertainties"]:
        st.markdown("**À confirmer**")
        for incertitude in reponse["uncertainties"]:
            st.text(f"• {incertitude}")
    afficher_sources(reponse, numero)
    execution = reponse["execution"]
    with st.expander("Déroulé du traitement", icon=":material/account_tree:"):
        st.caption(
            f"{execution['duree_s']:.1f} s · {len(execution['appels_modele'])} appel(s) "
            f"au modèle · {len(execution['appels_mcp'])} appel(s) MCP"
        )
        for etape in execution["etapes"]:
            st.text(f"✓ {ETAPES.get(etape, etape)}")


def barre_laterale() -> str:
    with st.sidebar:
        st.header("MaintiDoc")
        st.write(f"Connecté : **{etat.user_id}**")
        try:
            sante = requests.get(f"{API_URL}/health", timeout=5).json()
            pret = sante.get("agent") == "pret"
        except (requests.RequestException, ValueError):
            pret = False
        st.badge(
            "Assistant prêt" if pret else "Assistant en cours de chargement",
            color="green" if pret else "orange",
        )
        mode = st.radio(
            "Recherche",
            ["multimodal", "text_only"],
            format_func={"multimodal": "Texte et images", "text_only": "Texte seul"}.get,
        )
        with st.expander("Ajouter un PDF"):
            fichier = st.file_uploader("PDF technique (20 Mo maximum)", type=["pdf"])
            if fichier and st.button("Indexer le document"):
                with st.spinner("Indexation en cours..."):
                    reponse = appeler(
                        "POST",
                        "/documents/upload",
                        files={"file": (fichier.name, fichier.getvalue(), "application/pdf")},
                    )
                if reponse.ok:
                    st.success(f"{reponse.json()['pages']} page(s) indexée(s).")
                else:
                    st.error(detail(reponse))
        if st.button("Nouvelle conversation", width="stretch"):
            etat.echanges = []
            st.rerun()
        if st.button("Se déconnecter", width="stretch"):
            deconnecter()
            st.rerun()
        st.caption(
            "Aide documentaire sur des données fictives. MaintiDoc ne remplace ni les "
            "procédures de sécurité ni un technicien habilité."
        )
    return mode


def page_principale() -> None:
    mode = barre_laterale()
    question, photo = None, None
    if not etat.echanges:
        st.title("Que voulez-vous vérifier ?")
        st.write("Posez une question ou joignez la photo d'un panneau de commande.")
        for exemple in EXEMPLES:
            if st.button(exemple, width="stretch"):
                question = exemple
    for numero, echange in enumerate(etat.echanges):
        with st.chat_message("user"):
            st.text(echange["question"] or "Photo envoyée")
            if echange["photo"]:
                st.image(echange["photo"], width=320)
        with st.chat_message("assistant", avatar=":material/build:"):
            afficher_reponse(echange["reponse"], numero)
    saisie = st.chat_input(
        "Votre question de maintenance",
        accept_file=True,
        file_type=["jpg", "jpeg", "png", "webp"],
        max_chars=4000,
    )
    if saisie:
        question, photo = saisie.text, (saisie.files or [None])[0]
    if question is None:
        return
    with st.chat_message("user"):
        st.text(question or "Photo envoyée")
    corps: dict[str, Any] = {"question": question, "mode": mode}
    if photo:
        corps["photo_base64"] = base64.b64encode(photo.getvalue()).decode("ascii")
        corps["photo_media_type"] = photo.type
    with st.chat_message("assistant", avatar=":material/build:"):
        with st.spinner("Recherche et vérification des sources (60 s maximum)..."):
            reponse = appeler("POST", "/ask", json=corps)
        if not reponse.ok:
            st.error(detail(reponse))
            return
    etat.echanges.append(
        {
            "question": question,
            "photo": photo.getvalue() if photo else None,
            "reponse": reponse.json(),
        }
    )
    st.rerun()


try:
    if etat.token:
        page_principale()
    else:
        page_connexion()
except SessionExpiree:
    deconnecter()
    st.warning("Votre session a expiré. Reconnectez-vous.")
except requests.RequestException:
    st.error("Le service ne répond pas. Vérifiez que l'API est lancée, puis réessayez.")
