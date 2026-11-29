"""Tests EXE-232, critères 3 à 19 — les trois essais pour chaque offre et chaque
site, et la cause de chaque « non vérifiable ».

Aucun test n'appelle un site ni ne lance un navigateur : le point d'appel réseau
du parcours, le lancement du navigateur et `check_url` sont simulés, avec
l'outillage de tests/test_exe227_navigateur_lecture.py (le témoin d'EXE-218 : une
offre eures dont le détail EURES mène à EDITx, dont l'API mène à la page suivie).
Chaque test pose ses listes de sites dans une copie du fichier de règles
(critère 22). La cause se lit par GET /offers/{id}/parcours, sous la clé `cause`.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import yaml

from tests import test_exe223_verifier_tout as t223
from tests import test_exe227_navigateur_lecture as t227
from tests import test_exe228_a_la_main as t228

_profil = t227._profil
_codes_url = t227._codes_url
client = t227.client
_rep = t227._rep

CONTROLE = "contrôle anti-robot"
REFUSEE = "refusée par le site"

UN_INSTANT = "<html><head><title>Un instant…</title></head><body></body></html>"
VERIFY = (
    "<html><head><title>Just a check</title></head>"
    "<body><p>Verify you are human</p></body></html>"
)
CONTROLE_TEST = "https://emplois.controle.test/offres/python/{num}"
INDEED = "https://be.indeed.com/viewjob?jk=a1b2c3d4e5f6"


@pytest.fixture
def listes(tmp_path, monkeypatch):
    """Pose les listes du test dans une copie du fichier de règles."""

    def _poser(fenetre_visible=(), a_la_main=(), **autres):
        return t227.poser_listes(
            tmp_path,
            monkeypatch,
            fenetre_visible=list(fenetre_visible),
            a_la_main=list(a_la_main),
            **autres,
        )

    return _poser


def _bloquee(page: str, texte: str = UN_INSTANT, code: int = 403):
    """Une page refusée au programme et aux deux navigateurs."""
    return t227.Navigateurs(
        sans={page: _rep(page, texte, code)}, visible={page: _rep(page, texte, code)}
    )


def _cause(p: dict):
    assert "cause" in p, p
    return p["cause"]


# ---------------------------------------------------------------------------
# Les trois essais pour chaque offre et chaque site
# ---------------------------------------------------------------------------


class TestTroisEssais:
    def test_critere_3_tout_site_fenetre_visible(self, client, monkeypatch, listes):
        listes(fenetre_visible=["*"])
        page = t227.AUTRE
        navs = t227.Navigateurs(
            sans={page: _rep(page, "Access denied", 403)},
            visible={page: _rep(page, t227.PAGE_OUVERTE)},
        )
        p = t227._temoin(client, monkeypatch, page, _rep(page, "", 403), navs)
        assert navs.lancements == [False, True]
        assert p.get("ouverture") == "ouverte"
        assert t227._maillon(p, page).get("moyen") == "navigateur visible"

    def test_critere_4_a_la_main_aucun_navigateur(self, client, monkeypatch, listes):
        listes(fenetre_visible=["*"], a_la_main=["exemple.be"])
        page = t227.AUTRE
        navs = t227.Navigateurs(
            sans={page: _rep(page, t227.PAGE_OUVERTE)},
            visible={page: _rep(page, t227.PAGE_OUVERTE)},
        )
        p = t227._temoin(client, monkeypatch, page, _rep(page, "", 403), navs)
        assert navs.lancements == []
        assert navs.lues == []
        assert p.get("ouverture") == "non vérifiable"

    def test_critere_5_deux_offres_du_meme_site(self, client, monkeypatch, listes):
        listes(fenetre_visible=["*"])
        page_a = CONTROLE_TEST.format(num=4100001)
        page_b = CONTROLE_TEST.format(num=4100002)
        pages = {
            **t227._chaine("AAA", 20300, page_a),
            **t227._chaine("BBB", 20301, page_b),
        }
        pages[page_a] = _rep(page_a, UN_INSTANT, 403)
        pages[page_b] = _rep(page_b, UN_INSTANT, 403)
        navs = t227.Navigateurs(
            sans={
                page_a: _rep(page_a, UN_INSTANT, 403),
                page_b: _rep(page_b, UN_INSTANT, 403),
            },
            visible={
                page_a: _rep(page_a, UN_INSTANT, 403),
                page_b: _rep(page_b, UN_INSTANT, 403),
            },
        )
        t227._simuler(monkeypatch, pages, navs)
        a, b = t227._offre("AAA"), t227._offre("BBB")
        t227._verifier(client, a, b)
        sans = [adresse for visible, adresse in navs.lues if not visible]
        avec = [adresse for visible, adresse in navs.lues if visible]
        assert sorted(sans) == sorted([page_a, page_b])
        assert sorted(avec) == sorted([page_a, page_b])
        for oid in (a, b):
            assert t227._parcours(client, oid).get("ouverture") == "non vérifiable"


# ---------------------------------------------------------------------------
# La cause d'un « non vérifiable »
# ---------------------------------------------------------------------------


def _eures_sans_lien(source_id: str) -> dict:
    eures = t227.EURES_API.format(id=source_id)
    corps = {"jvProfiles": {"fr": {"applicationInstructions": ["<p>Envoyez</p>"]}}}
    return {eures: _rep(eures, json.dumps(corps))}


def _editx(source_id: str, num: int, data: dict) -> dict:
    pages = t227._chaine(source_id, num, t227.AUTRE)
    editx = t227.EDITX_API.format(num=num)
    pages[editx] = _rep(editx, json.dumps(data))
    return pages


def _lire(client, monkeypatch, pages: dict, navs=None, source_id="AAA") -> dict:
    t227._simuler(monkeypatch, pages, navs)
    oid = t227._offre(source_id)
    t227._verifier(client, oid)
    return t227._parcours(client, oid)


class TestCause:
    @pytest.mark.parametrize(
        "texte", [UN_INSTANT, VERIFY], ids=["critere_6", "critere_7"]
    )
    def test_criteres_6_7_controle_anti_robot(self, client, monkeypatch, listes, texte):
        listes(fenetre_visible=["*"])
        page = t227.AUTRE
        navs = _bloquee(page, texte)
        p = t227._temoin(client, monkeypatch, page, _rep(page, "", 403), navs)
        assert p.get("ouverture") == "non vérifiable"
        assert _cause(p) == CONTROLE

    def test_critere_8_refusee_sans_phrase(self, client, monkeypatch, listes):
        listes(fenetre_visible=["*"])
        page = t227.AUTRE
        navs = _bloquee(page, "<html><title>Forbidden</title></html>")
        p = t227._temoin(client, monkeypatch, page, _rep(page, "", 403), navs)
        assert _cause(p) == REFUSEE

    def test_critere_9_pas_de_reponse(self, client, monkeypatch, listes):
        listes(fenetre_visible=["*"])
        navs = t227.Navigateurs()
        p = t227._temoin(client, monkeypatch, t227.AUTRE, None, navs)
        assert navs.lancements == [False, True]
        assert p.get("ouverture") == "non vérifiable"
        assert _cause(p) == "pas de réponse du site"

    @pytest.mark.parametrize(
        "code, cause",
        [(500, "erreur du site"), (429, "trop de demandes")],
        ids=["critere_10", "critere_11"],
    )
    def test_criteres_10_11_erreur_et_trop_de_demandes(
        self, client, monkeypatch, listes, code, cause
    ):
        listes(fenetre_visible=["*"])
        page = t227.AUTRE
        navs = t227.Navigateurs()
        p = t227._temoin(client, monkeypatch, page, _rep(page, "", code), navs)
        assert navs.lancements == []
        assert p.get("ouverture") == "non vérifiable"
        assert _cause(p) == cause

    def test_critere_12_candidature_par_mail(self, client, monkeypatch, listes):
        listes(fenetre_visible=["*"])
        data = {
            "openToApply": True,
            "applicationType": "url",
            "applicationAction": "mailto:jobs@acme.test",
        }
        p = _lire(client, monkeypatch, _editx("AAA", 20400, data))
        assert p.get("ouverture") == "non vérifiable"
        assert _cause(p) == "candidature par mail"

    def test_critere_13_site_laisse_a_la_main(self, client, monkeypatch, listes):
        listes(fenetre_visible=["*"], a_la_main=["indeed.com"])
        navs = t227.Navigateurs()
        p = t227._temoin(client, monkeypatch, INDEED, _rep(INDEED, "", 403), navs)
        assert navs.lancements == []
        assert _cause(p) == "site laissé à la main : indeed.com"

    def test_critere_14_navigateur_impossible(self, client, monkeypatch, listes):
        listes(fenetre_visible=["*"])
        page = t227.AUTRE
        navs = t227.Navigateurs(lancement_impossible=True)
        p = t227._temoin(client, monkeypatch, page, _rep(page, "", 403), navs)
        assert p.get("ouverture") == "non vérifiable"
        assert _cause(p) == "navigateur impossible à lancer"

    def test_critere_15_lien_introuvable(self, client, monkeypatch, listes):
        listes()
        p = _lire(client, monkeypatch, _eures_sans_lien("AAA"))
        assert p.get("ouverture") == "non vérifiable"
        assert _cause(p) == "lien de candidature introuvable"

    def test_critere_16_editx_ne_le_dit_pas(self, client, monkeypatch, listes):
        listes()
        data = {"applicationType": "editx"}
        p = _lire(client, monkeypatch, _editx("AAA", 20401, data))
        assert p.get("ouverture") == "non vérifiable"
        assert _cause(p) == "EDITx ne le dit pas"

    @pytest.mark.parametrize(
        "reponse, ouverture",
        [
            (_rep(t227.AUTRE, t227.PAGE_OUVERTE), "ouverte"),
            (_rep(t227.AUTRE, "Not found", 404), "fermée"),
        ],
        ids=["ouverte", "fermee"],
    )
    def test_critere_17_ouverte_ou_fermee_sans_cause(
        self, client, monkeypatch, listes, reponse, ouverture
    ):
        listes(fenetre_visible=["*"])
        p = t227._temoin(client, monkeypatch, t227.AUTRE, reponse, t227.Navigateurs())
        assert p.get("ouverture") == ouverture
        assert _cause(p) is None

    def test_critere_18_phrase_retiree(self, client, monkeypatch, listes):
        regles = yaml.safe_load(
            (t227.REPO / "profiles" / "a_postuler.yaml").read_text(encoding="utf-8")
        )
        phrases = regles["parcours"].get("phrases_controle") or []
        listes(
            fenetre_visible=["*"],
            phrases_controle=[ph for ph in phrases if ph != "un instant"],
        )
        page = t227.AUTRE
        p = t227._temoin(client, monkeypatch, page, _rep(page, "", 403), _bloquee(page))
        assert _cause(p) == REFUSEE


# ---------------------------------------------------------------------------
# La cause dans la liste à vérifier à la main
# ---------------------------------------------------------------------------


@pytest.fixture
def toile(monkeypatch):
    t = t228.Toile()
    reseau = t227._reseau()
    monkeypatch.setattr(reseau, "lire", t)
    monkeypatch.setattr(reseau, "attendre", lambda secondes: None)
    return t


def test_critere_19_a_la_main_rend_la_cause(client, toile, listes):
    """P : sa page de fin répond 500 ; E : sa page ne répond pas, et le navigateur
    ne se lance pas (garde-fou de tests/conftest.py)."""
    listes()
    p = t223._offre(
        titre="Développeur Laravel", entreprise="Sander", url=t228._adresse("p")
    )
    e = t223._offre(
        titre="Data scientist",
        entreprise="Datacorp",
        domaine="data_science",
        url=t228._adresse("e"),
    )
    toile.pages[t228._adresse("p")] = SimpleNamespace(
        chaine=[(t228._adresse("p"), 302), (t228.FIN_P, 500)], texte=""
    )
    toile.coupees.add(t228._adresse("e"))
    t223._tout(client)
    offres = {o["id"]: o for o in t228._a_la_main(client)}
    assert set(offres) == {p, e}, offres
    assert offres[p].get("cause") == "erreur du site"
    assert offres[e].get("cause") == "navigateur impossible à lancer"
