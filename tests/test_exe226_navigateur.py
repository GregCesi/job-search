"""Tests EXE-226 — navigateur réel (Playwright/Chromium) : une offre dont le lien
de candidature est une page d'accueil apparaît dans « Sorties » avec son motif et
sa preuve, et une ligne que la machine n'a pas pu vérifier porte la marque
« non vérifiable ».

Outillage de `test_exe224_sorties_navigateur.py` : front et API lancés une fois
pour le module, base posée par chaque test dans un dossier temporaire, avec ses
parcours comme la vérification les aurait écrits. Aucun site n'est appelé.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests import test_exe224_sorties_navigateur as t224

navigateur_env = t224.navigateur_env
navigateur = t224.navigateur
page = t224.page
front_url = t224.front_url
db_path = t224.db_path
_profil = t224._profil
_sans_pieces = t224._sans_pieces

DEV, ACCUEIL_ID, NON_VERIFIEE = 9501, 9502, 9503
ACCUEIL = "https://employeur.test"
MOTIF = "pas de lien direct pour postuler"


@pytest.fixture
def base(db_path):
    t224._offre(db_path, DEV, title="Développeur backend", company="Mistral Labs")
    t224._offre(db_path, ACCUEIL_ID, title=".net Developer", company="AMA")
    t224._parcours(
        db_path,
        ACCUEIL_ID,
        fin_forme="accueil",
        fin_adresse=ACCUEIL,
        cle=f"actiris:id-{ACCUEIL_ID}",
        ouverture="non vérifiable",
    )
    t224._offre(db_path, NON_VERIFIEE, title="Développeur PHP", company="EDITx")
    t224._parcours(
        db_path,
        NON_VERIFIEE,
        fin_forme="formulaire",
        fin_adresse="https://editx.eu/en/job/14030/php-developer",
        cle="editx:14030",
        ouverture="non vérifiable",
    )
    return db_path


def test_critere_12_sortie_pas_de_lien(page, front_url, base):
    t224._ouvrir(page, front_url)
    t224._attendre_ids(page, [DEV, NON_VERIFIEE])
    t224._ouvrir_sorties(page, 1)
    sortie = t224._sortie(page, ACCUEIL_ID)
    expect(sortie.get_by_test_id("raison")).to_have_text(MOTIF)
    preuve = sortie.get_by_role("link", name="Voir la preuve")
    expect(preuve).to_have_attribute("href", ACCUEIL)


def test_critere_16_marque_non_verifiable(page, front_url, base):
    t224._ouvrir(page, front_url)
    expect(t224._ligne(page, NON_VERIFIEE)).to_contain_text("non vérifiable")
    expect(t224._ligne(page, DEV)).not_to_contain_text("non vérifiable")
