"""Page d'authentification, exécutée par Streamlit devant l'API réelle."""

from __future__ import annotations

from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from src.acces.acl import TokenService, UserDirectory
from src.acces.auth_store import L2AccountStore
from src.interface.api import ROOT, create_app
from src.interface.aide import equipements_accessibles
from src.interface.connexion import erreurs_inscription

MOT_DE_PASSE = "un-mot-de-passe-long"


@pytest.fixture
def page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    annuaire = UserDirectory(ROOT / "config" / "utilisateurs.yaml")
    comptes = L2AccountStore(tmp_path / "auth.sqlite3")
    jetons = TokenService(
        annuaire,
        secret="unit-test-authentication-secret-32-bytes",
        passwords={"tech_pompes": MOT_DE_PASSE},
        account_store=comptes,
    )
    client = TestClient(
        create_app(directory=annuaire, token_service=jetons, account_store=comptes)
    )

    def requete(methode: str, url: str, **options):
        options.pop("timeout", None)
        reponse = client.request(methode, "/" + url.split("/", 3)[3], **options)
        copie = requests.Response()
        copie.status_code, copie._content = reponse.status_code, reponse.content
        return copie

    monkeypatch.setattr(requests, "request", requete)
    monkeypatch.setattr(requests, "get", lambda url, **o: requete("GET", url, **o))
    return AppTest.from_file(
        str(ROOT / "src" / "interface" / "streamlit_app.py"), default_timeout=30
    ).run()


def bouton(page: AppTest, libelle: str):
    return next(b for b in page.button if b.label == libelle)


def inscrire(page: AppTest, identifiant: str, mot: str, confirmation: str) -> AppTest:
    bouton(page, "Créer un compte").click().run()
    for champ, valeur in zip(page.text_input, (identifiant, mot, confirmation), strict=True):
        champ.input(valeur)
    return bouton(page, "Créer mon compte").click().run()


def test_premiere_visite_puis_reconnexion(page: AppTest) -> None:
    inscrire(page, " nouveau.technicien ", MOT_DE_PASSE, MOT_DE_PASSE)
    assert not page.exception
    assert page.session_state.user_id == "nouveau.technicien"
    assert "Bienvenue nouveau.technicien" in page.success[0].value
    # L'accueil ne propose que des questions permises au nouveau compte.
    assert any("consigner" in b.label for b in page.button)
    assert not any("PMP-103" in b.label for b in page.button)

    bouton(page, "Se déconnecter").click().run()
    page.text_input[0].input("nouveau.technicien")
    page.text_input[1].input(MOT_DE_PASSE)
    bouton(page, "Se connecter").click().run()
    assert page.session_state.token
    assert not page.success


def test_un_technicien_garde_ses_exemples(page: AppTest) -> None:
    page.text_input[0].input("tech_pompes")
    page.text_input[1].input(MOT_DE_PASSE)
    bouton(page, "Se connecter").click().run()
    assert any("PMP-103" in b.label for b in page.button)


def test_aide_adaptee_aux_droits(page: AppTest) -> None:
    assert [e["Modèle"] for e in equipements_accessibles(["grp_pompes"])] == [
        "NV-P200", "NV-P300",
    ]
    assert equipements_accessibles(["grp_soustraitants"]) == []
    inscrire(page, "nouveau", MOT_DE_PASSE, MOT_DE_PASSE)
    bouton(page, "Aide").click().run()
    assert not page.exception
    textes = " ".join(m.value for m in page.markdown)
    assert "Lire le résultat" in textes and "Vos équipements" not in textes


def test_mauvais_mot_de_passe_et_champs_vides(page: AppTest) -> None:
    bouton(page, "Se connecter").click().run()
    assert "Saisissez" in page.error[0].value
    page.text_input[0].input("tech_pompes")
    page.text_input[1].input("faux")
    bouton(page, "Se connecter").click().run()
    assert page.error[0].value == "Identifiant ou mot de passe incorrect."
    assert not page.session_state.token


def test_identifiant_deja_pris(page: AppTest) -> None:
    inscrire(page, "TECH_POMPES", MOT_DE_PASSE, MOT_DE_PASSE)
    assert "déjà pris" in page.error[0].value
    assert not page.session_state.token


def test_session_expiree_ramene_a_la_connexion(page: AppTest) -> None:
    page.session_state.token = "jeton-perime"
    page.run()
    page.chat_input[0].set_value("Que signifie l'alarme A-201 ?").run()
    assert "expiré" in page.warning[0].value
    assert bouton(page, "Créer un compte")


@pytest.mark.parametrize(
    ("identifiant", "mot", "confirmation", "nombre"),
    [
        ("nouveau", MOT_DE_PASSE, MOT_DE_PASSE, 0),
        ("ab", MOT_DE_PASSE, MOT_DE_PASSE, 1),
        ("prénom nom", MOT_DE_PASSE, MOT_DE_PASSE, 1),
        ("nouveau", "court", "court", 1),
        ("nouveau", MOT_DE_PASSE, "autre", 1),
        ("", "", "x", 3),
    ],
)
def test_controles_de_saisie(identifiant, mot, confirmation, nombre) -> None:
    assert len(erreurs_inscription(identifiant, mot, confirmation)) == nombre
