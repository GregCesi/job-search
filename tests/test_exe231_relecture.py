"""Tests EXE-231 — un navigateur qui ne se lance pas se voit dans GET /verification
(critères 3, 4), et un lien d'annonce qui mène au formulaire de candidature ne
ferme plus l'offre (critères 6 à 12).

Aucun test n'appelle un site ni ne lance un navigateur : le point d'appel réseau
du parcours (`parcours.reseau.lire`), le lancement du navigateur
(`parcours.reseau.lancer`) et `check_url` sont simulés. Le témoin est celui
d'EXE-218 : une offre eures dont le détail EURES mène à EDITx, dont l'API mène au
lien de l'annonce. Les listes de sites sont celles d'EXE-227, posées par ces tests
dans une copie du fichier de règles (EXE-232, critère 22).
"""

from __future__ import annotations

import importlib

import pytest
import requests

from tests import test_exe218_fermeture as t218
from tests import test_exe227_navigateur_lecture as t227

_profil = t218._profil
codes_url = t218.codes_url
client = t218.client

LIEN = (
    "https://jobs.exemple.test/Societe/744000016848741-data-engineer?oga=true&trid=abc"
)
PROPRE = "https://jobs.exemple.test/Societe/744000016848741-data-engineer"
FORMULAIRE = (
    "https://jobs.exemple.test/oneclick-ui/company/Societe/publication/0350c7a5"
)
ANNONCE = "<html><title>Senior Data Engineer</title><body>I'm interested</body></html>"
RENVOI = "renvoi vers une autre page"
INTROUVABLE = "page introuvable"


class Toile(t218.Toile):
    """La toile d'EXE-218, qui compte les demandes."""

    def __init__(self, pages: dict) -> None:
        super().__init__(pages)
        self.demandes: list[str] = []

    def __call__(self, adresse: str):
        self.demandes.append(adresse)
        return super().__call__(adresse)


def _pages(lien: str, propre=None) -> dict:
    """Le témoin, dont EDITx mène à `lien`, redirigé vers le formulaire (200) ;
    `propre`, la réponse de l'adresse sans paramètres, si elle répond."""
    pages = t218._pages_temoin()
    del pages[t218.SANDER]
    pages[t218.EDITX_API_20200] = t218._rep(
        t218.EDITX_API_20200, t218._editx(action=lien)
    )
    pages[lien] = t218._rep(
        FORMULAIRE, "<html><body>Apply</body></html>", 200, via=[(lien, 302)]
    )
    if propre is not None:
        pages[PROPRE] = propre
    return pages


def _temoin(client, monkeypatch, pages: dict) -> tuple[int, Toile]:
    toile = Toile(pages)
    t218._simuler(monkeypatch, toile)
    oid = t218._offre()
    t218._verifier(client, oid)
    return oid, toile


# ---------------------------------------------------------------------------
# Le lien qui mène au formulaire de candidature
# ---------------------------------------------------------------------------


class TestRelecture:
    def test_critere_6_adresse_sans_parametres_ouverte(self, client, monkeypatch):
        oid, _ = _temoin(client, monkeypatch, _pages(LIEN, t218._rep(PROPRE, ANNONCE)))
        t218._assert_reste(client, oid)
        assert t218._parcours(client, oid).get("ouverture") == "ouverte"

    def test_critere_7_fin_et_cle_sans_parametres(self, client, monkeypatch):
        oid, toile = _temoin(
            client, monkeypatch, _pages(LIEN, t218._rep(PROPRE, ANNONCE))
        )
        assert PROPRE in toile.demandes
        p = t218._parcours(client, oid)
        assert p["fin"] == {"forme": "page", "adresse": PROPRE}
        assert p["cle"] == PROPRE

    def test_critere_8_adresse_sans_parametres_introuvable(self, client, monkeypatch):
        oid, _ = _temoin(client, monkeypatch, _pages(LIEN, t218._rep(PROPRE, "", 404)))
        t218._assert_fermee(client, oid, INTROUVABLE)

    def test_critere_9_adresse_sans_parametres_renvoyee(self, client, monkeypatch):
        propre = t218._rep(
            "https://jobs.exemple.test/Societe",
            "<html>Jobs</html>",
            200,
            via=[(PROPRE, 301)],
        )
        oid, toile = _temoin(client, monkeypatch, _pages(LIEN, propre))
        assert PROPRE in toile.demandes
        t218._assert_fermee(client, oid, RENVOI)

    def test_critere_10_adresse_sans_parametres_refusee(self, client, monkeypatch):
        navs = t227.Navigateurs(
            sans={PROPRE: t218._rep(PROPRE, "", 403)},
            visible={PROPRE: t218._rep(PROPRE, "", 403)},
        )
        reseau = importlib.import_module("orchestrator.job_search.parcours.reseau")
        monkeypatch.setattr(reseau, "lancer", navs.lancer, raising=False)
        oid, _ = _temoin(client, monkeypatch, _pages(LIEN, t218._rep(PROPRE, "", 403)))
        t218._assert_reste(client, oid)
        p = t218._parcours(client, oid)
        assert p.get("ouverture") == "non vérifiable"
        assert p.get("fermeture") is None

    def test_critere_10_adresse_sans_parametres_sans_reponse(self, client, monkeypatch):
        pages = _pages(LIEN)
        pages[PROPRE] = requests.exceptions.Timeout(PROPRE)
        oid, _ = _temoin(client, monkeypatch, pages)
        t218._assert_reste(client, oid)
        assert t218._parcours(client, oid).get("ouverture") == "non vérifiable"

    def test_relecture_une_seule_fois(self, client, monkeypatch):
        propre = t218._rep(
            "https://jobs.exemple.test/Societe",
            "<html>Jobs</html>",
            200,
            via=[(PROPRE, 301)],
        )
        _, toile = _temoin(client, monkeypatch, _pages(LIEN, propre))
        assert toile.demandes.count(LIEN) == 1
        assert toile.demandes.count(PROPRE) == 1

    def test_relecture_ajoute_son_maillon(self, client, monkeypatch):
        oid, _ = _temoin(client, monkeypatch, _pages(LIEN, t218._rep(PROPRE, ANNONCE)))
        adresses = [m["adresse"] for m in t218._parcours(client, oid)["maillons"]]
        assert adresses[-3:] == [LIEN, FORMULAIRE, PROPRE]

    def test_critere_11_sans_parametre_de_suivi(self, client, monkeypatch):
        pages = _pages(PROPRE)
        oid, toile = _temoin(client, monkeypatch, pages)
        t218._assert_fermee(client, oid, RENVOI)
        assert toile.demandes.count(PROPRE) == 1
        assert len(toile.demandes) == 3

    def test_critere_12_fermee_par_renvoi_revient(self, client, monkeypatch):
        renvoyee = t218._rep(
            "https://jobs.exemple.test/Societe",
            "<html>Jobs</html>",
            200,
            via=[(PROPRE, 301)],
        )
        oid, _ = _temoin(client, monkeypatch, _pages(LIEN, renvoyee))
        t218._assert_fermee(client, oid, RENVOI)
        t218._simuler(monkeypatch, Toile(_pages(LIEN, t218._rep(PROPRE, ANNONCE))))
        t218._verifier(client, oid)
        t218._assert_reste(client, oid)
        assert t218._parcours(client, oid).get("ouverture") == "ouverte"


# ---------------------------------------------------------------------------
# Un navigateur qui ne se lance pas se voit
# ---------------------------------------------------------------------------


def _impossibles(client) -> list:
    rendu = client.get("/verification").json()
    assert "navigateurs_impossibles" in rendu, rendu
    return rendu["navigateurs_impossibles"]


class TestNavigateursImpossibles:
    def test_critere_3_navigateur_visible_impossible(self, client, monkeypatch):
        navs = t227.Navigateurs(lancement_impossible=True)
        t227._temoin(
            client, monkeypatch, t227.JOBAT, t227._rep(t227.JOBAT, "", 403), navs
        )
        assert True in navs.lancements
        assert "navigateur visible" in _impossibles(client)

    def test_critere_3_seul_le_visible_impossible(self, client, monkeypatch):
        navs = t227.Navigateurs(sans={t227.JOBAT: t227._rep(t227.JOBAT, "", 403)})
        lancer = navs.lancer

        def _visible_impossible(visible: bool):
            if visible:
                raise RuntimeError("Playwright Sync API inside the asyncio loop")
            return lancer(visible)

        navs.lancer = _visible_impossible
        t227._temoin(
            client, monkeypatch, t227.JOBAT, t227._rep(t227.JOBAT, "", 403), navs
        )
        assert _impossibles(client) == ["navigateur visible"]

    def test_critere_4_tous_lances(self, client, monkeypatch):
        navs = t227.Navigateurs(
            sans={t227.JOBAT: t227._rep(t227.JOBAT, "", 403)},
            visible={t227.JOBAT: t227._rep(t227.JOBAT, t227.PAGE_OUVERTE)},
        )
        t227._temoin(
            client, monkeypatch, t227.JOBAT, t227._rep(t227.JOBAT, "", 403), navs
        )
        assert navs.lancements == [False, True]
        assert _impossibles(client) == []

    def test_critere_4_aucun_demande(self, client, monkeypatch):
        navs = t227.Navigateurs(lancement_impossible=True)
        t227._temoin(
            client,
            monkeypatch,
            t227.AUTRE,
            t227._rep(t227.AUTRE, t227.PAGE_OUVERTE),
            navs,
        )
        assert navs.lancements == []
        assert _impossibles(client) == []

    def test_critere_4_vide_par_defaut(self, client, monkeypatch):
        verification = importlib.import_module("api.verification")
        avancement = importlib.import_module(
            "orchestrator.job_search.expiration.avancement"
        )
        monkeypatch.setattr(verification, "AVANCEMENT", avancement.Avancement())
        assert _impossibles(client) == []


@pytest.fixture(autouse=True)
def _listes(tmp_path, monkeypatch):
    t227.poser_listes(tmp_path, monkeypatch, **t227.LISTES)


@pytest.fixture(autouse=True)
def _avancement_neuf(monkeypatch):
    """Un avancement neuf pour chaque test : la liste est celle de sa vérification."""
    verification = importlib.import_module("api.verification")
    avancement = importlib.import_module(
        "orchestrator.job_search.expiration.avancement"
    )
    monkeypatch.setattr(verification, "AVANCEMENT", avancement.Avancement())
