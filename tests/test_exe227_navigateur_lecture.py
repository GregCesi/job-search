"""Tests EXE-227 — quand un site refuse le programme, la page se relit au navigateur.

Aucun test n'appelle un site ni ne lance un navigateur : le point d'appel réseau
du parcours (`parcours.reseau.lire`), le lancement du navigateur
(`parcours.reseau.lancer`) et `check_url` sont simulés. La base et le profil vivent
dans un dossier temporaire (fixture `_isolate_db_path` de conftest.py).

Les critères 2 à 18 se constatent par POST /offers/check-expirations et par
GET /offers/{id}/parcours. Les listes de sites sont posées par ces tests dans une
copie de profiles/a_postuler.yaml (EXE-232, critère 22) : aucun ne dépend des
listes du fichier du dépôt. Le témoin est celui d'EXE-218 : une offre eures dont le
détail EURES mène à EDITx, dont l'API mène à la page suivie après la source.
"""

import importlib
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
import yaml
from fastapi.testclient import TestClient

import orchestrator.job_search.paths as paths
from orchestrator.job_search.expiration import service as expiration_service

REPO = Path(__file__).resolve().parent.parent

EURES_API = "https://europa.eu/eures/api/jv-searchengine/public/jv/id/{id}?lang=fr"
EDITX_API = "https://api.editx.eu/en/api/editx/job/{num}"
SANDER = "https://www.wearesander.com/fr/jobs/laravel-developer/87727"
JOBAT = "https://www.jobat.be/fr/emplois/developpeur-python/4567890"
SMARTR = "https://jobs.smartrecruiters.com/Acme/7444555666-developpeur-python"
INDEED = "https://be.indeed.com/viewjob?jk=a1b2c3d4e5f6"
AUTRE = "https://www.exemple.be/offres/python/55667788"

PROFIL = """\
profile_id: test
role_ceiling: ic
seniority_ceiling: intermediate
skills:
  python: { level: 6, desire: 5 }
search_criteria:
  keywords: [python]
  domains: [backend]
  locations: []
  contract_types: []
"""

PAGE_OUVERTE = "<html><title>Développeur Python</title><body>Postulez</body></html>"

_compteur = {"n": 0}


# ---------------------------------------------------------------------------
# Réponses simulées
# ---------------------------------------------------------------------------


def _rep(adresse: str, texte: str = "", code: int = 200) -> SimpleNamespace:
    return SimpleNamespace(chaine=[(adresse, code)], texte=texte)


def _chaine(source_id: str, num: int, page: str) -> dict:
    """Détail EURES → API EDITx → `page`, les deux premiers répondant 200."""
    annonce = f"https://editx.eu/en/job/{num}/developpeur-python"
    consigne = f'<p>Postulez <a href="{annonce}">ici</a></p>'
    eures = EURES_API.format(id=source_id)
    editx = EDITX_API.format(num=num)
    data = {
        "openToApply": True,
        "applicationType": "url",
        "applicationAction": page,
        "locality": "Bruxelles",
    }
    return {
        eures: _rep(
            eures,
            json.dumps({"jvProfiles": {"fr": {"applicationInstructions": [consigne]}}}),
        ),
        editx: _rep(editx, json.dumps(data)),
    }


class Toile:
    """Le premier essai : une réponse par adresse ; une adresse inconnue ne
    répond pas (délai dépassé)."""

    def __init__(self, pages: dict) -> None:
        self.pages = dict(pages)
        self.demandes: list[str] = []

    def __call__(self, adresse: str):
        self.demandes.append(adresse)
        rep = self.pages.get(adresse)
        if rep is None:
            raise requests.exceptions.Timeout(adresse)
        return rep


class Navigateurs:
    """Le navigateur simulé : des pages pour le mode sans fenêtre et pour la
    fenêtre visible ; une adresse inconnue ne répond pas dans son délai."""

    def __init__(self, sans=None, visible=None, lancement_impossible=False) -> None:
        self.pages = {False: dict(sans or {}), True: dict(visible or {})}
        self.lancement_impossible = lancement_impossible
        self.lancements: list[bool] = []
        self.lues: list[tuple[bool, str]] = []
        self.fermetures = 0

    def lancer(self, visible: bool):
        self.lancements.append(visible)
        if self.lancement_impossible:
            raise RuntimeError("Executable doesn't exist: chromium")
        return _Navigateur(self, visible)


class _Navigateur:
    def __init__(self, parent: Navigateurs, visible: bool) -> None:
        self.parent = parent
        self.visible = visible

    def lire(self, adresse: str):
        self.parent.lues.append((self.visible, adresse))
        rep = self.parent.pages[self.visible].get(adresse)
        if rep is None:
            raise TimeoutError(f"Timeout 30000ms exceeded: {adresse}")
        return rep

    def fermer(self) -> None:
        self.parent.fermetures += 1


def _reseau():
    return importlib.import_module("orchestrator.job_search.parcours.reseau")


def _simuler(monkeypatch, pages: dict, navs: Navigateurs | None = None) -> Toile:
    toile = Toile(pages)
    reseau = _reseau()
    monkeypatch.setattr(reseau, "lire", toile)
    monkeypatch.setattr(reseau, "attendre", lambda secondes: None)
    if navs is not None:
        monkeypatch.setattr(reseau, "lancer", navs.lancer, raising=False)
    return toile


# ---------------------------------------------------------------------------
# Base et API
# ---------------------------------------------------------------------------


def poser_listes(tmp_path, monkeypatch, **parcours) -> Path:
    """Une copie du fichier de règles du dépôt, dont les clés de la section
    `parcours` données remplacent les siennes ; les files la lisent."""
    regles = yaml.safe_load(
        (REPO / "profiles" / "a_postuler.yaml").read_text(encoding="utf-8")
    )
    regles.setdefault("parcours", {}).update(parcours)
    chemin = tmp_path / "a_postuler_listes.yaml"
    chemin.write_text(yaml.safe_dump(regles, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(paths, "A_POSTULER_PATH", chemin)
    return chemin


LISTES = {
    "fenetre_visible": ["jobat.be", "smartrecruiters.com"],
    "a_la_main": ["indeed.com"],
}


@pytest.fixture(autouse=True)
def _listes(tmp_path, monkeypatch):
    """Les listes de ces tests, posées par eux (EXE-232, critère 22)."""
    poser_listes(tmp_path, monkeypatch, **LISTES)


@pytest.fixture(autouse=True)
def _profil(tmp_path, monkeypatch):
    chemin = tmp_path / "profil_personnel.yaml"
    chemin.write_text(PROFIL, encoding="utf-8")
    monkeypatch.setattr(paths, "PROFILE_PATH", chemin)


@pytest.fixture(autouse=True)
def _codes_url(monkeypatch):
    monkeypatch.setattr(
        expiration_service,
        "check_url",
        lambda url: (200, datetime.now(timezone.utc).isoformat()),
    )


@pytest.fixture
def client():
    import api.main as api_main

    with TestClient(api_main.app) as c:
        yield c


def _offre(source_id: str = "AAA") -> int:
    _compteur["n"] += 1
    n = _compteur["n"]
    facts = json.dumps(
        {
            "seniority_required": "intermediate",
            "techs_required": [{"name": "python", "importance": "core"}],
            "domain": "backend",
            "role_level": "ic",
            "langues_requises": [],
        }
    )
    fetched = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    with sqlite3.connect(paths.DB_PATH) as conn:
        cur = conn.execute(
            "INSERT INTO offers (source, source_id, fingerprint, title, company, "
            "location, contract_type, url, fetched_at, description, ad_language, "
            "extracted_facts_json, filtered_out) "
            "VALUES ('eures', ?, ?, 'Développeur Python', ?, 'Bruxelles', "
            "'directhire', ?, ?, ?, 'fr', ?, 0)",
            (
                source_id,
                f"fp-227-{n}",
                f"Acme {n}",
                f"https://europa.eu/eures/portal/jv-se/jv-details/{source_id}",
                fetched,
                "Poste de développeur Python dans une équipe produit. " * 10,
                facts,
            ),
        )
        return cur.lastrowid


def _verifier(client, *ids: int) -> None:
    r = client.post("/offers/check-expirations", json={"offer_ids": list(ids)})
    assert r.status_code == 204, r.text


def _parcours(client, oid: int) -> dict:
    r = client.get(f"/offers/{oid}/parcours")
    assert r.status_code == 200, r.text
    return r.json()


def _maillon(p: dict, debut: str) -> dict:
    trouves = [m for m in p["maillons"] if m["adresse"].startswith(debut)]
    assert trouves, p["maillons"]
    return trouves[-1]


def _temoin(client, monkeypatch, page, premier, navs, source_id="AAA") -> dict:
    pages = _chaine(source_id, 20200, page)
    if premier is not None:
        pages[page] = premier
    _simuler(monkeypatch, pages, navs)
    oid = _offre(source_id)
    _verifier(client, oid)
    return _parcours(client, oid)


# ---------------------------------------------------------------------------
# Premier essai : le programme
# ---------------------------------------------------------------------------


class TestProgramme:
    def test_critere_1_nom_de_navigateur_et_langue(self, monkeypatch):
        envoyees = []

        def _send(self, prepared, **kwargs):
            envoyees.append(prepared)
            resp = requests.Response()
            resp.status_code = 200
            resp.url = prepared.url
            resp._content = b"<html></html>"
            resp.request = prepared
            return resp

        monkeypatch.setattr(requests.Session, "send", _send)
        _reseau().envoyer_get(SANDER)
        assert len(envoyees) == 1
        entetes = envoyees[0].headers
        agent = entetes.get("User-Agent", "")
        assert "python-requests" not in agent
        assert "Mozilla/5.0" in agent and "Chrome/" in agent
        assert "fr" in entetes.get("Accept-Language", "")
        assert entetes.get("Accept")


# ---------------------------------------------------------------------------
# Deuxième essai : le navigateur sans fenêtre
# ---------------------------------------------------------------------------


class TestSansFenetre:
    @pytest.mark.parametrize(
        "premier",
        [_rep(SANDER, "Forbidden", 403), _rep(SANDER, "Unauthorized", 401), None],
        ids=["critere_2", "critere_3", "critere_4"],
    )
    def test_criteres_2_3_4_refus_puis_navigateur_ouverte(
        self, client, monkeypatch, premier
    ):
        navs = Navigateurs(sans={SANDER: _rep(SANDER, PAGE_OUVERTE)})
        p = _temoin(client, monkeypatch, SANDER, premier, navs)
        assert p.get("ouverture") == "ouverte"

    def test_critere_5_maillon_200_moyen_navigateur(self, client, monkeypatch):
        navs = Navigateurs(sans={SANDER: _rep(SANDER, PAGE_OUVERTE)})
        p = _temoin(client, monkeypatch, SANDER, _rep(SANDER, "", 403), navs)
        m = _maillon(p, SANDER)
        assert m["reponse"] == 200
        assert m.get("moyen") == "navigateur"
        # H3 : les maillons lus par le programme gardent leur forme.
        for autre in p["maillons"][:-1]:
            assert "moyen" not in autre
        # Interdits : ni EURES ni l'API d'EDITx ne sont lus au navigateur.
        assert navs.lues == [(False, SANDER)]

    def test_critere_6_rendue_au_premier_essai_zero_lancement(
        self, client, monkeypatch
    ):
        navs = Navigateurs(sans={SANDER: _rep(SANDER, PAGE_OUVERTE)})
        p = _temoin(client, monkeypatch, SANDER, _rep(SANDER, PAGE_OUVERTE), navs)
        assert p.get("ouverture") == "ouverte"
        assert navs.lancements == []
        assert "moyen" not in _maillon(p, SANDER)

    def test_critere_7_navigateur_404_page_introuvable(self, client, monkeypatch):
        navs = Navigateurs(sans={SANDER: _rep(SANDER, "Not found", 404)})
        p = _temoin(client, monkeypatch, SANDER, _rep(SANDER, "", 403), navs)
        assert p.get("ouverture") == "fermée"
        assert (p.get("fermeture") or {}).get("signe") == "page introuvable"

    def test_critere_8_navigateur_phrase_de_fermeture(self, client, monkeypatch):
        texte = "<html><body>Cette offre n'est plus disponible.</body></html>"
        navs = Navigateurs(sans={SANDER: _rep(SANDER, texte)})
        p = _temoin(client, monkeypatch, SANDER, _rep(SANDER, "", 403), navs)
        assert p.get("ouverture") == "fermée"
        signe = (p.get("fermeture") or {}).get("signe")
        assert signe == "la page dit que l'offre est fermée"

    @pytest.mark.parametrize("code", [500, 429], ids=["critere_9", "critere_10"])
    def test_criteres_9_10_erreur_ou_trop_de_demandes_sans_navigateur(
        self, client, monkeypatch, code
    ):
        navs = Navigateurs(sans={SANDER: _rep(SANDER, PAGE_OUVERTE)})
        p = _temoin(client, monkeypatch, SANDER, _rep(SANDER, "", code), navs)
        assert navs.lancements == []
        assert p.get("ouverture") == "non vérifiable"

    def test_un_lancement_par_mode_et_ferme_a_la_fin(self, client, monkeypatch):
        """H3 : lancé au premier besoin, une fois par vérification et par mode,
        et fermé à la fin."""
        pages = {**_chaine("AAA", 20200, SANDER), **_chaine("BBB", 20201, AUTRE)}
        pages[SANDER] = _rep(SANDER, "", 403)
        pages[AUTRE] = _rep(AUTRE, "", 403)
        navs = Navigateurs(
            sans={SANDER: _rep(SANDER, PAGE_OUVERTE), AUTRE: _rep(AUTRE, PAGE_OUVERTE)}
        )
        _simuler(monkeypatch, pages, navs)
        a, b = _offre("AAA"), _offre("BBB")
        _verifier(client, a, b)
        assert _parcours(client, a).get("ouverture") == "ouverte"
        assert _parcours(client, b).get("ouverture") == "ouverte"
        assert navs.lancements == [False]
        assert navs.fermetures == 1


# ---------------------------------------------------------------------------
# Troisième essai : la fenêtre visible
# ---------------------------------------------------------------------------


class TestFenetreVisible:
    @pytest.mark.parametrize("page", [JOBAT, SMARTR], ids=["critere_11", "critere_12"])
    def test_criteres_11_12_fenetre_visible_ouverte(self, client, monkeypatch, page):
        navs = Navigateurs(
            sans={page: _rep(page, "Access denied", 403)},
            visible={page: _rep(page, PAGE_OUVERTE)},
        )
        p = _temoin(client, monkeypatch, page, _rep(page, "", 403), navs)
        assert p.get("ouverture") == "ouverte"
        m = _maillon(p, page)
        assert m["reponse"] == 200
        assert m.get("moyen") == "navigateur visible"
        assert navs.lancements == [False, True]

    def test_critere_13_hors_liste_pas_de_fenetre(self, client, monkeypatch):
        navs = Navigateurs(
            sans={SANDER: _rep(SANDER, "Access denied", 403)},
            visible={SANDER: _rep(SANDER, PAGE_OUVERTE)},
        )
        p = _temoin(client, monkeypatch, SANDER, _rep(SANDER, "", 403), navs)
        assert navs.lancements == [False]
        assert p.get("ouverture") == "non vérifiable"

    def test_critere_14_trois_refus_dernier_refus_au_maillon(self, client, monkeypatch):
        navs = Navigateurs(
            sans={JOBAT: _rep(JOBAT, "Access denied", 403)},
            visible={JOBAT: _rep(JOBAT, "Unauthorized", 401)},
        )
        p = _temoin(client, monkeypatch, JOBAT, _rep(JOBAT, "", 403), navs)
        assert p.get("ouverture") == "non vérifiable"
        m = _maillon(p, JOBAT)
        assert m["reponse"] == 401
        assert m.get("moyen") == "navigateur visible"

    def test_critere_15_jobat_retire_de_la_liste(self, client, monkeypatch, tmp_path):
        regles = yaml.safe_load(paths.A_POSTULER_PATH.read_text(encoding="utf-8"))
        parcours = regles.setdefault("parcours", {})
        parcours["fenetre_visible"] = [
            s for s in parcours.get("fenetre_visible") or [] if s != "jobat.be"
        ]
        chemin = tmp_path / "a_postuler.yaml"
        chemin.write_text(yaml.safe_dump(regles, allow_unicode=True), encoding="utf-8")
        monkeypatch.setattr(paths, "A_POSTULER_PATH", chemin)
        navs = Navigateurs(
            sans={JOBAT: _rep(JOBAT, "Access denied", 403)},
            visible={JOBAT: _rep(JOBAT, PAGE_OUVERTE)},
        )
        p = _temoin(client, monkeypatch, JOBAT, _rep(JOBAT, "", 403), navs)
        assert navs.lancements == [False]
        assert p.get("ouverture") == "non vérifiable"


# ---------------------------------------------------------------------------
# Les sites laissés à la main
# ---------------------------------------------------------------------------


class TestALaMain:
    def test_critere_16_indeed_aucun_navigateur(self, client, monkeypatch):
        navs = Navigateurs(
            sans={INDEED: _rep(INDEED, PAGE_OUVERTE)},
            visible={INDEED: _rep(INDEED, PAGE_OUVERTE)},
        )
        p = _temoin(client, monkeypatch, INDEED, _rep(INDEED, "", 403), navs)
        assert navs.lancements == []
        assert p.get("ouverture") == "non vérifiable"


# ---------------------------------------------------------------------------
# Les pannes
# ---------------------------------------------------------------------------


def _deux_offres(client, monkeypatch, navs) -> tuple[int, int]:
    """A : sa page est refusée au premier essai. B : sa page est rendue."""
    pages = {**_chaine("AAA", 20200, SANDER), **_chaine("BBB", 20201, AUTRE)}
    pages[SANDER] = _rep(SANDER, "", 403)
    pages[AUTRE] = _rep(AUTRE, PAGE_OUVERTE)
    _simuler(monkeypatch, pages, navs)
    a, b = _offre("AAA"), _offre("BBB")
    _verifier(client, a, b)
    return a, b


class TestPannes:
    def test_critere_17_navigateur_impossible_a_lancer(self, client, monkeypatch):
        navs = Navigateurs(lancement_impossible=True)
        a, b = _deux_offres(client, monkeypatch, navs)
        assert navs.lancements, "le navigateur devait être demandé"
        assert _parcours(client, a).get("ouverture") == "non vérifiable"
        assert client.get("/verification").json()["etat"] == "terminée"
        assert _parcours(client, b).get("ouverture") == "ouverte"

    def test_critere_18_page_sans_reponse_au_navigateur(self, client, monkeypatch):
        navs = Navigateurs(sans={})
        a, b = _deux_offres(client, monkeypatch, navs)
        assert (False, SANDER) in navs.lues
        assert _parcours(client, a).get("ouverture") == "non vérifiable"
        assert client.get("/verification").json()["etat"] == "terminée"
        assert _parcours(client, b).get("ouverture") == "ouverte"


# ---------------------------------------------------------------------------
# La fin du run
# ---------------------------------------------------------------------------


def _lancer_run(monkeypatch, tmp_path) -> None:
    import orchestrator.job_search.run as run
    import orchestrator.job_search.scoring.extractor as extractor
    import orchestrator.job_search.sources.france_travail as ft

    class _Source:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def fetch(self):
            return []

    profil = tmp_path / "profil.yaml"
    shutil.copy(REPO / "profiles" / "example.yaml", profil)
    monkeypatch.setattr(paths, "PROFILE_PATH", profil)
    monkeypatch.setattr(ft, "FranceTravailSource", _Source)
    monkeypatch.setattr(extractor, "ensure_models_available", lambda *a, **k: None)
    monkeypatch.setattr(extractor, "unload_model", lambda host, model: None)
    monkeypatch.setattr(run, "REPO_ROOT", tmp_path)
    (tmp_path / "data").mkdir(exist_ok=True)
    monkeypatch.setenv("OLLAMA_MODEL_TRI", "tri-test")
    monkeypatch.setenv("OLLAMA_MODEL", "precision-test")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run",
            "--profile",
            str(profil),
            "--no-remotive",
            "--no-indeed",
            "--no-eures",
            "--no-actiris",
            "--no-forem",
        ],
    )
    run.main()


class TestFinDeRun:
    def test_critere_19_fin_de_run_memes_essais(self, client, monkeypatch, tmp_path):
        oid = _offre("AAA")
        pages = _chaine("AAA", 20200, SANDER)
        pages[SANDER] = _rep(SANDER, "", 403)
        navs = Navigateurs(sans={SANDER: _rep(SANDER, PAGE_OUVERTE)})
        _simuler(monkeypatch, pages, navs)
        _lancer_run(monkeypatch, tmp_path)
        p = _parcours(client, oid)
        assert p.get("etat") == "lu"
        assert p.get("ouverture") == "ouverte"
        assert _maillon(p, SANDER).get("moyen") == "navigateur"


# ---------------------------------------------------------------------------
# Le garde-fou
# ---------------------------------------------------------------------------


class TestGardeFou:
    def test_critere_20_navigateur_impossible_sans_simulation(
        self, client, monkeypatch, _parcours_sans_navigateur
    ):
        pages = _chaine("AAA", 20200, SANDER)
        pages[SANDER] = _rep(SANDER, "", 403)
        _simuler(monkeypatch, pages)  # le navigateur n'est pas simulé
        oid = _offre("AAA")
        _verifier(client, oid)
        assert _parcours_sans_navigateur, "le garde-fou devait refuser un lancement"
        assert _parcours(client, oid).get("ouverture") == "non vérifiable"
