"""Tests EXE-225 — navigateur réel (Playwright/Chromium) : pendant « Vérifier les
offres », un bouton « Détail » ouvre une fenêtre qui dit où en est la vérification
et ce qui est déjà fait.

Outillage de `test_exe224_sorties_navigateur.py`. L'API tourne dans l'interpréteur
du test (H8), qui remplace le point d'appel réseau du parcours
(`parcours.reseau.lire`), `check_url` et l'horloge de la vérification. Une lecture
retenue bloque jusqu'à ce que le test la relâche : aucun site n'est appelé.

Base : 4 offres, dans cet ordre, une ligne de « À postuler » dont l'annonce est
fermée, une ligne de « À étudier » ouverte, une candidature envoyée ouverte, une
candidature envoyée non vérifiable. La lecture de la troisième est retenue.
"""

from __future__ import annotations

import importlib
import re
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from playwright.sync_api import expect

import orchestrator.job_search.expiration.service as expiration_service
from tests import test_exe211_a_postuler_navigateur as t211
from tests import test_exe224_sorties_navigateur as t224

navigateur_env = t224.navigateur_env
navigateur = t224.navigateur
page = t224.page
front_url = t224.front_url
db_path = t224.db_path

_profil = t211._profil
_sans_pieces = t211._sans_pieces
_bouton = t211._bouton
_ouvrir = t211._ouvrir

POSTULER, ETUDIER, ENVOYEE, MUETTE, ECARTEE = 9501, 9502, 9503, 9504, 9505
ORDRE = [POSTULER, ETUDIER, ENVOYEE, MUETTE]
TITRES = {
    POSTULER: ("Développeur Laravel", "Sander"),
    ETUDIER: ("Data scientist", "Datacorp"),
    ENVOYEE: ("Développeur Go", "Gopher"),
    MUETTE: ("Développeur Rust", "Ferris"),
    ECARTEE: ("Développeur PHP", "Elephant"),
}
ATTENTE_MAX = 30
VERIFIER = "Vérifier les offres"
EN_COURS = "Vérification en cours…"


def _url(oid: int) -> str:
    return f"https://annonce.test/{oid}"


# --- Le réseau et l'horloge ------------------------------------------------


class Reseau:
    """Toute page répond 200 ; la première est fermée (404), la quatrième ne se
    vérifie pas (500). Une adresse retenue attend d'être relâchée."""

    def __init__(self) -> None:
        self.codes = {_url(POSTULER): 404, _url(MUETTE): 500}
        self.portes: dict[str, tuple[threading.Event, threading.Event]] = {}
        self.panne: str | None = None

    def retenir(self, oid: int) -> None:
        self.portes[_url(oid)] = (threading.Event(), threading.Event())

    def atteinte(self, oid: int) -> None:
        assert self.portes[_url(oid)][0].wait(ATTENTE_MAX), oid

    def relacher(self, oid: int) -> None:
        self.portes[_url(oid)][1].set()

    def tout_relacher(self) -> None:
        for _, relache in self.portes.values():
            relache.set()

    def lire(self, adresse: str):
        porte = self.portes.get(adresse)
        if porte is not None:
            porte[0].set()
            porte[1].wait(ATTENTE_MAX)
        return SimpleNamespace(
            chaine=[(adresse, self.codes.get(adresse, 200))],
            texte="<html><title>Offre</title></html>",
        )

    def check_url(self, url: str):
        if url == self.panne:
            self.panne = None
            raise RuntimeError("panne du lecteur")
        return 200, datetime.now(timezone.utc).isoformat()


class Horloge:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def reseau(monkeypatch):
    r = Reseau()
    module = importlib.import_module("orchestrator.job_search.parcours.reseau")
    monkeypatch.setattr(module, "lire", r.lire)
    monkeypatch.setattr(module, "attendre", lambda secondes: None)
    monkeypatch.setattr(expiration_service, "check_url", r.check_url)
    yield r
    r.tout_relacher()


@pytest.fixture
def horloge(monkeypatch):
    """L'horloge simulée, et un avancement neuf pour chaque test."""
    h = Horloge()
    try:
        avancement = importlib.import_module(
            "orchestrator.job_search.expiration.avancement"
        )
        verification = importlib.import_module("api.verification")
    except ModuleNotFoundError:  # code d'avant le ticket : rien à remplacer
        return h
    monkeypatch.setattr(avancement, "horloge", h)
    monkeypatch.setattr(verification, "AVANCEMENT", avancement.Avancement())
    return h


# --- La base ----------------------------------------------------------------


def _poser(db_path, oid, **autres):
    titre, entreprise = TITRES[oid]
    t224._offre(
        db_path, oid, title=titre, company=entreprise, source="manuel", **autres
    )


@pytest.fixture
def base(db_path, reseau, horloge):
    _poser(db_path, POSTULER)
    _poser(db_path, ETUDIER, domain="data_science")
    _poser(db_path, ENVOYEE)
    t224._etat(db_path, ENVOYEE, "candidature_envoyee")
    _poser(db_path, MUETTE)
    t224._etat(db_path, MUETTE, "candidature_envoyee")
    return db_path


# --- Le navigateur ------------------------------------------------------------


def _detail(page):
    return page.get_by_role("button", name=re.compile(r"^Détail"))


def _fenetre(page):
    return page.get_by_role("dialog", name="Vérification des offres")


def _lignes(page):
    return _fenetre(page).get_by_role("list", name="Déjà vérifiées").locator("li")


def _lancer(page):
    _bouton(page, VERIFIER).click()


def _finir(page):
    expect(_bouton(page, VERIFIER)).to_be_enabled(timeout=20000)


@pytest.fixture
def en_cours(page, front_url, base, reseau):
    """La vérification lancée depuis « À postuler », troisième lecture retenue."""
    reseau.retenir(ENVOYEE)
    _ouvrir(page, front_url)
    _lancer(page)
    reseau.atteinte(ENVOYEE)
    yield page
    reseau.tout_relacher()
    _finir(page)


def _ouvrir_detail(page, nom="Détail · 2 / 4"):
    expect(_bouton(page, nom)).to_be_visible()
    _bouton(page, nom).click()
    expect(_fenetre(page)).to_be_visible()


# --- L'écran -------------------------------------------------------------------


class TestPendant:
    def test_critere_17_pas_de_detail_avant(self, page, front_url, base):
        _ouvrir(page, front_url)
        expect(_bouton(page, VERIFIER)).to_be_visible()
        expect(_detail(page)).to_have_count(0)

    def test_critere_18_detail_a_cote(self, en_cours):
        expect(_bouton(en_cours, EN_COURS)).to_be_disabled()
        expect(_bouton(en_cours, "Détail · 2 / 4")).to_be_visible()

    def test_critere_19_fenetre(self, en_cours):
        _ouvrir_detail(en_cours)
        expect(_fenetre(en_cours)).to_contain_text("2 sur 4 offres vérifiées")

    def test_critere_20_en_cours(self, en_cours):
        _ouvrir_detail(en_cours)
        expect(_fenetre(en_cours)).to_contain_text("En cours : Développeur Go · Gopher")

    def test_critere_21_a_verifier(self, en_cours):
        _ouvrir_detail(en_cours)
        expect(_fenetre(en_cours)).to_contain_text(
            "À vérifier : 1 ligne de À postuler, 1 ligne de À étudier, "
            "2 candidatures en cours"
        )
        expect(_fenetre(en_cours)).not_to_contain_text("jumelle")

    def test_critere_22_deja_verifiees(self, en_cours):
        _ouvrir_detail(en_cours)
        expect(_lignes(en_cours)).to_have_count(2)
        premiere, seconde = _lignes(en_cours).nth(0), _lignes(en_cours).nth(1)
        for texte in ("Data scientist", "Datacorp", "ouverte"):
            expect(premiere).to_contain_text(texte)
        for texte in ("Développeur Laravel", "Sander", "fermée"):
            expect(seconde).to_contain_text(texte)

    def test_critere_23_temps_restant(self, page, front_url, base, reseau, horloge):
        reseau.retenir(ENVOYEE)
        reseau.retenir(MUETTE)
        _ouvrir(page, front_url)
        _lancer(page)
        reseau.atteinte(ENVOYEE)
        _ouvrir_detail(page)
        fenetre = _fenetre(page)
        expect(fenetre).to_contain_text("2 sur 4 offres vérifiées")
        expect(fenetre).not_to_contain_text("restantes")
        expect(fenetre).not_to_contain_text("moins d'une minute")
        horloge.t = 450.0
        reseau.relacher(ENVOYEE)
        reseau.atteinte(MUETTE)
        expect(fenetre).to_contain_text("environ 3 min restantes")
        horloge.t = 120.0
        expect(fenetre).to_contain_text("moins d'une minute")
        expect(fenetre).not_to_contain_text("restantes")
        reseau.tout_relacher()
        _finir(page)

    def test_critere_24_avance_seule(self, en_cours, reseau):
        reseau.retenir(MUETTE)
        _ouvrir_detail(en_cours)
        expect(_lignes(en_cours)).to_have_count(2)
        reseau.relacher(ENVOYEE)
        reseau.atteinte(MUETTE)
        expect(_fenetre(en_cours)).to_contain_text("3 sur 4 offres vérifiées")
        expect(_lignes(en_cours)).to_have_count(3)

    @pytest.mark.parametrize("fermeture", ["bouton", "echap"])
    def test_critere_25_fermer(self, en_cours, reseau, fermeture):
        _ouvrir_detail(en_cours)
        if fermeture == "bouton":
            _fenetre(en_cours).get_by_role("button", name="Fermer").click()
        else:
            en_cours.keyboard.press("Escape")
        expect(_fenetre(en_cours)).to_have_count(0)
        expect(_detail(en_cours)).to_be_visible()
        reseau.tout_relacher()
        _finir(en_cours)
        expect(_bouton(en_cours, "Détail")).to_be_visible()
        _bouton(en_cours, "Détail").click()
        expect(_lignes(en_cours)).to_have_count(4)

    def test_critere_30_recharger(self, en_cours):
        expect(_bouton(en_cours, "Détail · 2 / 4")).to_be_visible()
        en_cours.reload()
        expect(_bouton(en_cours, EN_COURS)).to_be_disabled()
        expect(_bouton(en_cours, "Détail · 2 / 4")).to_be_visible()


class TestFin:
    def _jusqu_au_bout(self, page, front_url, reseau, horloge):
        reseau.retenir(MUETTE)
        _ouvrir(page, front_url)
        _lancer(page)
        reseau.atteinte(MUETTE)
        horloge.t = 12.0
        reseau.relacher(MUETTE)
        _finir(page)

    def test_critere_26_boutons(self, page, front_url, base, reseau, horloge):
        self._jusqu_au_bout(page, front_url, reseau, horloge)
        expect(_bouton(page, VERIFIER)).to_be_enabled()
        expect(_bouton(page, "Détail")).to_be_visible()

    def test_critere_27_bilan(self, page, front_url, base, reseau, horloge):
        self._jusqu_au_bout(page, front_url, reseau, horloge)
        _ouvrir_detail(page, "Détail")
        expect(_fenetre(page)).to_contain_text(
            "Vérification terminée : 4 offres en 12 s, 1 nouvelle sortie"
        )
        expect(_lignes(page)).to_have_count(4)

    def test_critere_28_aucune_sortie(self, page, front_url, base, reseau, horloge):
        reseau.codes.pop(_url(POSTULER))
        self._jusqu_au_bout(page, front_url, reseau, horloge)
        _ouvrir_detail(page, "Détail")
        expect(_fenetre(page)).to_contain_text(
            "Vérification terminée : 4 offres en 12 s, aucune sortie"
        )

    def test_critere_29_interrompue(self, page, front_url, base, reseau, horloge):
        reseau.panne = _url(ENVOYEE)
        _ouvrir(page, front_url)
        _lancer(page)
        _finir(page)
        _ouvrir_detail(page, "Détail")
        expect(_fenetre(page)).to_contain_text(
            "Vérification interrompue : panne du lecteur"
        )


class TestAutresVues:
    def test_critere_31_depuis_suivi(self, page, front_url, base, reseau):
        reseau.retenir(ENVOYEE)
        page.goto(f"{front_url}/?vue=suivi")
        expect(
            page.locator("tbody tr").filter(has_text="Développeur Go")
        ).to_be_visible()
        _lancer(page)
        reseau.atteinte(ENVOYEE)
        _ouvrir_detail(page)
        expect(_fenetre(page)).to_contain_text("2 sur 4 offres vérifiées")
        reseau.tout_relacher()
        _finir(page)

    def test_critere_32_depuis_ecartees(self, page, front_url, base, reseau):
        _poser(base, ECARTEE)
        t224._etat(base, ECARTEE, "ecartee")
        page.goto(f"{front_url}/?vue=ecartees")
        expect(
            page.locator("tbody tr").filter(has_text="Développeur PHP")
        ).to_be_visible()
        _lancer(page)
        _finir(page)
        _ouvrir_detail(page, "Détail")
        expect(_fenetre(page)).to_contain_text("Vérification terminée :")
        expect(_fenetre(page)).not_to_contain_text("À vérifier :")
