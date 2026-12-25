"""Aide affichée dans l'interface, adaptée aux droits du compte."""

from __future__ import annotations

from pathlib import Path

import streamlit as st
import yaml

EQUIPEMENTS = Path(__file__).resolve().parents[2] / "config" / "equipements.yaml"


def equipements_accessibles(groupes: list[str]) -> list[dict[str, str]]:
    liste = yaml.safe_load(EQUIPEMENTS.read_text(encoding="utf-8"))["equipements"]
    return [
        {
            "Équipement": e["designation"],
            "Modèle": e["equipement_id"],
            "Repères": ", ".join(e["reperes"]),
        }
        for e in liste
        if set(groupes) & set(e["groupes"])
    ]


@st.dialog("Bien utiliser MaintiDoc", width="large")
def afficher_aide(groupes: list[str]) -> None:
    equipements = equipements_accessibles(groupes)
    st.markdown("**Poser une question précise**")
    if equipements:
        st.markdown(
            "Indiquez l'équipement, puis le code d'alarme ou la grandeur recherchée.\n\n"
            "| Trop vague | Mieux |\n|---|---|\n"
            "| C'est quoi ce voyant ? | Que signifie l'alarme A-202 sur la pompe A ? |\n"
            "| La pompe chauffe | Quel est le seuil d'alarme de température du palier "
            "de la pompe A ? |\n"
            "| Il y a une fuite | Crée un ticket pour la fuite d'huile de PMP-101 |"
        )
        st.markdown("**Vos équipements**")
        st.dataframe(equipements, hide_index=True)
        st.markdown("**Joindre une photo**")
        st.write(
            "Photographiez de face, avec la plaque signalétique et le code d'alarme "
            "lisibles. Une image floue entraîne une demande de précision."
        )
    else:
        st.write(
            "Votre compte couvre la sécurité, la consignation et le redémarrage après un "
            "arrêt d'urgence. Nommez l'opération ou le document concerné."
        )
    st.markdown("**Lire le résultat**")
    st.markdown(
        "- **Réponse sourcée** : ouvrez les sources pour vérifier le passage.\n"
        "- **Précision demandée** : il manque une information, ou les documents se "
        "contredisent.\n"
        "- **Abstention** : aucune source accessible, ou accès non autorisé.\n"
        "- **À confirmer** : lisez toujours ces points avant d'intervenir."
    )
    st.write(
        "Une réponse rédigée peut prendre jusqu'à une minute. Aucun ticket n'est créé "
        "sans votre approbation."
    )
