"""Tests EXE-228 — navigateur réel (Playwright/Chromium) : à la fin d'une
vérification, la fenêtre « Détail » liste les offres que la machine n'a pas pu
lire, avec leur lien, et je dis moi-même « ouverte » ou « fermée ».

Outillage de `test_exe225_verification_navigateur.py`. L'API tourne dans
l'interpréteur du test, qui remplace le point d'appel réseau du parcours et
`check_url` : aucun site n'est appelé. Une lecture retenue bloque jusqu'à ce que le
test la relâche.

Base : P, une ligne de « À postuler » non vérifiable dont la page de fin est
connue ; E, une ligne de « À étudier » non vérifiable dont la fin est inconnue (la
page ne répond pas) ; C, une candidature envoyée non vérifiable ; M, une ligne de
« À postuler » dont la fin est un mail ; O, une ligne de « À postuler » ouverte.
"""

from __future__ import annotations

import re
import sqlite3

import pytest
import requests
from playwright.sync_api import expect

from tests import test_exe211_a_postuler_navigateur as t211
from tests import test_exe224_sorties_navigateur as t224
from tests import test_exe225_verification_navigateur as t225

navigateur_env = t225.navigateur_env
navigateur = t225.navigateur
page = t225.page
front_url = t225.front_url
db_path = t225.db_path
horloge = t225.horloge

_profil = t211._profil
_sans_pieces = t211._sans_pieces
_bouton = t211._bouton
_ouvrir = t211._ouvrir
_ligne = t211._ligne

P, E, C, M, OUV = 9801, 9802, 9803, 9804, 9805
TITRES = {
    P: ("Développeur Laravel", "Sander"),
    E: ("Data scientist", "Datacorp"),
    C: ("Développeur Go", "Gopher"),
    M: ("Développeur Rust", "Ferris"),
    OUV: ("Développeur PHP", "Elephant"),
}
FIN_P = "https://carrieres.test/postuler/laravel"
VERIFIER = "Vérifier les offres"
SECTION = "À vérifier à la main"


def _url(oid: int) -> str:
    return f"https://annonce.test/{oid}"


# --- Le réseau ---------------------------------------------------------------


class Reseau(t225.Reseau):
    """P passe par une redirection vers sa page de fin, qui répond 500 ; C répond
    500 ; la page de E ne répond pas ; toute autre page répond 200."""

    def __init__(self) -> None:
        super().__init__()
        self.codes = {_url(C): 500}
        self.coupees = {_url(E)}

    def lire(self, adresse: str):
        if adresse in self.coupees:
            raise requests.exceptions.ConnectionError(f"coupée : {adresse}")
        rep = super().lire(adresse)
        if adresse == _url(P):
            rep.chaine = [(adresse, 302), (FIN_P, 500)]
        return rep


@pytest.fixture
def reseau(monkeypatch):
    import importlib

    import orchestrator.job_search.expiration.service as expiration_service

    r = Reseau()
    module = importlib.import_module("orchestrator.job_search.parcours.reseau")
    monkeypatch.setattr(module, "lire", r.lire)
    monkeypatch.setattr(module, "attendre", lambda secondes: None)
    monkeypatch.setattr(expiration_service, "check_url", r.check_url)
    yield r
    r.tout_relacher()


# --- La base --------------------------------------------------------------------


def _poser(db_path, oid, **autres):
    titre, entreprise = TITRES[oid]
    t224._offre(
        db_path, oid, title=titre, company=entreprise, source="manuel", **autres
    )


@pytest.fixture
def base(db_path, reseau, horloge):
    _poser(db_path, P)
    _poser(db_path, E, domain="data_science")
    _poser(db_path, C)
    t224._etat(db_path, C, "candidature_envoyee")
    _poser(db_path, M)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE offers SET url = 'mailto:jobs@ferris.test' WHERE id = ?", (M,)
        )
    _poser(db_path, OUV)
    return db_path


# --- Le navigateur ------------------------------------------------------------------


def _fenetre(page):
    return page.get_by_role("dialog", name="Vérification des offres")


def _titre_section(page):
    return _fenetre(page).get_by_role("heading", name=re.compile(f"^{SECTION}"))


def _lignes_section(page):
    return _fenetre(page).get_by_role("list", name=SECTION).locator("li")


def _ligne_section(page, oid: int):
    return _fenetre(page).locator(f'[aria-label="{SECTION}"] li[data-offer-id="{oid}"]')


def _cliquer(page, oid: int, verdict: str):
    bouton = _ligne_section(page, oid).get_by_role("button", name=verdict, exact=True)
    expect(bouton).to_be_visible()
    bouton.click()


def _finir(page):
    expect(_bouton(page, VERIFIER)).to_be_enabled(timeout=20000)


def _verifier(page):
    _bouton(page, VERIFIER).click()
    _finir(page)


def _ouvrir_detail(page):
    expect(_bouton(page, "Détail")).to_be_visible()
    _bouton(page, "Détail").click()
    expect(_fenetre(page)).to_be_visible()


@pytest.fixture
def fenetre(page, front_url, base, reseau):
    """Vérification terminée depuis « À postuler », fenêtre « Détail » ouverte."""
    _ouvrir(page, front_url)
    _verifier(page)
    _ouvrir_detail(page)
    return page


def _fermer_fenetre(page):
    _fenetre(page).get_by_role("button", name="Fermer", exact=True).click()
    expect(_fenetre(page)).to_have_count(0)


# --- L'écran ----------------------------------------------------------------------


class TestSection:
    def test_critere_20_trois_lignes(self, fenetre):
        expect(_titre_section(fenetre)).to_have_text(f"{SECTION} (3)")
        expect(_lignes_section(fenetre)).to_have_count(3)
        for oid in (P, E, C):
            titre, entreprise = TITRES[oid]
            ligne = _ligne_section(fenetre, oid)
            expect(ligne).to_contain_text(titre)
            expect(ligne).to_contain_text(entreprise)
        for oid in (M, OUV):
            expect(_ligne_section(fenetre, oid)).to_have_count(0)

    def test_critere_21_lien(self, fenetre):
        attendu = {P: FIN_P, E: _url(E), C: _url(C)}
        for oid, adresse in attendu.items():
            lien = _ligne_section(fenetre, oid).get_by_role(
                "link", name="Ouvrir l'annonce"
            )
            expect(lien).to_have_attribute("href", adresse)
            expect(lien).to_have_attribute("target", "_blank")

    def test_critere_22_boutons(self, fenetre):
        for oid in (P, E, C):
            ligne = _ligne_section(fenetre, oid)
            expect(
                ligne.get_by_role("button", name="Ouverte", exact=True)
            ).to_be_visible()
            expect(
                ligne.get_by_role("button", name="Fermée", exact=True)
            ).to_be_visible()


class TestGestes:
    def test_critere_23_fermee(self, fenetre):
        _cliquer(fenetre, P, "Fermée")
        expect(_ligne_section(fenetre, P)).to_have_count(0)
        expect(_titre_section(fenetre)).to_have_text(f"{SECTION} (2)")
        expect(_lignes_section(fenetre)).to_have_count(2)

    def test_critere_24_sortie_constatee(self, fenetre):
        expect(_ligne(fenetre, P)).to_have_count(1)
        _cliquer(fenetre, P, "Fermée")
        expect(_ligne_section(fenetre, P)).to_have_count(0)
        _fermer_fenetre(fenetre)
        expect(_ligne(fenetre, P)).to_have_count(0)
        sorties = fenetre.get_by_role("button", name=re.compile(r"^Sorties \("))
        expect(sorties).to_be_visible()
        sorties.click()
        sortie = fenetre.get_by_role("list", name="Sorties").locator(
            f'li[data-offer-id="{P}"]'
        )
        expect(sortie).to_contain_text("constaté par moi")

    def test_critere_25_ouverte(self, fenetre):
        _cliquer(fenetre, E, "Ouverte")
        expect(_ligne_section(fenetre, E)).to_have_count(0)
        _fermer_fenetre(fenetre)
        _bouton(fenetre, "À étudier (1)").click()
        expect(_ligne(fenetre, E)).to_have_count(1)
        expect(_ligne(fenetre, E)).not_to_contain_text("non vérifiable")

    def test_critere_26_tout_tranche(self, fenetre):
        for oid, verdict in ((P, "Fermée"), (E, "Ouverte"), (C, "Fermée")):
            _cliquer(fenetre, oid, verdict)
            expect(_ligne_section(fenetre, oid)).to_have_count(0)
        expect(_titre_section(fenetre)).to_have_count(0)
        expect(_fenetre(fenetre).get_by_role("list", name=SECTION)).to_have_count(0)


class TestAutres:
    def test_critere_27_pendant(self, page, front_url, base, reseau):
        _ouvrir(page, front_url)
        _verifier(page)
        reseau.retenir(C)
        _bouton(page, VERIFIER).click()
        reseau.atteinte(C)
        detail = page.get_by_role("button", name=re.compile(r"^Détail · "))
        expect(detail).to_be_visible()
        detail.click()
        expect(_fenetre(page)).to_contain_text("offres vérifiées")
        expect(_titre_section(page)).to_have_count(0)
        expect(_fenetre(page).get_by_role("list", name=SECTION)).to_have_count(0)
        reseau.tout_relacher()
        _finir(page)
        expect(_titre_section(page)).to_have_text(f"{SECTION} (3)")

    def test_critere_28_depuis_suivi(self, page, front_url, base, reseau):
        page.goto(f"{front_url}/?vue=suivi")
        expect(
            page.locator("tbody tr").filter(has_text="Développeur Go")
        ).to_be_visible()
        _verifier(page)
        _ouvrir_detail(page)
        expect(_titre_section(page)).to_have_text(f"{SECTION} (3)")
        expect(_lignes_section(page)).to_have_count(3)
