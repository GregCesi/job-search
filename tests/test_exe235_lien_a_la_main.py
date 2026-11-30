"""Tests EXE-235, critères 1 à 18 — je donne un lien à une offre qui n'en a pas,
et la vérification part de ce lien.

Aucun test n'appelle un site : le point d'appel réseau du parcours
(`parcours.reseau.lire`) et `check_url` sont simulés, avec l'outillage de
tests/test_exe218_fermeture.py (une réponse par adresse, une adresse inconnue ne
répond pas) et la base de tests/test_exe223_verifier_tout.py. Les navigateurs sont
impossibles à lancer (tests/conftest.py).

« Une offre sans adresse » : une offre de source « manuel » dont l'adresse est vide.
"""

from __future__ import annotations

import sqlite3

import pytest
import requests

import orchestrator.job_search.paths as paths
from tests import test_exe218_fermeture as t218
from tests import test_exe223_verifier_tout as t223
from tests import test_exe225_verification as t225
from tests import test_exe232_causes as t232

_profil = t223._profil
_codes_url = t223._codes_url
_sans_pieces = t225._sans_pieces
client = t223.client
horloge = t225.horloge
listes = t232.listes

LIEN = "https://employeur.test/jobs/ai-engineer"
AUTRE_LIEN = "https://employeur.test/jobs/ml-engineer"
INDEED = "https://be.indeed.com/viewjob?jk=abc"
PAGE_OUVERTE = "<html><title>AI engineer</title><body>Postulez ici</body></html>"


class Toile:
    """Une réponse par adresse ; une adresse inconnue ne répond pas."""

    def __init__(self) -> None:
        self.pages: dict = {}
        self.demandes: list[str] = []

    def __call__(self, adresse: str):
        self.demandes.append(adresse)
        rep = self.pages.get(adresse)
        if rep is None:
            raise requests.exceptions.Timeout(adresse)
        return rep


@pytest.fixture
def toile(monkeypatch) -> Toile:
    t = Toile()
    t218._simuler(monkeypatch, t)
    return t


def _sans_adresse(etat: str | None = None, **autres) -> int:
    oid = t223._offre(**autres)
    with sqlite3.connect(paths.DB_PATH) as conn:
        conn.execute("UPDATE offers SET url = '' WHERE id = ?", (oid,))
    if etat is not None:
        t223._etat(oid, etat)
    return oid


def _route(oid: int) -> str:
    return f"/offers/{oid}/lien-a-la-main"


def _lien(client, oid: int) -> dict:
    r = client.get(_route(oid))
    assert r.status_code == 200, r.text
    return r.json()


def _donner(client, oid: int, url: str, attendu: int = 204):
    r = client.put(_route(oid), json={"url": url})
    assert r.status_code == attendu, r.text
    return r


def _ouverte(toile: Toile, adresse: str = LIEN) -> None:
    toile.pages[adresse] = t218._rep(adresse, PAGE_OUVERTE)


def _introuvable(toile: Toile, adresse: str = LIEN) -> None:
    toile.pages[adresse] = t218._rep(adresse, "<html>Not found</html>", 404)


def _marques(client, oid: int) -> list[str]:
    return t218._file(client, oid)["marques"]


def _verifiees(client) -> dict[int, dict]:
    v = t225._verification(client)
    assert v["etat"] == "terminée", v
    return {o["id"]: o for o in v["verifiees"]}


def _premier_maillon(client, oid: int) -> str:
    maillons = t218._parcours(client, oid)["maillons"]
    assert maillons, maillons
    return maillons[0]["adresse"]


# ---------------------------------------------------------------------------
# Donner, lire, refuser
# ---------------------------------------------------------------------------


class TestDonnerLireRefuser:
    def test_critere_01_sans_adresse_modifiable(self, client):
        oid = _sans_adresse()
        assert _lien(client, oid) == {"url": None, "modifiable": True}

    @pytest.mark.parametrize("source", ["eures", "manuel"])
    def test_critere_02_avec_adresse_non_modifiable(self, client, source):
        oid = t223._offre(source=source)
        assert _lien(client, oid) == {"url": None, "modifiable": False}

    def test_critere_03_donner_puis_lire(self, client, toile):
        oid = _sans_adresse()
        _donner(client, oid, LIEN)
        assert _lien(client, oid) == {"url": LIEN, "modifiable": True}
        assert toile.demandes == []

    @pytest.mark.parametrize("source", ["eures", "manuel"])
    def test_critere_04_avec_adresse_refuse_409(self, client, toile, source):
        oid = t223._offre(source=source)
        r = _donner(client, oid, LIEN, 409)
        detail = r.json()["detail"]
        assert isinstance(detail, str) and "lien" in detail.lower()
        assert _lien(client, oid) == {"url": None, "modifiable": False}
        t218._verifier(client, oid)
        assert LIEN not in toile.demandes

    def test_critere_05_ftp_refuse_422_lien_inchange(self, client):
        oid = _sans_adresse()
        _donner(client, oid, LIEN)
        r = _donner(client, oid, "ftp://employeur.test/x", 422)
        detail = r.json()["detail"]
        assert isinstance(detail, str) and "http" in detail
        assert "doit" in detail
        assert _lien(client, oid)["url"] == LIEN

    def test_critere_06_sans_schema_refuse_422(self, client):
        oid = _sans_adresse()
        _donner(client, oid, "employeur.test/x", 422)
        assert _lien(client, oid)["url"] is None

    def test_critere_07_offre_inconnue_404(self, client):
        assert client.get(_route(987654)).status_code == 404
        r = client.put(_route(987654), json={"url": LIEN})
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# La ligne de l'offre
# ---------------------------------------------------------------------------


class TestLigne:
    def test_critere_08_sans_lien_puis_jamais_verifiee(self, client):
        oid = _sans_adresse()
        assert "sans lien" in t223._ligne(client, oid)["marques"]
        _donner(client, oid, LIEN)
        marques = _marques(client, oid)
        assert "sans lien" not in marques
        assert "jamais vérifiée" in marques


# ---------------------------------------------------------------------------
# La vérification part du lien
# ---------------------------------------------------------------------------


class TestVerification:
    def test_critere_09_premier_maillon(self, client, toile):
        oid = _sans_adresse()
        _ouverte(toile)
        _donner(client, oid, LIEN)
        t218._verifier(client, oid)
        assert _premier_maillon(client, oid) == LIEN

    def test_critere_10_page_200_ouverte(self, client, toile):
        oid = _sans_adresse()
        _ouverte(toile)
        _donner(client, oid, LIEN)
        t218._verifier(client, oid)
        assert t218._parcours(client, oid)["ouverture"] == "ouverte"
        assert "jamais vérifiée" not in _marques(client, oid)

    def test_critere_11_page_404_fermee_sortie(self, client, toile):
        oid = _sans_adresse()
        _introuvable(toile)
        _donner(client, oid, LIEN)
        t218._verifier(client, oid)
        t218._assert_fermee(client, oid, "page introuvable")

    def test_critere_12_verifier_tout(self, client, toile, horloge):
        oid = _sans_adresse()
        _ouverte(toile)
        _donner(client, oid, LIEN)
        t225._tout(client)
        verifiees = _verifiees(client)
        assert oid in verifiees
        assert verifiees[oid]["resultat"] == "ouverte"

    def test_critere_13_indeed_a_la_main(self, client, toile, horloge, listes):
        listes(a_la_main=["indeed.com"])
        oid = _sans_adresse()
        toile.pages[INDEED] = t218._rep(INDEED, "", 403)
        _donner(client, oid, INDEED)
        t225._tout(client)
        p = t218._parcours(client, oid)
        assert p["ouverture"] == "non vérifiable"
        assert p["cause"] == "site laissé à la main : indeed.com"
        r = client.get("/verification/a-la-main")
        assert r.status_code == 200, r.text
        offres = {o["id"]: o for o in r.json()["offres"]}
        assert oid in offres, r.json()
        assert offres[oid]["adresse"] == INDEED

    def test_critere_14_candidature_en_cours(self, client, toile, horloge):
        oid = _sans_adresse(
            "candidature_envoyee", titre="Ingénieur IA", entreprise="Aerospacelab"
        )
        _ouverte(toile)
        _donner(client, oid, LIEN)
        t225._tout(client)
        assert oid in _verifiees(client)
        assert _premier_maillon(client, oid) == LIEN


# ---------------------------------------------------------------------------
# Changer ou retirer le lien
# ---------------------------------------------------------------------------


def _lue_ouverte(client, toile: Toile) -> int:
    """Les critères 3 et 10 : le lien donné, la page lue ouverte."""
    oid = _sans_adresse()
    _ouverte(toile)
    _donner(client, oid, LIEN)
    t218._verifier(client, oid)
    assert t218._parcours(client, oid)["ouverture"] == "ouverte"
    return oid


class TestChangerRetirer:
    def test_critere_15_retirer(self, client, toile, horloge):
        oid = _lue_ouverte(client, toile)
        demandes = len(toile.demandes)
        _donner(client, oid, "")
        assert len(toile.demandes) == demandes
        assert _lien(client, oid) == {"url": None, "modifiable": True}
        assert "sans lien" in t223._ligne(client, oid)["marques"]
        p = t218._parcours(client, oid)
        assert p["maillons"] == []
        assert p["ouverture"] is None
        t225._tout(client)
        assert oid not in _verifiees(client)

    def test_critere_16_changer(self, client, toile):
        oid = _lue_ouverte(client, toile)
        demandes = len(toile.demandes)
        _donner(client, oid, AUTRE_LIEN)
        assert len(toile.demandes) == demandes
        p = t218._parcours(client, oid)
        assert p["maillons"] == []
        assert p["ouverture"] is None
        assert "jamais vérifiée" in _marques(client, oid)
        _ouverte(toile, AUTRE_LIEN)
        t218._verifier(client, oid)
        assert _premier_maillon(client, oid) == AUTRE_LIEN

    def test_critere_17_fermee_revient(self, client, toile):
        oid = _sans_adresse()
        _introuvable(toile)
        _donner(client, oid, LIEN)
        t218._verifier(client, oid)
        t218._assert_fermee(client, oid, "page introuvable")
        _donner(client, oid, AUTRE_LIEN)
        a = t218._file(client, oid)
        assert a["file"] == "principale", a
        assert a["motif"] is None
        assert "jamais vérifiée" in a["marques"]

    def test_critere_18_meme_adresse(self, client, toile):
        oid = _lue_ouverte(client, toile)
        _donner(client, oid, LIEN)
        p = t218._parcours(client, oid)
        assert p["ouverture"] == "ouverte"
        assert p["maillons"][0]["adresse"] == LIEN
