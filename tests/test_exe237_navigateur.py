"""Tests EXE-237 — navigateur réel (Playwright/Chromium, H8) : dans la carte
« Modifier » du CV, le champ « Titre du CV » suit la bascule FR / EN, n'enregistre
que la langue regardée, et la phrase d'origine rendue par l'API s'affiche sous le
champ (critères 1 à 10).

Outillage repris de `test_exe207_navigateur.py` : front et API lancés une fois
pour le module, base posée par chaque test dans un dossier temporaire, CV de
référence et profils sous `tmp_path`. Aucun test n'appelle un modèle ni ne lit
ou n'écrit sous data/.
"""

import sqlite3

import pytest
from playwright.sync_api import expect

from tests import test_exe202_navigateur as nav
from tests.test_exe183_cv_anglais import REF_CV_HTML_EN
from tests.test_exe185_cv_profil_affichage import REF_CV_HTML_FR
from tests.test_exe207_navigateur import cv_fixture_paths  # noqa: F401

navigateur_env = nav.navigateur_env
navigateur = nav.navigateur
page = nav.page
front_url = nav.front_url
db_path = nav.db_path

TITRE_FR = "Ancien titre"
TITRE_EN = "Old title"
TITRE_DEFAUT = "Titre par défaut EXE237"
CASE_DEFAUT = "Utiliser ce titre pour les prochains CV"
PHRASE_PROFIL = "Titre réécrit d'après ton profil."
PHRASE_MAIN = "Titre modifié à la main."


@pytest.fixture
def cv_refs(cv_fixture_paths, tmp_path):  # noqa: F811
    """CV de référence de `cv_fixture_paths`, l'anglais remplacé par celui
    d'EXE-183, qui porte le bloc contact qu'exige la reconstruction anglaise."""
    (tmp_path / "cv_reference_en.html").write_text(REF_CV_HTML_EN, encoding="utf-8")


def _insert_cv(db_path, offer_id, *, en_html, titre_en, origine):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO cvs (offer_id, statut, html, en_html, titre, titre_en, "
            "titre_origine, localisation, groupes_json, notions_json, created_at) "
            "VALUES (?, 'done', ?, ?, ?, ?, ?, 'Strasbourg', '[]', '[]', ?)",
            (
                offer_id,
                REF_CV_HTML_FR,
                en_html,
                TITRE_FR,
                titre_en,
                origine,
                nav._now(),
            ),
        )
        conn.execute(
            "INSERT INTO cv_settings (id, titre_defaut) VALUES (1, ?)",
            (TITRE_DEFAUT,),
        )
        conn.commit()
    finally:
        conn.close()


def _titre_defaut_en_base(db_path) -> str | None:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT titre_defaut FROM cv_settings WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def _ouvrir_apercu(page):
    page.get_by_text("CV", exact=True).first.click()
    expect(page.get_by_title("Aperçu du CV")).to_be_visible()


def _role_apercu(page):
    """Titre affiché par l'aperçu du CV (élément de classe « role »)."""
    return page.frame_locator('iframe[title="Aperçu du CV"]').locator(".role")


def _modifier(page):
    page.get_by_role("button", name="Modifier").click()
    return nav._onglet(page)


def _fermer_modifier(overlay):
    """Bouton de fermeture : le dernier bouton de l'en-tête de l'overlay."""
    overlay.locator("> div").first.locator("button").last.click()
    expect(overlay).to_have_count(0)


def _bascule(overlay, langue):
    overlay.get_by_role("button", name=langue, exact=True).click()


def _champ(overlay):
    return overlay.get_by_placeholder("Titre du CV")


def _enregistrer(overlay, titre):
    _champ(overlay).fill(titre)
    overlay.get_by_role("button", name="Enregistrer", exact=True).click()


class TestCriteres1a6Et8Et10AvecVersionAnglaise:
    def test_titre_par_langue(self, page, front_url, db_path, cv_refs):
        nav._insert_offer(db_path, 7371)
        _insert_cv(
            db_path, 7371, en_html=REF_CV_HTML_EN, titre_en=TITRE_EN, origine="profil"
        )
        page.goto(f"{front_url}/offers/7371")
        page.wait_for_load_state("networkidle")
        _ouvrir_apercu(page)
        overlay = _modifier(page)

        # Critère 1.
        _bascule(overlay, "FR")
        expect(_champ(overlay)).to_have_value(TITRE_FR)
        # Critère 10, bascule sur FR : case et ligne du titre par défaut.
        expect(overlay.get_by_text(CASE_DEFAUT)).to_be_visible()
        expect(overlay.get_by_text(TITRE_DEFAUT)).to_be_visible()
        # Critère 8 : la phrase rendue par l'API, telle quelle.
        expect(overlay.get_by_text(PHRASE_PROFIL, exact=True)).to_be_visible()

        # Critère 2.
        _bascule(overlay, "EN")
        expect(_champ(overlay)).to_have_value(TITRE_EN)
        # Critère 10, bascule sur EN : ni case ni ligne du titre par défaut.
        expect(overlay.get_by_text(CASE_DEFAUT)).to_have_count(0)
        expect(overlay.get_by_text(TITRE_DEFAUT)).to_have_count(0)

        # Critère 3.
        _bascule(overlay, "FR")
        _enregistrer(overlay, "Développeur full-stack")
        # Critère 8 : après l'enregistrement, sans recharger la page.
        expect(overlay.get_by_text(PHRASE_MAIN, exact=True)).to_be_visible()
        expect(overlay.get_by_text(PHRASE_PROFIL, exact=True)).to_have_count(0)
        _fermer_modifier(overlay)
        _ouvrir_apercu(page)
        expect(_role_apercu(page)).to_have_text("Développeur full-stack")

        # Critère 4.
        page.get_by_role("button", name="EN", exact=True).click()
        expect(_role_apercu(page)).to_have_text(TITRE_EN)
        overlay = _modifier(page)
        expect(_champ(overlay)).to_have_value(TITRE_EN)

        # Critère 5 ; la case cochée en FR n'enregistre rien depuis EN.
        _bascule(overlay, "FR")
        overlay.get_by_text(CASE_DEFAUT).click()
        _bascule(overlay, "EN")
        _enregistrer(overlay, "Full-Stack Developer")
        expect(_champ(overlay)).to_have_value("Full-Stack Developer")
        _fermer_modifier(overlay)
        assert _titre_defaut_en_base(db_path) == TITRE_DEFAUT
        _ouvrir_apercu(page)
        expect(_role_apercu(page)).to_have_text("Full-Stack Developer")

        # Critère 6.
        page.get_by_role("button", name="FR", exact=True).click()
        expect(_role_apercu(page)).to_have_text("Développeur full-stack")
        overlay = _modifier(page)
        expect(_champ(overlay)).to_have_value("Développeur full-stack")


class TestCriteres7Et9Et10SansVersionAnglaise:
    def test_sans_bascule_ni_phrase(self, page, front_url, db_path, cv_refs):
        nav._insert_offer(db_path, 7372)
        _insert_cv(db_path, 7372, en_html=None, titre_en=None, origine=None)
        page.goto(f"{front_url}/offers/7372")
        page.wait_for_load_state("networkidle")
        _ouvrir_apercu(page)
        overlay = _modifier(page)

        # Critère 7 : aucune bascule, titre français, enregistré.
        expect(overlay.get_by_role("button", name="FR", exact=True)).to_have_count(0)
        expect(overlay.get_by_role("button", name="EN", exact=True)).to_have_count(0)
        expect(_champ(overlay)).to_have_value(TITRE_FR)
        # Critère 10 : sans version anglaise, case et ligne visibles.
        expect(overlay.get_by_text(CASE_DEFAUT)).to_be_visible()
        expect(overlay.get_by_text(TITRE_DEFAUT)).to_be_visible()
        # Critère 9 : aucune phrase, ni ligne vide, ni « null ».
        expect(overlay.locator("[data-titre-phrase]")).to_have_count(0)
        expect(overlay).not_to_contain_text("null")

        _enregistrer(overlay, "Nouveau titre EXE237")
        expect(overlay.get_by_text(PHRASE_MAIN, exact=True)).to_be_visible()
        _fermer_modifier(overlay)
        _ouvrir_apercu(page)
        expect(_role_apercu(page)).to_have_text("Nouveau titre EXE237")
