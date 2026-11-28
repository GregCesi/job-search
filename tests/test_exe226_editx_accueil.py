"""Tests EXE-226 — une offre EDITx en ligne est dite ouverte, une offre dont le
lien de candidature est une page d'accueil sort avec son motif, et une ligne que
la machine n'a pas pu vérifier le dit.

Outillage de `test_exe218_fermeture.py` : aucun test n'appelle un site, chaque
réponse est simulée en remplaçant le point d'appel réseau du parcours
(`parcours.reseau.lire`) et `check_url`. La base et le profil vivent dans un
dossier temporaire (fixture `_isolate_db_path` de conftest.py).

Témoin EDITx : une offre eures dont le détail EURES mène à l'annonce EDITx 20200.
Témoin page d'accueil : une offre eures dont le détail EURES mène directement au
lien de candidature du critère.
"""

import json

from orchestrator.job_search.suivi import etats as suivi_etats
from orchestrator.job_search.suivi import storage as suivi_storage
from tests import test_exe218_fermeture as t218

# Fixtures de l'outillage d'EXE-218.
_profil = t218._profil
codes_url = t218.codes_url
client = t218.client

EURES = t218.EURES_API.format(id="AAA")
EDITX_API = t218.EDITX_API_20200
ANNONCE_EDITX = "https://editx.eu/en/job/20200/laravel-developer"
MAIL = "jobs@exemple.be"
MOTIF = "pas de lien direct pour postuler"
ACCUEIL = "https://employeur.test/"


def _editx(**autres) -> str:
    return t218._editx(**autres)


def _pages_editx(data: str) -> dict:
    pages = t218._pages_temoin()
    pages[EDITX_API] = t218._rep(EDITX_API, data)
    return pages


def _sans_open_to_apply(**autres) -> str:
    data = json.loads(_editx(**autres))
    del data["openToApply"]
    return json.dumps(data)


def _temoin(client, monkeypatch, pages) -> int:
    return t218._temoin(client, monkeypatch, pages)


def _pages_lien(lien: str, arrivee: str | None = None) -> dict:
    """Le détail EURES mène à `lien`, qui répond 200 à `arrivee` (lui-même sinon)."""
    via = [(lien, 301)] if arrivee and arrivee != lien else []
    return {
        EURES: t218._rep(EURES, t218._eures(lien)),
        lien: t218._rep(
            arrivee or lien, "<html><body>Bienvenue</body></html>", 200, via
        ),
    }


def _dans_une_file(client, oid: int) -> bool:
    for file in (None, "a_etudier"):
        params = {"file": file} if file else {}
        r = client.get("/a-postuler", params=params)
        assert r.status_code == 200, r.text
        if any(li["id"] == oid for li in r.json()["lignes"]):
            return True
    return False


def _ligne(client, oid: int) -> dict:
    r = client.get("/a-postuler")
    assert r.status_code == 200, r.text
    for li in r.json()["lignes"]:
        if li["id"] == oid:
            return li
    raise AssertionError(f"offre {oid} absente de la file principale")


def _sorties(client) -> list[dict]:
    r = client.get("/a-postuler/sorties")
    assert r.status_code == 200, r.text
    return r.json()


def _sortie_pas_de_lien(client, oid: int) -> None:
    assert not _dans_une_file(client, oid)
    assert t218._file(client, oid)["motif"] == MOTIF


# ---------------------------------------------------------------------------
# EDITx
# ---------------------------------------------------------------------------


class TestEditx:
    def test_critere_01_email_ouverte(self, client, monkeypatch):
        oid = _temoin(
            client, monkeypatch, _pages_editx(_editx(type_="email", action=MAIL))
        )
        assert t218._parcours(client, oid)["ouverture"] == "ouverte"

    def test_critere_02_fin_formulaire(self, client, monkeypatch):
        oid = _temoin(
            client, monkeypatch, _pages_editx(_editx(type_="email", action=MAIL))
        )
        p = t218._parcours(client, oid)
        assert p["fin"] == {"forme": "formulaire", "adresse": ANNONCE_EDITX}
        assert MAIL not in json.dumps(p["fin"])

    def test_critere_03_editx_ouverte(self, client, monkeypatch):
        oid = _temoin(
            client, monkeypatch, _pages_editx(_editx(type_="editx", action=None))
        )
        assert t218._parcours(client, oid)["ouverture"] == "ouverte"

    def test_critere_04_sans_open_to_apply(self, client, monkeypatch):
        oid = _temoin(
            client,
            monkeypatch,
            _pages_editx(_sans_open_to_apply(type_="email", action=MAIL)),
        )
        assert t218._parcours(client, oid)["ouverture"] == "non vérifiable"

    def test_critere_05_ligne(self, client, monkeypatch):
        oid = _temoin(
            client, monkeypatch, _pages_editx(_editx(type_="email", action=MAIL))
        )
        ligne = _ligne(client, oid)
        assert ligne["fin_forme"] == "formulaire"
        assert ligne["fin_adresse"] == ANNONCE_EDITX

    def test_interdit_open_to_apply_faux(self, client, monkeypatch):
        oid = _temoin(
            client,
            monkeypatch,
            _pages_editx(_editx(type_="email", action=MAIL, openToApply=False)),
        )
        p = t218._parcours(client, oid)
        assert p["ouverture"] == "fermée"
        assert p["fermeture"]["signe"] == "EDITx n'accepte plus de candidature"

    def test_interdit_cle_editx(self, client, monkeypatch):
        oid = _temoin(
            client, monkeypatch, _pages_editx(_editx(type_="email", action=MAIL))
        )
        assert t218._parcours(client, oid)["cle"] == "editx:20200"


# ---------------------------------------------------------------------------
# Le lien de candidature est une page d'accueil
# ---------------------------------------------------------------------------


class TestPageDAccueil:
    def test_critere_06_sans_chemin(self, client, monkeypatch):
        oid = _temoin(client, monkeypatch, _pages_lien(ACCUEIL))
        _sortie_pas_de_lien(client, oid)

    def test_critere_07_renvoi_dans_le_site(self, client, monkeypatch):
        oid = _temoin(
            client,
            monkeypatch,
            _pages_lien(
                "https://jobs.employeur.test/",
                "https://jobs.employeur.test/accueil.aspx?LCID=1036",
            ),
        )
        _sortie_pas_de_lien(client, oid)

    def test_critere_08_lien_profond_sans_numero(self, client, monkeypatch):
        oid = _temoin(
            client,
            monkeypatch,
            _pages_lien("https://employeur.test/carrieres/developpeur", ACCUEIL),
        )
        _sortie_pas_de_lien(client, oid)

    def test_critere_09_sorties(self, client, monkeypatch):
        oid = _temoin(client, monkeypatch, _pages_lien(ACCUEIL))
        lues = [s for s in _sorties(client) if s["id"] == oid]
        assert len(lues) == 1, _sorties(client)
        s = lues[0]
        assert s["motif"] == MOTIF
        assert s["preuve"] == "https://employeur.test"
        assert s["verifiee_le"] == t218._parcours(client, oid)["lu_le"]

    def test_critere_10_pas_fermee(self, client, monkeypatch):
        oid = _temoin(client, monkeypatch, _pages_lien(ACCUEIL))
        p = t218._parcours(client, oid)
        assert p["ouverture"] == "non vérifiable"
        assert p["fermeture"] is None
        assert t218._file(client, oid)["motif"] != "annonce expirée"

    def test_critere_11_remise(self, client, monkeypatch):
        oid = _temoin(client, monkeypatch, _pages_lien(ACCUEIL))
        _sortie_pas_de_lien(client, oid)
        r = client.post(f"/offers/{oid}/remise")
        assert r.status_code == 204, r.text
        t218._assert_reste(client, oid)
        assert "remise à la main" in _ligne(client, oid)["marques"]

    def test_interdit_lien_profond_avec_numero(self, client, monkeypatch):
        oid = _temoin(
            client,
            monkeypatch,
            _pages_lien("https://employeur.test/jobs/87727", ACCUEIL),
        )
        t218._assert_fermee(client, oid, "renvoi vers une autre page")

    def test_interdit_offre_retenue(self, client, monkeypatch):
        oid = t218._offre()
        with t218._conn() as conn:
            suivi_storage.appliquer_geste(
                conn, oid, suivi_etats.RETENIR, effet_at="2026-11-27"
            )
        t218._simuler(monkeypatch, t218.Toile(_pages_lien(ACCUEIL)))
        t218._verifier(client, oid)
        assert t218._file(client, oid)["motif"] == "déjà traitée"

    def test_marque_accueil_disparue(self, client, monkeypatch):
        oid = _temoin(client, monkeypatch, _pages_lien(ACCUEIL))
        client.post(f"/offers/{oid}/remise")
        assert "page d'accueil de l'employeur" not in _ligne(client, oid)["marques"]


# ---------------------------------------------------------------------------
# La marque « non vérifiable »
# ---------------------------------------------------------------------------


class TestMarque:
    def test_critere_13_non_verifiable(self, client, monkeypatch):
        oid = _temoin(
            client,
            monkeypatch,
            _pages_editx(_sans_open_to_apply(type_="email", action=MAIL)),
        )
        assert "non vérifiable" in _ligne(client, oid)["marques"]

    def test_critere_14_ouverte(self, client, monkeypatch):
        oid = _temoin(client, monkeypatch, t218._pages_temoin())
        assert t218._parcours(client, oid)["ouverture"] == "ouverte"
        assert "non vérifiable" not in _ligne(client, oid)["marques"]

    def test_critere_15_jamais_lue(self, client):
        oid = t218._offre()
        marques = _ligne(client, oid)["marques"]
        assert "jamais vérifiée" in marques
        assert "non vérifiable" not in marques
