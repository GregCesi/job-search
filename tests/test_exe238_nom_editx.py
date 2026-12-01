"""Tests EXE-238 — le fichier du CV ou de la lettre d'une offre passée par EDITx
porte l'entreprise que nomme l'annonce EDITx, et plus jamais l'intitulé du poste.

Aucun test n'appelle un site ni un modèle : les réponses d'EURES et d'EDITx sont
simulées avec l'outillage de `test_exe218_fermeture.py` (`parcours.reseau.lire`
remplacé), la vérification se lance par POST /offers/check-expirations. La base
vit sous `tmp_path` (fixture `_isolate_db_path` de conftest.py), comme les
coordonnées et la liste d'intermédiaires (fixtures de `test_exe102_pdf_pieces.py`).

Le nom du fichier se lit dans l'en-tête Content-Disposition de la réponse au
téléchargement. Le rendu PDF (Chromium) est remplacé par des octets fixes : seul
le nom du fichier est l'objet de ces critères.
"""

import json
import sqlite3
from datetime import datetime, timezone

import pytest

import api.cv as api_cv
import api.lettre as api_lettre
import api.lettre_en as api_lettre_en
import orchestrator.job_search.paths as paths
from orchestrator.job_search.storage.db import init_db
from orchestrator.job_search.suivi import etats as suivi_etats
from orchestrator.job_search.suivi import storage as suivi_storage
from tests import test_exe102_pdf_pieces as t102
from tests import test_exe218_fermeture as t218

# Fixtures reprises des outillages d'EXE-218 et d'EXE-102.
_profil = t218._profil
codes_url = t218.codes_url
client = t218.client
coordonnees_path = t102.coordonnees_path
intermediaires_path = t102.intermediaires_path

TITRE = "Data Engineer Senior"
EDITX_API = t218.EDITX_API_20200
ANNONCE_EDITX = "https://editx.eu/en/job/20200/laravel-developer"
MAIL = "jobs@talencia.example"


@pytest.fixture(autouse=True)
def _pdf_sans_rendu(monkeypatch):
    for module in (api_cv, api_lettre, api_lettre_en):
        monkeypatch.setattr(module, "html_to_pdf", lambda html: b"%PDF-1.4 test")


@pytest.fixture(autouse=True)
def _pieces(coordonnees_path, intermediaires_path):
    """Coordonnées « Grégoire Marchand » et intermédiaires EDITX BV, Mercato."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _conn() -> sqlite3.Connection:
    return sqlite3.connect(paths.DB_PATH)


def _eures(source_id: str) -> str:
    return t218.EURES_API.format(id=source_id)


def _offre(company: str | None, source_id: str = "AAA") -> int:
    """Une offre eures retenue, avec son CV, son CV anglais, sa lettre et sa
    lettre anglaise terminés."""
    with _conn() as conn:
        init_db(conn)
        cur = conn.execute(
            "INSERT INTO offers (source, source_id, fingerprint, title, company, "
            "url, description_raw) VALUES ('eures', ?, ?, ?, ?, ?, 'Texte')",
            (
                source_id,
                f"fp-238-{source_id}",
                TITRE,
                company,
                t218.TEMOIN_URL.replace("AAA", source_id),
            ),
        )
        oid = cur.lastrowid
        suivi_storage.appliquer_geste(conn, oid, suivi_etats.RETENIR, effet_at=_now())
        conn.execute(
            "INSERT INTO cvs (offer_id, statut, html, en_html, titre, created_at) "
            "VALUES (?, 'done', '<p>CV</p>', '<p>CV en</p>', 'Titre', ?)",
            (oid, _now()),
        )
        conn.execute(
            "INSERT INTO lettres (offer_id, statut, texte, created_at) "
            "VALUES (?, 'done', ?, ?)",
            (oid, t102._lettre_texte(), _now()),
        )
        conn.execute(
            "INSERT INTO lettres_en (offer_id, texte, texte_fr_source, origine, "
            "modele, created_at, updated_at) VALUES (?, ?, ?, 'moi', 'm', ?, ?)",
            (oid, "Dear hiring manager.", t102._lettre_texte(), _now(), _now()),
        )
    return oid


def _fiche(oid: int, employeur: str) -> None:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO fiches_entreprise (offer_id, statut, employeur_nom, "
            "created_at) VALUES (?, 'done', ?, ?)",
            (oid, employeur, _now()),
        )


def _editx(**autres) -> str:
    return t218._editx(**autres)


def _pages(data: str, source_id: str = "AAA") -> dict:
    """Le détail EURES mène à l'annonce EDITx 20200, qui répond `data` ; la page
    Sander du témoin d'EXE-218 répond 200."""
    pages = t218._pages_temoin()
    del pages[_eures("AAA")]
    pages[_eures(source_id)] = t218._rep(_eures(source_id), t218._eures(t218.EDITX_20200))
    pages[EDITX_API] = t218._rep(EDITX_API, data)
    return pages


def _talencia() -> str:
    return _editx(
        type_="email", action=MAIL, company={"label": "Talencia Consulting"}
    )


def _sander() -> str:
    return _editx(company={"label": "Sander"})


def _verifier(client, monkeypatch, pages: dict, *ids: int) -> None:
    t218._simuler(monkeypatch, t218.Toile(pages))
    t218._verifier(client, *ids)


def _nom(client, chemin: str) -> str:
    r = client.get(chemin)
    assert r.status_code == 200, r.text
    disposition = r.headers["content-disposition"]
    return disposition.split('filename="', 1)[1].rstrip('"')


def _cv(client, oid: int) -> str:
    return _nom(client, f"/offers/{oid}/cv/pdf")


# ---------------------------------------------------------------------------
# Offre EDITx sans fiche entreprise
# ---------------------------------------------------------------------------


class TestEditxSansFiche:
    def test_critere_01_cv_talencia(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        _verifier(client, monkeypatch, _pages(_talencia()), oid)
        assert _cv(client, oid) == "CV_Gregoire_Marchand_Talencia_Consulting.pdf"

    def test_critere_02_cv_anglais(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        _verifier(client, monkeypatch, _pages(_talencia()), oid)
        assert (
            _nom(client, f"/offers/{oid}/cv/pdf?lang=en")
            == "CV_Gregoire_Marchand_Talencia_Consulting_EN.pdf"
        )

    def test_critere_03_lettre(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        _verifier(client, monkeypatch, _pages(_talencia()), oid)
        assert (
            _nom(client, f"/offers/{oid}/lettre/pdf")
            == "Lettre_Gregoire_Marchand_Talencia_Consulting.pdf"
        )

    def test_critere_04_lettre_anglaise(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        _verifier(client, monkeypatch, _pages(_talencia()), oid)
        assert (
            _nom(client, f"/offers/{oid}/lettre/en/pdf")
            == "Lettre_Gregoire_Marchand_Talencia_Consulting_EN.pdf"
        )

    def test_critere_05_sander_renvoie_vers_un_autre_site(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        _verifier(client, monkeypatch, _pages(_sander()), oid)
        assert _cv(client, oid) == "CV_Gregoire_Marchand_Sander.pdf"

    def test_critere_06_assaini(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        data = _editx(company={"label": "Société Générale & Cie"})
        _verifier(client, monkeypatch, _pages(data), oid)
        assert _cv(client, oid) == "CV_Gregoire_Marchand_Societe_Generale_Cie.pdf"


# ---------------------------------------------------------------------------
# Quand le nom d'EDITx manque
# ---------------------------------------------------------------------------


def _parcours_d_avant(conn, oid: int) -> None:
    """Un parcours rangé par le code d'avant ce tour : les seules colonnes
    d'avant, aucun nom d'entreprise d'EDITx."""
    conn.execute(
        "INSERT INTO parcours (offer_id, lu_le, maillons_json, fin_forme, "
        "fin_adresse, cle, lieu_reel, code_postal, provinces_json, "
        "en_ligne_depuis, ouverture, verifiee_le, fermeture_json, cause) "
        "VALUES (?, ?, ?, 'formulaire', ?, 'editx:20200', 'La Hulpe', NULL, "
        "'[]', '2026-10-13', 'ouverte', ?, NULL, NULL)",
        (
            oid,
            "2026-11-01T08:00:00+00:00",
            json.dumps(
                [{"site": "editx.eu", "adresse": EDITX_API, "reponse": 200}]
            ),
            ANNONCE_EDITX,
            "2026-11-01T08:00:00+00:00",
        ),
    )


class TestNomEditxManquant:
    def test_critere_07_jamais_verifiee(self, client):
        oid = _offre("EDITX BV")
        assert _cv(client, oid) == "CV_Gregoire_Marchand_EDITX_BV.pdf"

    @pytest.mark.parametrize(
        "company", ["absente", "vide"], ids=["donnee_absente", "donnee_vide"]
    )
    def test_critere_08_annonce_sans_entreprise(self, client, monkeypatch, company):
        oid = _offre("EDITX BV")
        data = _editx() if company == "absente" else _editx(company={"label": ""})
        _verifier(client, monkeypatch, _pages(data), oid)
        assert _cv(client, oid) == "CV_Gregoire_Marchand_EDITX_BV.pdf"

    def test_critere_09_parcours_d_avant(self, client):
        oid = _offre("EDITX BV")
        with _conn() as conn:
            _parcours_d_avant(conn, oid)
        assert _cv(client, oid) == "CV_Gregoire_Marchand_EDITX_BV.pdf"

    def test_critere_10_reverifiee(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        with _conn() as conn:
            _parcours_d_avant(conn, oid)
        assert _cv(client, oid) == "CV_Gregoire_Marchand_EDITX_BV.pdf"
        _verifier(client, monkeypatch, _pages(_talencia()), oid)
        assert _cv(client, oid) == "CV_Gregoire_Marchand_Talencia_Consulting.pdf"

    def test_critere_11_aucune_entreprise(self, client):
        oid = _offre("")
        assert _cv(client, oid) == "CV_Gregoire_Marchand.pdf"

    def test_critere_12_mercato(self, client):
        oid = _offre("Mercato de l'emploi")
        assert _cv(client, oid) == "CV_Gregoire_Marchand_Mercato_de_l_emploi.pdf"


# ---------------------------------------------------------------------------
# Ce qui ne change pas
# ---------------------------------------------------------------------------


class TestCeQuiNeChangePas:
    def test_critere_13_fiche_d_abord(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        _fiche(oid, "Proximus Ada")
        _verifier(client, monkeypatch, _pages(_sander()), oid)
        assert _cv(client, oid) == "CV_Gregoire_Marchand_Proximus_Ada.pdf"

    def test_critere_14_entreprise_connue(self, client, monkeypatch):
        oid = _offre("Yuma")
        _verifier(client, monkeypatch, _pages(_sander()), oid)
        assert _cv(client, oid) == "CV_Gregoire_Marchand_Yuma.pdf"

    def test_critere_15_entreprise_de_l_offre_inchangee(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        _verifier(client, monkeypatch, _pages(_talencia()), oid)
        r = client.get(f"/offers/{oid}")
        assert r.status_code == 200, r.text
        assert r.json()["company"] == "EDITX BV"
        with _conn() as conn:
            row = conn.execute(
                "SELECT company FROM offers WHERE id = ?", (oid,)
            ).fetchone()
        assert row[0] == "EDITX BV"

    def test_critere_16_talencia_meme_parcours(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        _verifier(client, monkeypatch, _pages(_talencia()), oid)
        p = t218._parcours(client, oid)
        assert p["ouverture"] == "ouverte"
        assert p["fin"] == {"forme": "formulaire", "adresse": ANNONCE_EDITX}
        assert p["lieu_reel"] == "La Hulpe"
        assert p["en_ligne_depuis"] == "2026-10-13"

    def test_critere_16_sander_meme_parcours(self, client, monkeypatch):
        oid = _offre("EDITX BV")
        _verifier(client, monkeypatch, _pages(_sander()), oid)
        p = t218._parcours(client, oid)
        assert p["ouverture"] == "ouverte"
        assert p["fin"] == {"forme": "page", "adresse": t218.SANDER_PROPRE}
        assert p["lieu_reel"] == "La Hulpe"
        assert p["en_ligne_depuis"] == "2026-10-13"


# ---------------------------------------------------------------------------
# Base ancienne
# ---------------------------------------------------------------------------

_PARCOURS_D_AVANT = """
CREATE TABLE parcours (
    offer_id         INTEGER PRIMARY KEY REFERENCES offers(id),
    lu_le            TEXT NOT NULL,
    maillons_json    TEXT NOT NULL,
    fin_forme        TEXT NOT NULL,
    fin_adresse      TEXT,
    cle              TEXT,
    lieu_reel        TEXT,
    code_postal      TEXT,
    provinces_json   TEXT,
    en_ligne_depuis  TEXT,
    ouverture        TEXT,
    verifiee_le      TEXT,
    fermeture_json   TEXT,
    cause            TEXT
)
"""


class TestBaseAncienne:
    def test_critere_17_base_d_avant(self, monkeypatch):
        """La table `parcours` telle que le code d'avant ce tour la crée, avec 3
        parcours lus ; puis l'API démarre dessus."""
        ids = [_offre("EDITX BV", source_id=s) for s in ("A1", "A2", "A3")]
        with _conn() as conn:
            conn.execute("DROP TABLE parcours")
            conn.execute(_PARCOURS_D_AVANT)
            for oid in ids:
                _parcours_d_avant(conn, oid)
        import api.main as api_main
        from fastapi.testclient import TestClient

        with TestClient(api_main.app) as c:
            for oid in ids:
                p = t218._parcours(c, oid)
                assert p["etat"] == "lu"
                assert p["lu_le"] == "2026-11-01T08:00:00+00:00"
                assert p["ouverture"] == "ouverte"
                assert p["fin"] == {"forme": "formulaire", "adresse": ANNONCE_EDITX}
                assert p["cle"] == "editx:20200"
                assert p["lieu_reel"] == "La Hulpe"
                assert p["en_ligne_depuis"] == "2026-10-13"
                assert p["maillons"] == [
                    {"site": "editx.eu", "adresse": EDITX_API, "reponse": 200}
                ]
            assert _cv(c, ids[0]) == "CV_Gregoire_Marchand_EDITX_BV.pdf"
