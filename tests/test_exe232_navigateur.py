"""Tests EXE-232, critères 20 et 21 — navigateur réel (Playwright/Chromium) : la
cause d'un « non vérifiable » se lit dans la section « À vérifier à la main » de
la fenêtre « Détail », et à côté de la marque « non vérifiable » dans « À postuler ».

Critère 20 : outillage de tests/test_exe228_navigateur.py. L'API tourne dans
l'interpréteur du test, qui remplace le point d'appel réseau du parcours, le
lancement du navigateur et `check_url` : aucun site n'est appelé, aucune fenêtre
ne s'ouvre. Les listes de sites sont posées par le test dans une copie du fichier
de règles (critère 22).

Critère 21 : outillage de tests/test_exe226_navigateur.py ; les parcours sont posés
en base comme la vérification les aurait écrits.
"""

from __future__ import annotations

import importlib
import sqlite3
from types import SimpleNamespace

import pytest
from playwright.sync_api import expect

import orchestrator.job_search.expiration.service as expiration_service
from tests import test_exe224_sorties_navigateur as t224
from tests import test_exe225_verification_navigateur as t225
from tests import test_exe227_navigateur_lecture as t227
from tests import test_exe228_navigateur as t228

navigateur_env = t228.navigateur_env
navigateur = t228.navigateur
page = t228.page
front_url = t228.front_url
db_path = t228.db_path
horloge = t228.horloge
_profil = t228._profil
_sans_pieces = t228._sans_pieces

BLOQUEE, MAIN = 9901, 9902
PAGE_BLOQUEE = "https://annonce.test/9901"
PAGE_MAIN = "https://emplois.main.test/9902"
UN_INSTANT = "<html><head><title>Un instant…</title></head><body></body></html>"
CONTROLE = "contrôle anti-robot"
A_LA_MAIN = "site laissé à la main : main.test"


class Reseau(t225.Reseau):
    """Les deux pages sont refusées au programme (403)."""

    def __init__(self) -> None:
        super().__init__()
        self.codes = {PAGE_BLOQUEE: 403, PAGE_MAIN: 403}


class _Bloque:
    """Le navigateur simulé : toute page porte un contrôle anti-robot (403)."""

    def lire(self, adresse: str):
        return SimpleNamespace(chaine=[(adresse, 403)], texte=UN_INSTANT)

    def fermer(self) -> None:
        pass


@pytest.fixture
def reseau(monkeypatch, tmp_path):
    r = Reseau()
    module = importlib.import_module("orchestrator.job_search.parcours.reseau")
    monkeypatch.setattr(module, "lire", r.lire)
    monkeypatch.setattr(module, "attendre", lambda secondes: None)
    monkeypatch.setattr(module, "lancer", lambda visible: _Bloque())
    monkeypatch.setattr(expiration_service, "check_url", r.check_url)
    t227.poser_listes(
        tmp_path, monkeypatch, fenetre_visible=[], a_la_main=["main.test"]
    )
    yield r
    r.tout_relacher()


@pytest.fixture
def base(db_path, reseau, horloge):
    t224._offre(
        db_path, BLOQUEE, title="Développeur Python", company="Jobcorp", source="manuel"
    )
    t224._offre(
        db_path, MAIN, title="Développeur Java", company="Maincorp", source="manuel"
    )
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE offers SET url = ? WHERE id = ?", (PAGE_MAIN, MAIN))
    return db_path


def test_critere_20_cause_dans_a_verifier_a_la_main(page, front_url, base, reseau):
    t228._ouvrir(page, front_url)
    t228._verifier(page)
    t228._ouvrir_detail(page)
    expect(t228._ligne_section(page, BLOQUEE)).to_contain_text(CONTROLE)
    expect(t228._ligne_section(page, MAIN)).to_contain_text(A_LA_MAIN)


# --- « À postuler » --------------------------------------------------------------

AVEC_CAUSE, SANS_CAUSE = 9911, 9912


@pytest.fixture
def base_marques(db_path):
    for oid, titre in ((AVEC_CAUSE, "Développeur PHP"), (SANS_CAUSE, "Développeur Go")):
        t224._offre(db_path, oid, title=titre, company=f"Société {oid}")
        t224._parcours(
            db_path,
            oid,
            fin_adresse=f"https://annonce.test/{oid}",
            cle=f"https://annonce.test/{oid}",
            ouverture="non vérifiable",
        )
    with sqlite3.connect(db_path) as conn:
        colonnes = {r[1] for r in conn.execute("PRAGMA table_info(parcours)")}
        if "cause" in colonnes:  # code d'avant le ticket : pas de cause à poser
            conn.execute(
                "UPDATE parcours SET cause = ? WHERE offer_id = ?",
                (CONTROLE, AVEC_CAUSE),
            )
    return db_path


def test_critere_21_cause_a_cote_de_la_marque(page, front_url, base_marques):
    t224._ouvrir(page, front_url)
    t224._attendre_ids(page, [AVEC_CAUSE, SANS_CAUSE])
    avec = t224._ligne(page, AVEC_CAUSE)
    expect(avec).to_contain_text("non vérifiable")
    expect(avec).to_contain_text(CONTROLE)
    sans = t224._ligne(page, SANS_CAUSE)
    expect(sans).to_contain_text("non vérifiable")
    expect(sans).not_to_contain_text(CONTROLE)
    expect(sans.get_by_test_id("cause")).to_have_count(0)
