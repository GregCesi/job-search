"""Tests EXE-233, critères 7 et 8 — navigateur réel (Playwright/Chromium) : dans
« Déjà vérifiées », la ligne d'une offre « non vérifiable » dit sa cause, et celle
d'une offre ouverte n'en dit aucune.

Outillage de tests/test_exe225_verification_navigateur.py : l'API tourne dans
l'interpréteur du test, qui simule le point d'appel réseau du parcours,
`check_url`, l'horloge et le lancement des navigateurs du parcours. Aucun site
n'est appelé.

Base : deux lignes de « À postuler ». La première est ouverte ; la page de la
seconde est refusée par un contrôle anti-robot au programme et aux deux
navigateurs (le témoin de tests/test_exe232_causes.py).
"""

from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest
from playwright.sync_api import expect

from tests import test_exe224_sorties_navigateur as t224
from tests import test_exe225_verification_navigateur as t225n
from tests import test_exe227_navigateur_lecture as t227
from tests import test_exe232_causes as t232

navigateur_env = t224.navigateur_env
navigateur = t224.navigateur
page = t224.page
front_url = t224.front_url
db_path = t224.db_path
_profil = t225n._profil
_sans_pieces = t225n._sans_pieces
horloge = t225n.horloge

OUVERTE, BLOQUEE = 9531, 9532
TITRES = {
    OUVERTE: ("Data engineer", "Dataroots"),
    BLOQUEE: ("Développeur Python", "Sia"),
}


def _url(oid: int) -> str:
    return f"https://annonce.test/{oid}"


class Reseau(t225n.Reseau):
    """Toute page répond 200, sauf celle de l'offre bloquée : 403 et la page d'un
    contrôle anti-robot."""

    def __init__(self) -> None:
        super().__init__()
        self.codes = {_url(BLOQUEE): 403}

    def lire(self, adresse: str):
        if adresse == _url(BLOQUEE):
            return SimpleNamespace(chaine=[(adresse, 403)], texte=t232.UN_INSTANT)
        return super().lire(adresse)


@pytest.fixture
def reseau(monkeypatch, tmp_path):
    t227.poser_listes(tmp_path, monkeypatch, fenetre_visible=["*"], a_la_main=[])
    r = Reseau()
    module = importlib.import_module("orchestrator.job_search.parcours.reseau")
    monkeypatch.setattr(module, "lire", r.lire)
    monkeypatch.setattr(module, "attendre", lambda secondes: None)
    navs = t232._bloquee(_url(BLOQUEE))
    monkeypatch.setattr(module, "lancer", navs.lancer, raising=False)
    monkeypatch.setattr(t225n.expiration_service, "check_url", r.check_url)
    yield r
    r.tout_relacher()


@pytest.fixture
def base(db_path, reseau, horloge):
    for oid in (OUVERTE, BLOQUEE):
        titre, entreprise = TITRES[oid]
        t224._offre(db_path, oid, title=titre, company=entreprise, source="manuel")
    return db_path


@pytest.fixture
def verifiees(page, front_url, base):
    t225n._ouvrir(page, front_url)
    t225n._lancer(page)
    t225n._finir(page)
    t225n._ouvrir_detail(page, "Détail")
    expect(t225n._lignes(page)).to_have_count(2)
    return t225n._fenetre(page).get_by_role("list", name="Déjà vérifiées")


def _ligne(liste, oid: int):
    return liste.locator(f"li[data-offer-id='{oid}']")


class TestCause:
    def test_critere_07_controle_anti_robot(self, verifiees):
        ligne = _ligne(verifiees, BLOQUEE)
        expect(ligne).to_have_count(1)
        expect(ligne).to_contain_text("non vérifiable")
        expect(ligne).to_contain_text("contrôle anti-robot")
        texte = ligne.inner_text()
        assert texte.index("non vérifiable") < texte.index("contrôle anti-robot")

    def test_critere_08_ouverte_sans_cause(self, verifiees):
        ligne = _ligne(verifiees, OUVERTE)
        expect(ligne).to_have_count(1)
        expect(ligne).to_contain_text("ouverte")
        expect(ligne.locator("span")).to_have_count(2)
        expect(ligne).not_to_contain_text("contrôle anti-robot")
