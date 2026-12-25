from __future__ import annotations

import base64
import os

import requests
import streamlit as st


API_URL = os.getenv("MAINTIDOC_API_URL", "http://localhost:8000").rstrip("/")

st.set_page_config(page_title="MaintiDoc — Recherche", page_icon="🔧", layout="wide")
st.title("MaintiDoc")
st.caption("Recherche documentaire multimodale — corpus synthétique pédagogique")

if "token" not in st.session_state:
    st.session_state.token = ""
if "user_id" not in st.session_state:
    st.session_state.user_id = ""

if not st.session_state.token:
    login_tab, registration_tab = st.tabs(["Se connecter", "Créer un compte"])
    with login_tab:
        with st.form("login"):
            user = st.text_input("Identifiant")
            password = st.text_input("Mot de passe", type="password")
            submitted = st.form_submit_button("Se connecter")
        if submitted:
            try:
                response = requests.post(
                    f"{API_URL}/auth/token",
                    json={"utilisateur": user, "mot_de_passe": password},
                    timeout=15,
                )
                response.raise_for_status()
                st.session_state.token = response.json()["access_token"]
                st.session_state.user_id = user
                st.rerun()
            except requests.RequestException:
                st.error("Connexion impossible : vérifiez l’API et vos identifiants.")
    with registration_tab:
        st.info(
            "Un nouveau compte reçoit un accès limité aux documents du groupe "
            "sous-traitants."
        )
        with st.form("registration"):
            new_user = st.text_input("Nouvel identifiant")
            new_password = st.text_input(
                "Mot de passe (12 caractères minimum)",
                type="password",
            )
            confirmation = st.text_input(
                "Confirmer le mot de passe",
                type="password",
            )
            create_account = st.form_submit_button("Créer mon compte")
        if create_account:
            if new_password != confirmation:
                st.error("Les mots de passe ne correspondent pas.")
            else:
                try:
                    response = requests.post(
                        f"{API_URL}/auth/register",
                        json={
                            "utilisateur": new_user,
                            "mot_de_passe": new_password,
                        },
                        timeout=15,
                    )
                    response.raise_for_status()
                    registration = response.json()
                    st.session_state.token = registration["access_token"]
                    st.session_state.user_id = registration["user_id"]
                    st.rerun()
                except requests.HTTPError as exc:
                    detail = exc.response.json().get(
                        "detail",
                        "Vérifiez les informations saisies.",
                    )
                    st.error(f"Création du compte impossible : {detail}")
                except requests.RequestException:
                    st.error("Création impossible : vérifiez la disponibilité de l’API.")
    st.stop()

if not st.session_state.user_id:
    try:
        profile_response = requests.get(
            f"{API_URL}/auth/me",
            headers={"Authorization": f"Bearer {st.session_state.token}"},
            timeout=15,
        )
        if profile_response.status_code == 401:
            st.session_state.token = ""
            st.error("Session expirée. Veuillez vous reconnecter.")
            st.rerun()
        profile_response.raise_for_status()
        st.session_state.user_id = profile_response.json()["user_id"]
    except requests.RequestException:
        st.error("Impossible de charger votre profil. Vérifiez que l’API est disponible.")
        st.stop()

st.subheader(f"Bonjour, {st.session_state.user_id}")

if st.button("Se déconnecter"):
    st.session_state.token = ""
    st.session_state.user_id = ""
    st.rerun()

question = st.text_area("Question de maintenance")
uploaded_pdf = st.file_uploader("Ajouter un PDF technique facultatif", type=["pdf"])
uploaded = st.file_uploader("Photo facultative", type=["jpg", "jpeg", "png", "webp"])
mode = st.radio(
    "Configuration de recherche",
    ["multimodal", "text_only"],
    format_func=lambda value: "Texte + images" if value == "multimodal" else "Texte seul",
    horizontal=True,
)

if st.button("Rechercher", type="primary"):
    if not question.strip() and uploaded is None and uploaded_pdf is None:
        st.warning("Saisissez une question ou joignez une photo ou un PDF.")
    else:
        try:
            headers = {"Authorization": f"Bearer {st.session_state.token}"}
            if uploaded_pdf is not None:
                upload_response = requests.post(
                    f"{API_URL}/documents/upload",
                    files={
                        "file": (
                            uploaded_pdf.name,
                            uploaded_pdf.getvalue(),
                            "application/pdf",
                        )
                    },
                    headers=headers,
                    timeout=180,
                )
                if upload_response.status_code == 401:
                    st.session_state.token = ""
                    st.error("Session expirée. Veuillez vous reconnecter.")
                    st.stop()
                upload_response.raise_for_status()
                uploaded_document = upload_response.json()
                st.success(
                    f"PDF indexé : {uploaded_document['document_id']} "
                    f"({uploaded_document['pages']} pages, "
                    f"{uploaded_document['elements_indexed']} éléments)."
                )
                if not question.strip() and uploaded is None:
                    st.info("Le PDF est indexé. Saisissez une question pour continuer.")
                    st.stop()

            payload = {"question": question, "mode": mode, "limit": 5}
            if uploaded is not None:
                payload["photo_base64"] = base64.b64encode(uploaded.getvalue()).decode("ascii")
                payload["photo_media_type"] = uploaded.type
            response = requests.post(
                f"{API_URL}/ask",
                json=payload,
                headers=headers,
                timeout=180,
            )
            if response.status_code == 401:
                st.session_state.token = ""
                st.error("Session expirée. Veuillez vous reconnecter.")
            else:
                response.raise_for_status()
                result = response.json()
                st.subheader("Réponse")
                status_labels = {
                    "answered": "Réponse fondée sur les sources",
                    "needs_clarification": "Précision demandée",
                    "abstained": "Abstention : preuves insuffisantes",
                    "ticket_proposed": "Ticket proposé — non créé",
                }
                show_status = (
                    st.success if result["status"] == "answered" else st.warning
                )
                show_status(status_labels.get(result["status"], result["status"]))
                if result.get("answer"):
                    st.write(result["answer"])
                if result.get("clarification_question"):
                    st.info(result["clarification_question"])
                if result.get("uncertainties"):
                    st.markdown("**Incertitudes signalées**")
                    for uncertainty in result["uncertainties"]:
                        st.write(f"- {uncertainty}")
                citations = result.get("citations", [])
                if citations:
                    st.markdown("**Citations vérifiables**")
                    for citation in citations:
                        st.write(
                            f"- `{citation['document_id']}` — "
                            f"page {citation['page']} — "
                            f"élément `{citation['element_id']}` "
                            f"(version {citation['version']})"
                        )
                st.subheader("Preuves récupérées")
                for rank, item in enumerate(result["results"], start=1):
                    with st.container(border=True):
                        st.subheader(
                            f"{rank}. {item['document_id']} — page {item['page']} "
                            f"({item['element_type']})"
                        )
                        st.caption(
                            f"Équipement : {item['equipment_id'] or 'générique'} · "
                            f"Score RRF : {item['score']:.4f}"
                        )
                        st.write(item["text"] or "Élément visuel sans extrait textuel.")
                        if item.get("asset_url"):
                            asset = requests.get(
                                f"{API_URL}{item['asset_url']}",
                                headers={"Authorization": f"Bearer {st.session_state.token}"},
                                timeout=30,
                            )
                            asset.raise_for_status()
                            st.image(asset.content, caption="Figure du document source")
                if not result["results"]:
                    st.info("Aucun résultat autorisé trouvé.")
        except requests.RequestException:
            st.error("La recherche a échoué. Vérifiez l’API et les services de données.")
