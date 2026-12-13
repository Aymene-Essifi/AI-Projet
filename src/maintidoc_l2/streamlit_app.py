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

if not st.session_state.token:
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
            st.rerun()
        except requests.RequestException:
            st.error("Connexion impossible : vérifiez l’API et vos identifiants.")
    st.stop()

if st.button("Se déconnecter"):
    st.session_state.token = ""
    st.rerun()

question = st.text_area("Question de maintenance")
uploaded = st.file_uploader("Photo facultative", type=["jpg", "jpeg", "png", "webp"])
mode = st.radio(
    "Configuration de recherche",
    ["multimodal", "text_only"],
    format_func=lambda value: "Texte + images" if value == "multimodal" else "Texte seul",
    horizontal=True,
)

if st.button("Rechercher", type="primary"):
    if not question.strip() and uploaded is None:
        st.warning("Saisissez une question ou joignez une photo.")
    else:
        payload = {"question": question, "mode": mode, "limit": 5}
        if uploaded is not None:
            payload["photo_base64"] = base64.b64encode(uploaded.getvalue()).decode("ascii")
            payload["photo_media_type"] = uploaded.type
        try:
            response = requests.post(
                f"{API_URL}/ask",
                json=payload,
                headers={"Authorization": f"Bearer {st.session_state.token}"},
                timeout=120,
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
                    "clarification": "Clarification demandée",
                    "insufficient_evidence": "Preuve insuffisante",
                }
                st.success(status_labels.get(result["status"], result["status"]))
                if result.get("answer"):
                    st.write(result["answer"])
                if result.get("clarification_question"):
                    st.info(result["clarification_question"])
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
                if response.json()["count"] == 0:
                    st.info("Aucun résultat autorisé trouvé.")
        except requests.RequestException:
            st.error("La recherche a échoué. Vérifiez l’API et les services de données.")
