"""Tests EXE-231, critère 5 — navigateur réel (Playwright/Chromium) : quand le
navigateur à fenêtre visible n'a pas pu être lancé pendant une vérification, la
fenêtre « Détail » le dit.

Outillage de `test_exe225_verification_navigateur.py`. La page de la ligne de
« À étudier » est refusée au programme (403), et son site est mis dans la liste
`fenetre_visible` d'une copie de profiles/a_postuler.yaml : les deux navigateurs
sont demandés. Le lancement du navigateur est simulé : aucun site n'est appelé,
aucune fenêtre ne s'ouvre.
"""

from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest
import yaml
from playwright.sync_api import expect

import orchestrator.job_search.paths as paths
from tests import test_exe225_verification_navigateur as t225

navigateur_env = t225.navigateur_env
navigateur = t225.navigateur
page = t225.page
front_url = t225.front_url
db_path = t225.db_path
reseau = t225.reseau
horloge = t225.horloge
base = t225.base
_profil = t225._profil
_sans_pieces = t225._sans_pieces

VISIBLE_IMPOSSIBLE = (
    "Navigateur à fenêtre visible impossible à lancer : "
    "ses pages restent non vérifiables"
)
SANS_FENETRE_IMPOSSIBLE = (
    "Navigateur sans fenêtre impossible à lancer : ses pages restent non vérifiables"
)


@pytest.fixture
def refusee(reseau, tmp_path, monkeypatch):
    """La page de la ligne de « À étudier » refusée au programme, sur un site lu
    avec une fenêtre visible."""
    reseau.codes[t225._url(t225.ETUDIER)] = 403
    regles = yaml.safe_load(paths.A_POSTULER_PATH.read_text(encoding="utf-8"))
    regles["parcours"]["fenetre_visible"] = ["annonce.test"]
    regles["parcours"]["a_la_main"] = []
    copie = tmp_path / "a_postuler.yaml"
    copie.write_text(yaml.safe_dump(regles, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(paths, "A_POSTULER_PATH", copie)
    return reseau


class _Chromium:
    def lire(self, adresse: str):
        return SimpleNamespace(chaine=[(adresse, 200)], texte="<html>Offre</html>")

    def fermer(self) -> None:
        pass


def _lancer_si(possible):
    def _lancer(visible: bool):
        if not possible(visible):
            raise RuntimeError("navigateur impossible à lancer")
        return _Chromium()

    return _lancer


def _verifier(page, front_url):
    t225._ouvrir(page, front_url)
    t225._lancer(page)
    t225._finir(page)
    t225._ouvrir_detail(page, "Détail")
    return t225._fenetre(page)


def _simuler_lancement(monkeypatch, possible) -> None:
    module = importlib.import_module("orchestrator.job_search.parcours.reseau")
    monkeypatch.setattr(module, "lancer", _lancer_si(possible), raising=False)


class TestNavigateurImpossible:
    def test_critere_5_visible_impossible(
        self, page, front_url, base, refusee, monkeypatch
    ):
        lancer = _lancer_refus_sans_fenetre(_lancer_si(lambda visible: not visible))
        module = importlib.import_module("orchestrator.job_search.parcours.reseau")
        monkeypatch.setattr(module, "lancer", lancer, raising=False)
        fenetre = _verifier(page, front_url)
        expect(fenetre).to_contain_text(VISIBLE_IMPOSSIBLE)
        expect(fenetre).not_to_contain_text(SANS_FENETRE_IMPOSSIBLE)

    def test_critere_5_tous_impossibles(self, page, front_url, base, refusee):
        fenetre = _verifier(page, front_url)
        expect(fenetre).to_contain_text(VISIBLE_IMPOSSIBLE)
        expect(fenetre).to_contain_text(SANS_FENETRE_IMPOSSIBLE)

    def test_critere_5_tous_lances(self, page, front_url, base, refusee, monkeypatch):
        _simuler_lancement(monkeypatch, lambda visible: True)
        fenetre = _verifier(page, front_url)
        expect(fenetre).to_contain_text("Vérification terminée :")
        expect(fenetre).not_to_contain_text(VISIBLE_IMPOSSIBLE)
        expect(fenetre).not_to_contain_text(SANS_FENETRE_IMPOSSIBLE)

    def test_critere_5_aucun_demande(self, page, front_url, base, monkeypatch):
        _simuler_lancement(monkeypatch, lambda visible: False)
        fenetre = _verifier(page, front_url)
        expect(fenetre).to_contain_text("Vérification terminée :")
        expect(fenetre).not_to_contain_text(VISIBLE_IMPOSSIBLE)
        expect(fenetre).not_to_contain_text(SANS_FENETRE_IMPOSSIBLE)


def _lancer_refus_sans_fenetre(lancer):
    """Le navigateur sans fenêtre se lance mais la page lui est refusée (403)."""

    class _Refus(_Chromium):
        def lire(self, adresse: str):
            return SimpleNamespace(chaine=[(adresse, 403)], texte="")

    def _lancer(visible: bool):
        lancer(visible)
        return _Refus()

    return _lancer
