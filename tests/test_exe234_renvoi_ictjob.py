"""Tests EXE-234 — un lien renvoyé vers une page plus haute de son site ferme
l'offre (critères 1 à 9), une adresse de racine qui porte un paramètre de l'offre
n'est pas une page d'accueil (critères 10, 11), et une offre ictjob est jugée sur
la page où mène son bouton (critères 12 à 22).

Outillage de `test_exe218_fermeture.py` : aucun test n'appelle un site ni ne lance
un navigateur, le point d'appel réseau du parcours (`parcours.reseau.lire`), le
lancement du navigateur (`parcours.reseau.lancer`) et `check_url` sont simulés.
Témoin : une offre eures dont le détail EURES mène directement au lien du critère.
"""

from __future__ import annotations

import importlib

import pytest

import orchestrator.job_search.paths as paths
from orchestrator.job_search.parcours.ouverture import charger_phrases
from tests import test_exe218_fermeture as t218
from tests import test_exe227_navigateur_lecture as t227

_profil = t218._profil
codes_url = t218.codes_url
client = t218.client

EURES = t218.EURES_API.format(id="AAA")
RENVOI = "renvoi vers une autre page"
PHRASE = "la page dit que l'offre est fermée"
INTROUVABLE = "page introuvable"
PAS_DE_LIEN = "pas de lien direct pour postuler"

LIEN = "https://employeur.test/careers/ai-engineer"
CAREERS = "https://employeur.test/careers"

ANNONCE_ICTJOB = "https://www.ictjob.be/en/job/x/12-295078"
APPLY_EXTERNAL = "https://www.ictjob.be/en/apply-external?id=295078"
EMPLOYEUR = "https://apply.employeur.test/?pid=AbC"
FORMULAIRE = "<html><body><form><input name='nom'></form></body></html>"
PHRASE_CREAM = (
    "Nous n'avons pas pu trouver la référence de l'offre d'emploi requise pour "
    "commencer votre candidature."
)
PHRASE_15 = "pu trouver la référence de l'offre"
PHRASES_AUJOURDHUI = [
    "n'est plus disponible",
    "no longer available",
    "has been filled",
    "n'existe pas ou plus",
    "offer not found",
]


class Toile(t218.Toile):
    """La toile d'EXE-218, qui compte les demandes."""

    def __init__(self, pages: dict) -> None:
        super().__init__(pages)
        self.demandes: list[str] = []

    def __call__(self, adresse: str):
        self.demandes.append(adresse)
        return super().__call__(adresse)


def _pages(lien: str, rep) -> dict:
    """Le détail EURES mène à `lien`, qui répond `rep`."""
    return {EURES: t218._rep(EURES, t218._eures(lien)), lien: rep}


def _vers(lien: str, arrivee: str, texte: str = "<html>Jobs</html>"):
    """`lien` renvoyé (301) vers `arrivee`, qui répond 200."""
    return t218._rep(arrivee, texte, 200, via=[(lien, 301)])


def _temoin(client, monkeypatch, pages: dict, navs=None) -> tuple[int, Toile]:
    toile = Toile(pages)
    t218._simuler(monkeypatch, toile)
    reseau = importlib.import_module("orchestrator.job_search.parcours.reseau")
    navs = navs if navs is not None else t227.Navigateurs()
    monkeypatch.setattr(reseau, "lancer", navs.lancer, raising=False)
    oid = t218._offre()
    t218._verifier(client, oid)
    return oid, toile


def _ouverture(client, oid: int) -> str | None:
    return t218._parcours(client, oid).get("ouverture")


def _sorties(client) -> list[dict]:
    r = client.get("/a-postuler/sorties")
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Un lien renvoyé vers une page plus haute de son site
# ---------------------------------------------------------------------------


class TestPagePlusHaute:
    def test_critere_1_fermee_par_renvoi(self, client, monkeypatch):
        oid, _ = _temoin(client, monkeypatch, _pages(LIEN, _vers(LIEN, CAREERS)))
        p = t218._parcours(client, oid)
        assert p.get("ouverture") == "fermée"
        assert (p.get("fermeture") or {}).get("signe") == RENVOI
        assert (p.get("fermeture") or {}).get("site") == "employeur.test"

    def test_critere_2_sort_de_sa_file(self, client, monkeypatch):
        oid, _ = _temoin(client, monkeypatch, _pages(LIEN, _vers(LIEN, CAREERS)))
        a = t218._file(client, oid)
        assert a["file"] is None
        assert a["motif"] == "annonce expirée"
        lues = [s for s in _sorties(client) if s["id"] == oid]
        assert len(lues) == 1, _sorties(client)
        assert lues[0]["signe"] == RENVOI

    def test_critere_3_www_de_difference(self, client, monkeypatch):
        arrivee = "https://www.employeur.test/careers"
        oid, _ = _temoin(client, monkeypatch, _pages(LIEN, _vers(LIEN, arrivee)))
        t218._assert_fermee(client, oid, RENVOI)

    @pytest.mark.parametrize(
        "arrivee",
        [
            "https://employeur.test/careers/ai-engineer/",
            "https://employeur.test/fr/careers/ai-engineer",
            "https://employeur.test/careers/ai-engineer/apply",
            "https://autre.test/careers",
        ],
        ids=["critere_4", "critere_5", "critere_6", "critere_7"],
    )
    def test_criteres_4_a_7_ouverte(self, client, monkeypatch, arrivee):
        oid, _ = _temoin(client, monkeypatch, _pages(LIEN, _vers(LIEN, arrivee)))
        assert _ouverture(client, oid) == "ouverte"

    def test_critere_8_relecture_sans_suivi_ouverte(self, client, monkeypatch):
        lien = LIEN + "?utm_source=actiris"
        pages = _pages(lien, _vers(lien, CAREERS))
        pages[LIEN] = t218._rep(LIEN, "<html>AI Engineer</html>")
        oid, toile = _temoin(client, monkeypatch, pages)
        assert _ouverture(client, oid) == "ouverte"
        adresses = [m["adresse"] for m in t218._parcours(client, oid)["maillons"]]
        assert adresses[-3:] == [lien, CAREERS, LIEN]
        assert toile.demandes.count(LIEN) == 1

    def test_critere_9_relecture_encore_renvoyee(self, client, monkeypatch):
        lien = LIEN + "?utm_source=actiris"
        pages = _pages(lien, _vers(lien, CAREERS))
        pages[LIEN] = _vers(LIEN, CAREERS)
        oid, _ = _temoin(client, monkeypatch, pages)
        t218._assert_fermee(client, oid, RENVOI)


# ---------------------------------------------------------------------------
# Une adresse de racine qui désigne une offre
# ---------------------------------------------------------------------------


class TestRacine:
    def test_critere_10_racine_avec_parametre(self, client, monkeypatch):
        rep = t218._rep(EMPLOYEUR, FORMULAIRE)
        oid, _ = _temoin(client, monkeypatch, _pages(EMPLOYEUR, rep))
        assert _ouverture(client, oid) == "ouverte"
        t218._assert_reste(client, oid)
        assert t218._file(client, oid)["motif"] != PAS_DE_LIEN

    @pytest.mark.parametrize(
        "lien",
        ["https://employeur.test/?utm_source=actiris", "https://employeur.test"],
        ids=["critere_11_suivi", "critere_11_nu"],
    )
    def test_critere_11_racine_avec_suivi(self, client, monkeypatch, lien):
        rep = t218._rep(lien, "<html>Bienvenue</html>")
        oid, _ = _temoin(client, monkeypatch, _pages(lien, rep))
        a = t218._file(client, oid)
        assert a["file"] is None
        assert a["motif"] == PAS_DE_LIEN


# ---------------------------------------------------------------------------
# Une offre ictjob jugée là où mène son bouton
# ---------------------------------------------------------------------------


def _annonce(lien_apply: str | None = APPLY_EXTERNAL, adresse=ANNONCE_ICTJOB):
    bouton = (
        f'<a class="apply" href="{lien_apply.replace("&", "&amp;")}">Apply</a>'
        if lien_apply
        else ""
    )
    return t218._rep(
        adresse, f"<html><body><h1>Data Engineer</h1>{bouton}</body></html>"
    )


def _apply_external(cible: str | None = EMPLOYEUR, code: int = 200):
    echappee = cible.replace("/", "\\/") if cible else None
    script = (
        f'<script>window.location.replace("{echappee}");</script>' if echappee else ""
    )
    texte = (
        "<html><body><p>You are being redirected to the job posting...</p>"
        f"{script}</body></html>"
    )
    return t218._rep(APPLY_EXTERNAL, texte, code)


def _ictjob(employeur=None, annonce=None, apply=None) -> dict:
    pages = _pages(ANNONCE_ICTJOB, annonce if annonce is not None else _annonce())
    pages[APPLY_EXTERNAL] = apply if apply is not None else _apply_external()
    pages[EMPLOYEUR] = (
        employeur if employeur is not None else t218._rep(EMPLOYEUR, FORMULAIRE)
    )
    return pages


class TestIctjob:
    def test_critere_12_fin_chez_l_employeur(self, client, monkeypatch):
        oid, _ = _temoin(client, monkeypatch, _ictjob())
        p = t218._parcours(client, oid)
        assert p.get("ouverture") == "ouverte"
        assert p["fin"]["adresse"] == EMPLOYEUR

    def test_critere_13_maillons(self, client, monkeypatch):
        oid, _ = _temoin(client, monkeypatch, _ictjob())
        maillons = t218._parcours(client, oid)["maillons"]
        assert [(m["adresse"], m["reponse"]) for m in maillons[1:]] == [
            (ANNONCE_ICTJOB, 200),
            (APPLY_EXTERNAL, 200),
            (EMPLOYEUR, 200),
        ]

    def test_critere_14_phrase_chez_l_employeur(self, client, monkeypatch):
        texte = f"<html><body><h1>404 PAGE INTROUVABLE.</h1><p>{PHRASE_CREAM}</p>"
        employeur = t218._rep(EMPLOYEUR, texte + "</body></html>")
        oid, _ = _temoin(client, monkeypatch, _ictjob(employeur=employeur))
        p = t218._parcours(client, oid)
        assert p.get("ouverture") == "fermée"
        fermeture = p.get("fermeture") or {}
        assert fermeture.get("signe") == PHRASE
        assert fermeture.get("site") == "apply.employeur.test"
        assert fermeture.get("phrase") == PHRASE_15

    def test_critere_15_phrase_dans_le_fichier(self):
        phrases = charger_phrases(paths.REPO_ROOT / "profiles" / "a_postuler.yaml")
        assert PHRASE_15 in phrases
        assert all(p in phrases for p in PHRASES_AUJOURDHUI)

    def test_critere_16_employeur_404(self, client, monkeypatch):
        employeur = t218._rep(EMPLOYEUR, "", 404)
        oid, _ = _temoin(client, monkeypatch, _ictjob(employeur=employeur))
        p = t218._parcours(client, oid)
        assert p.get("ouverture") == "fermée"
        assert (p.get("fermeture") or {}).get("signe") == INTROUVABLE

    def test_critere_17_employeur_refuse(self, client, monkeypatch):
        refus = t218._rep(EMPLOYEUR, "", 403)
        navs = t227.Navigateurs(sans={EMPLOYEUR: refus}, visible={EMPLOYEUR: refus})
        oid, _ = _temoin(client, monkeypatch, _ictjob(employeur=refus), navs)
        p = t218._parcours(client, oid)
        assert navs.lancements == [False, True]
        assert p.get("ouverture") == "non vérifiable"
        assert p.get("cause") == "refusée par le site"

    def test_critere_18_formulaire_ictjob(self, client, monkeypatch):
        form = "https://www.ictjob.be/en/apply/x/343456"
        pages = _pages(form, t218._rep(form, FORMULAIRE))
        oid, toile = _temoin(client, monkeypatch, pages)
        p = t218._parcours(client, oid)
        assert p.get("ouverture") == "ouverte"
        assert p["fin"]["adresse"] == form
        assert [d for d in toile.demandes if "ictjob" in d] == [form]

    def test_critere_19_annonce_404(self, client, monkeypatch):
        annonce = t218._rep(
            ANNONCE_ICTJOB,
            f'<html><a href="{APPLY_EXTERNAL}">Apply</a></html>',
            404,
        )
        oid, toile = _temoin(client, monkeypatch, _ictjob(annonce=annonce))
        p = t218._parcours(client, oid)
        assert p.get("ouverture") == "fermée"
        assert (p.get("fermeture") or {}).get("site") == "www.ictjob.be"
        assert APPLY_EXTERNAL not in toile.demandes

    @pytest.mark.parametrize(
        "apply",
        [_apply_external(cible=None), _apply_external(code=500)],
        ids=["critere_20_sans_adresse", "critere_21_erreur_500"],
    )
    def test_criteres_20_21_reste_sur_l_annonce(self, client, monkeypatch, apply):
        oid, toile = _temoin(client, monkeypatch, _ictjob(apply=apply))
        p = t218._parcours(client, oid)
        assert APPLY_EXTERNAL in toile.demandes
        assert p.get("ouverture") == "ouverte"
        assert p["fin"]["adresse"] == ANNONCE_ICTJOB

    def test_critere_22_autre_site_non_suivi(self, client, monkeypatch):
        autre = "https://jobs.autre.test/job/12345"
        lien = "https://jobs.autre.test/en/apply-external?id=12345"
        pages = _pages(autre, _annonce(lien_apply=lien, adresse=autre))
        pages[lien] = t218._rep(lien, "<html>x</html>")
        oid, toile = _temoin(client, monkeypatch, pages)
        p = t218._parcours(client, oid)
        assert lien not in toile.demandes
        assert p.get("ouverture") == "ouverte"
        assert p["fin"]["adresse"] == autre


@pytest.fixture(autouse=True)
def _avancement_neuf(monkeypatch):
    verification = importlib.import_module("api.verification")
    avancement = importlib.import_module(
        "orchestrator.job_search.expiration.avancement"
    )
    monkeypatch.setattr(verification, "AVANCEMENT", avancement.Avancement())
