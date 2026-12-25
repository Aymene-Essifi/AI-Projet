"""Page d'authentification : connexion et première visite."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import requests
import streamlit as st

# Mêmes règles que RegistrationRequest dans l'API, qui reste seule à décider.
IDENTIFIANT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+-]{2,127}")
LONGUEUR_MINIMALE = 12
LONGUEUR_MAXIMALE = 256
GROUPE_NOUVEAU_COMPTE = "grp_soustraitants"


def erreurs_inscription(
    identifiant: str, mot_de_passe: str, confirmation: str
) -> list[str]:
    erreurs = []
    if not IDENTIFIANT.fullmatch(identifiant):
        erreurs.append(
            "Identifiant : 3 à 128 caractères, sans espace ni accent. "
            "Il commence par une lettre ou un chiffre ; . _ @ + - sont acceptés ensuite."
        )
    if not LONGUEUR_MINIMALE <= len(mot_de_passe) <= LONGUEUR_MAXIMALE:
        erreurs.append(
            f"Mot de passe : de {LONGUEUR_MINIMALE} à {LONGUEUR_MAXIMALE} caractères."
        )
    if mot_de_passe != confirmation:
        erreurs.append("Les deux mots de passe sont différents.")
    return erreurs


def message_erreur(reponse: requests.Response) -> str:
    if reponse.status_code == 401:
        return "Identifiant ou mot de passe incorrect."
    if reponse.status_code == 409:
        return "Cet identifiant est déjà pris. Choisissez-en un autre ou connectez-vous."
    if reponse.status_code == 422:
        return "Identifiant ou mot de passe non accepté. Vérifiez votre saisie."
    if reponse.status_code == 429:
        return "Trop de tentatives. Patientez une minute, puis réessayez."
    return "Le service d'authentification est indisponible. Réessayez plus tard."


def _changer_de_vue(vue: str) -> None:
    st.session_state.vue_connexion = vue


def _ouvrir_session(
    appeler: Callable[..., requests.Response], chemin: str, corps: dict[str, Any]
) -> None:
    try:
        reponse = appeler("POST", chemin, json=corps, timeout=20)
        if not reponse.ok:
            st.error(message_erreur(reponse))
            return
        jeton = reponse.json()["access_token"]
        profil = appeler(
            "GET", "/auth/me", headers={"Authorization": f"Bearer {jeton}"}, timeout=20
        )
        profil.raise_for_status()
    except requests.RequestException:
        st.error("Le service ne répond pas. Réessayez dans quelques instants.")
        return
    etat = st.session_state
    etat.token = jeton
    etat.user_id = profil.json()["user_id"]
    etat.groupes = profil.json()["groups"]
    etat.premiere_visite = chemin == "/auth/register"
    etat.vue_connexion = "connexion"
    st.rerun()


def _formulaire_connexion(appeler: Callable[..., requests.Response]) -> None:
    with st.container(border=True):
        st.subheader("Se connecter")
        messages = st.container()
        with st.form("connexion", border=False):
            identifiant = st.text_input("Identifiant", autocomplete="username")
            mot_de_passe = st.text_input(
                "Mot de passe", type="password", autocomplete="current-password"
            )
            envoye = st.form_submit_button(
                "Se connecter", type="primary", width="stretch"
            )
        if envoye:
            with messages:
                if identifiant.strip() and mot_de_passe:
                    corps = {
                        "utilisateur": identifiant.strip(), "mot_de_passe": mot_de_passe
                    }
                    _ouvrir_session(appeler, "/auth/token", corps)
                else:
                    st.error("Saisissez votre identifiant et votre mot de passe.")
    st.write("Première visite ?")
    st.button(
        "Créer un compte",
        icon=":material/person_add:",
        width="stretch",
        on_click=_changer_de_vue,
        args=("inscription",),
    )


def _formulaire_inscription(appeler: Callable[..., requests.Response]) -> None:
    with st.container(border=True):
        st.subheader("Créer votre compte")
        messages = st.container()  # au-dessus du formulaire, toujours visible
        with st.form("inscription", border=False):
            identifiant = st.text_input(
                "Choisissez un identifiant",
                placeholder="prenom.nom",
                autocomplete="username",
            )
            mot_de_passe = st.text_input(
                f"Choisissez un mot de passe ({LONGUEUR_MINIMALE} caractères minimum)",
                type="password",
                autocomplete="new-password",
            )
            confirmation = st.text_input(
                "Confirmez le mot de passe",
                type="password",
                autocomplete="new-password",
            )
            st.caption(
                "Votre compte donne accès aux consignes de sécurité et de consignation. "
                "Les manuels des équipements et les tickets sont réservés aux techniciens."
            )
            envoye = st.form_submit_button(
                "Créer mon compte", type="primary", width="stretch"
            )
        if envoye:
            identifiant = identifiant.strip()
            erreurs = erreurs_inscription(identifiant, mot_de_passe, confirmation)
            with messages:
                if erreurs:
                    st.error("  \n".join(erreurs))
                else:
                    corps = {"utilisateur": identifiant, "mot_de_passe": mot_de_passe}
                    _ouvrir_session(appeler, "/auth/register", corps)
    st.write("Vous avez déjà un compte ?")
    st.button(
        "Se connecter",
        icon=":material/login:",
        width="stretch",
        on_click=_changer_de_vue,
        args=("connexion",),
    )


def page_connexion(appeler: Callable[..., requests.Response]) -> None:
    _, centre, _ = st.columns([1, 4, 1])
    with centre:
        st.title("MaintiDoc")
        st.write(
            "Assistant documentaire pour la maintenance des pompes et des compresseurs."
        )
        if st.session_state.pop("session_expiree", False):
            st.warning("Votre session a expiré. Reconnectez-vous.")
        if st.session_state.get("vue_connexion") == "inscription":
            _formulaire_inscription(appeler)
        else:
            _formulaire_connexion(appeler)
