"""Tests EXE-235, critères 19 à 21 — navigateur réel (Playwright/Chromium) : le
champ « Lien de l'annonce » sur la page d'une offre sans adresse.

Outillage de tests/test_exe225_verification_navigateur.py (front et API lancés une
fois pour le module, base posée par chaque test dans un dossier temporaire). Aucun
site n'est appelé : enregistrer un lien ne lit rien, et aucun test ne vérifie.
"""

from __future__ import annotations

import sqlite3

from playwright.sync_api import expect

from tests import test_exe224_sorties_navigateur as t224
from tests import test_exe225_verification_navigateur as t225n

navigateur_env = t225n.navigateur_env
navigateur = t225n.navigateur
page = t225n.page
front_url = t225n.front_url
db_path = t225n.db_path

_profil = t225n._profil
_sans_pieces = t225n._sans_pieces

SANS_ADRESSE, AVEC_ADRESSE = 9601, 9602
LIEN = "https://employeur.test/jobs/ai-engineer"
CHAMP = "Lien de l'annonce"
BOUTON = "Enregistrer le lien"


def _offre(db_path, oid: int, adresse: bool) -> None:
    t224._offre(db_path, oid, title="Engineer", company="Alan", source="manuel")
    if not adresse:
        with sqlite3.connect(db_path) as conn:
            conn.execute("UPDATE offers SET url = '' WHERE id = ?", (oid,))


def _ouvrir(page, front_url, oid: int) -> None:
    page.goto(f"{front_url}/offers/{oid}")
    expect(page.get_by_text("Engineer").first).to_be_visible()


def _put(reponse) -> bool:
    return reponse.request.method == "PUT" and "/lien-a-la-main" in reponse.request.url


def _champ(page):
    return page.get_by_label(CHAMP)


def test_critere_19_donner_le_lien(page, front_url, db_path):
    _offre(db_path, SANS_ADRESSE, adresse=False)
    _ouvrir(page, front_url, SANS_ADRESSE)
    expect(_champ(page)).to_be_visible()
    bouton = page.get_by_role("button", name=BOUTON, exact=True)
    expect(bouton).to_be_visible()
    _champ(page).fill(LIEN)
    with page.expect_response(_put) as reponse:
        bouton.click()
    assert reponse.value.status == 204
    page.reload()
    expect(_champ(page)).to_have_value(LIEN)


def test_critere_20_offre_avec_adresse_sans_champ(page, front_url, db_path):
    _offre(db_path, AVEC_ADRESSE, adresse=True)
    _ouvrir(page, front_url, AVEC_ADRESSE)
    page.wait_for_load_state("networkidle")
    expect(_champ(page)).to_have_count(0)
    expect(page.get_by_text(CHAMP)).to_have_count(0)


def test_critere_21_refus_affiche(page, front_url, db_path):
    _offre(db_path, SANS_ADRESSE, adresse=False)
    _ouvrir(page, front_url, SANS_ADRESSE)
    expect(_champ(page)).to_be_visible()
    _champ(page).fill("employeur.test/x")
    page.get_by_role("button", name=BOUTON, exact=True).click()
    expect(page.get_by_role("alert")).to_have_text(
        "Le lien doit commencer par http:// ou https://"
    )
    page.reload()
    expect(_champ(page)).to_be_visible()
    expect(_champ(page)).to_have_value("")
