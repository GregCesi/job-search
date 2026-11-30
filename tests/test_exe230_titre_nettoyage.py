"""Tests EXE-230, critères 1 à 12 : le titre d'un CV généré perd le bruit certain
de l'intitulé (parenthèse, marque de genre, lieu, nom de l'entreprise, date) sans
perdre ce qui décrit le poste.

Chaque critère se constate comme le ticket le dit : générer le CV par la route
(POST /offers/{id}/cv) pour une offre qui n'a aucune compétence à faire placer,
puis lire le titre rendu par GET /offers/{id}/cv. Aucun modèle n'est appelé :
l'offre nomme une seule techno, déjà au CV de référence, et le placement n'est
donc jamais demandé ; le SDK du placement est remplacé par un refus. Aucun test
ne lit ni n'écrit sous data/ : base, CV de référence et profil sont sous tmp_path.
"""

import asyncio
import json
import sqlite3

import pytest
from fastapi import Response

import api.cv as api_cv
import api.db as api_db
import orchestrator.job_search.cv.service as cv_service
import orchestrator.job_search.cv.titre_modele as titre_modele
import orchestrator.job_search.storage.db as storage_db
from orchestrator.job_search.storage.db import init_db
from orchestrator.job_search.suivi import etats as suivi_etats
from orchestrator.job_search.suivi import storage as suivi_storage

REF_CV_HTML = """<!doctype html>
<html><body>
  <div class="page">
    <div class="role">Ancien titre</div>
    <p class="lead">Profil de base.</p>
    <div class="contact">
      <div class="row"><b>email@example.com</b></div>
      <div class="row"><b>+33 6 00 00 00 00</b></div>
      <div class="row"><b>Strasbourg, France</b></div>
    </div>

    <h2>Compétences</h2>
  <div class="grp">
    <div class="grp-label">Langages</div>
    <div class="grp-list">Python · SQL</div>
  </div>
  <div class="grp-notions">Notions en : GraphQL</div>

  <h2>Formation</h2>
    <div class="edu">Diplôme fictif</div>
  </div>
</body></html>
"""

# Profil de test : ses mots de lieu portent « brussels » (critère 3).
PROFILE_YAML = """
profile_id: test
role_ceiling: ic
skills:
  python: {level: 6, desire: 8}
zones:
  belgique_area:
    insee: []
    dept: []
    keywords: ["bruxelles", "brussels"]
  strasbourg_area:
    insee: []
    dept: []
    keywords: ["strasbourg"]
search_criteria:
  keywords: [python]
  domains: [backend]
  locations: [remote]
  contract_types: [cdi]
"""

LIEU_PAR_DEFAUT = "Paris, France"
ENTREPRISE_PAR_DEFAUT = "Acme"


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "job_search.sqlite"
    monkeypatch.setattr(storage_db, "DB_PATH", path)
    monkeypatch.setattr(api_db, "DB_PATH", path)
    conn = sqlite3.connect(path)
    init_db(conn)
    conn.close()
    return path


@pytest.fixture
def appels_titre(monkeypatch):
    """Compte les appels au modèle de titre (critère 12)."""
    appels: list[str] = []

    async def _query(*, prompt, options):
        appels.append(prompt)
        raise RuntimeError("le modèle de titre ne doit pas être appelé")
        yield  # pragma: no cover

    monkeypatch.setattr(titre_modele, "query", _query)
    return appels


@pytest.fixture(autouse=True)
def cv_env(tmp_path, monkeypatch, db_path, appels_titre):
    ref = tmp_path / "cv_reference.html"
    ref.write_text(REF_CV_HTML, encoding="utf-8")
    profile = tmp_path / "profile.yaml"
    profile.write_text(PROFILE_YAML, encoding="utf-8")
    monkeypatch.setattr(cv_service, "CV_REFERENCE_PATH", ref)
    monkeypatch.setattr(cv_service, "PROFILE_PATH", profile)

    async def _placement_interdit(*, prompt, options):
        raise RuntimeError("le placement ne doit pas être appelé")
        yield  # pragma: no cover

    monkeypatch.setattr(cv_service, "query", _placement_interdit)


_compteur = iter(range(1000, 100000))


def _offre(db_path, intitule, entreprise=ENTREPRISE_PAR_DEFAUT, lieu=LIEU_PAR_DEFAUT):
    offer_id = next(_compteur)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            "INSERT INTO offers (id, source, source_id, fingerprint, title, company, "
            "location, extracted_facts_json) VALUES (?, 'test', ?, 'fp', ?, ?, ?, ?)",
            (
                offer_id,
                str(offer_id),
                intitule,
                entreprise,
                lieu,
                json.dumps(
                    {"techs_required": [{"name": "Python", "importance": "core"}]}
                ),
            ),
        )
        conn.commit()
        suivi_storage.appliquer_geste(
            conn, offer_id, suivi_etats.RETENIR, effet_at="2026-11-20"
        )
    finally:
        conn.close()
    return offer_id


async def _generer(offer_id: int) -> None:
    await api_cv.create_cv(offer_id, Response())
    await asyncio.gather(*list(api_cv._tasks))


def _titre_du_cv(db_path, intitule, **kwargs) -> str:
    offer_id = _offre(db_path, intitule, **kwargs)
    asyncio.run(_generer(offer_id))
    cv = api_cv.get_cv(offer_id)
    assert cv["statut"] == "done", cv["error_message"]
    return cv["titre"]


def _verifier_lot(db_path, lot):
    obtenus = {intitule: _titre_du_cv(db_path, intitule) for intitule in lot}
    assert obtenus == lot


class TestCritere1Parentheses:
    def test_toute_parenthese_tombe(self, db_path):
        _verifier_lot(
            db_path,
            {
                "Software Engineer (Research & Development)": "Software Engineer",
                "Fullstack JavaScript developer (BACA)": "Full-Stack JavaScript developer",
                "Data Engineer (VIE)": "Data Engineer",
            },
        )


class TestCritere2MarqueDeGenre:
    def test_marques_de_genre_tombent(self, db_path):
        _verifier_lot(
            db_path,
            {
                "IA & Data Engineer M/F": "IA & Data Engineer",
                "Graduate Developer (M/F/X)": "Graduate Developer",
                "Développeur(se) Python/React": "Développeur Python/React",
                "Developeur/euse Robotic Process Automation": (
                    "Developeur Robotic Process Automation"
                ),
            },
        )


class TestCritere3UnLieuTombe:
    def test_mot_de_lieu_du_profil(self, db_path):
        titre = _titre_du_cv(
            db_path, "Junior IT Support -  Business Services - Brussels"
        )
        assert titre == "Junior IT Support - Business Services"

    def test_lieu_de_l_offre(self, db_path):
        titre = _titre_du_cv(
            db_path,
            "Software Engineer - Louvain-la-Neuve",
            lieu="Louvain-la-Neuve, Belgique",
        )
        assert titre == "Software Engineer"


class TestCritere4NomDeLEntreprise:
    def test_entreprise_tombe(self, db_path):
        titre = _titre_du_cv(
            db_path, "Application Owner - Ops Engineer, Smals", entreprise="Smals"
        )
        assert titre == "Application Owner - Ops Engineer"


class TestCritere5Date:
    def test_date_tombe(self, db_path):
        titre = _titre_du_cv(db_path, "Junior - Technology & AI - September 2027")
        assert titre == "Junior - Technology & AI"


class TestCritere6CeQuiDecritLePosteReste:
    def test_six_intitules_tels_quels(self, db_path):
        intitules = [
            "Ingénieur QA – Automatisation des tests",
            "Data Scientist - GenAI",
            "AI Engineer – Agents en production",
            "Junior Software Engineer - Energy",
            "Candidature spontanée, ingénieur IA et automatisation",
        ]
        obtenus = {i: _titre_du_cv(db_path, i) for i in intitules}
        sparagus = "Sparagus - AI Engineer / Data Scientist"
        obtenus[sparagus] = _titre_du_cv(db_path, sparagus, entreprise="ictjob.be")
        assert obtenus == {i: i for i in [*intitules, sparagus]}


class TestCritere7FullStack:
    def test_full_stack_corrige(self, db_path):
        _verifier_lot(
            db_path,
            {
                "Fullstack Engineer": "Full-Stack Engineer",
                "Full stack developer": "Full-Stack developer",
                "Développeur fullstack": "Développeur full-stack",
            },
        )


class TestCritere8ToutEnCapitales:
    def test_majuscule_initiale_a_chaque_mot(self, db_path):
        assert _titre_du_cv(db_path, "JUNIOR BACK END DEV") == "Junior Back End Dev"


class TestCritere9RienARetirer:
    def test_quatre_intitules_tels_quels(self, db_path):
        intitules = [
            "AI Engineer",
            "Développeur Python",
            "Data & Marketing Automation developer",
            "Back-End PHP Developer",
        ]
        _verifier_lot(db_path, {i: i for i in intitules})


class TestCritere10JamaisVide:
    def test_intitule_que_le_nettoyage_viderait(self, db_path):
        assert _titre_du_cv(db_path, "(H/F)") == "(H/F)"


class TestCritere11TitreParDefautDevant:
    def test_titre_par_defaut_passe_devant(self, db_path):
        api_cv.put_cv_titre_defaut(api_cv.TitreDefautIn(titre_defaut="Mon titre"))
        titre = _titre_du_cv(db_path, "Software Engineer (Research & Development)")
        assert titre == "Mon titre"


class TestCritere12PasDAppelAuModeleDeTitre:
    # EXE-236 (H4, cas 1) : la génération appelle désormais le modèle de titre, une
    # fois ; ici l'appel échoue et le CV porte le titre nettoyé.
    def test_un_appel(self, db_path, appels_titre):
        _titre_du_cv(db_path, "Junior IT Support - Business Services - Brussels")
        assert len(appels_titre) == 1
