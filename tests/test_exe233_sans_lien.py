"""Tests EXE-233, critères 1 à 6 — une offre sans aucun lien n'entre pas dans le
lot de la vérification, et GET /verification rend la cause de chaque offre vérifiée
« non vérifiable ».

Aucun test n'appelle un site : le point d'appel réseau du parcours et `check_url`
sont simulés, avec la base de tests/test_exe225_verification.py (une ligne de
« À postuler » fermée, une ligne de « À étudier » ouverte, une candidature envoyée
ouverte, une candidature envoyée non vérifiable). Les critères 6 reprennent le
témoin de tests/test_exe232_causes.py (une page refusée par un contrôle
anti-robot).
"""

from __future__ import annotations

import importlib
import sqlite3

import pytest

import orchestrator.job_search.paths as paths
from tests import test_exe223_verifier_tout as t223
from tests import test_exe225_verification as t225
from tests import test_exe227_navigateur_lecture as t227
from tests import test_exe232_causes as t232

_profil = t223._profil
_codes_url = t223._codes_url
_sans_pieces = t225._sans_pieces
client = t223.client
toile = t225.toile
horloge = t225.horloge
base = t225.base
listes = t232.listes

COMPOSITION_DE_BASE = {
    "a_postuler": 1,
    "a_etudier": 1,
    "jumelles": 0,
    "candidatures": 2,
    "deja_traitees": 0,
}


def _sans_url(oid: int) -> None:
    with sqlite3.connect(paths.DB_PATH) as conn:
        conn.execute("UPDATE offers SET url = NULL WHERE id = ?", (oid,))


def _sans_lien(etat: str | None = None, **autres) -> int:
    oid = t225._offre(**autres)
    _sans_url(oid)
    if etat is not None:
        t223._etat(oid, etat)
    return oid


def _verifier_tout(client) -> dict:
    t225._tout(client)
    v = t225._verification(client)
    assert v["etat"] == "terminée", v
    return v


def _ids(v: dict) -> list[int]:
    return [o["id"] for o in v["verifiees"]]


class TestHorsDuLot:
    @pytest.mark.parametrize("etat", ["ecartee", "refusee"])
    def test_critere_01_deja_traitee_sans_lien(self, client, base, horloge, etat):
        oid = _sans_lien(etat, titre="Développeur Cobol", entreprise="Dataroots")
        v = _verifier_tout(client)
        assert oid not in _ids(v)
        assert v["total"] == 4

    def test_critere_02_ligne_sans_lien(self, client, base, horloge):
        oid = _sans_lien(titre="Développeur Elixir", entreprise="Alan")
        assert "sans lien" in t223._ligne(client, oid)["marques"]
        v = _verifier_tout(client)
        assert oid not in _ids(v)
        assert v["total"] == 4
        assert "sans lien" in t223._ligne(client, oid)["marques"]

    def test_critere_03_candidature_sans_lien(self, client, base, horloge):
        oid = _sans_lien(
            "candidature_envoyee", titre="Développeur Ada", entreprise="Aerospacelab"
        )
        v = _verifier_tout(client)
        assert oid not in _ids(v)
        assert v["total"] == 4

    def test_critere_04_composition(self, client, base, horloge):
        _sans_lien("refusee", titre="Développeur Cobol", entreprise="Smals")
        _sans_lien(titre="Développeur Elixir", entreprise="Elia")
        _sans_lien(
            "candidature_envoyee", titre="Développeur Ada", entreprise="TotalEnergies"
        )
        v = _verifier_tout(client)
        assert v["composition"] == COMPOSITION_DE_BASE
        assert sum(v["composition"].values()) == v["total"] == 4

    def test_avec_lien_deja_traitee_reste(self, client, base, horloge):
        ecartee = t225._offre(titre="Développeur PHP", entreprise="Elephant")
        t223._etat(ecartee, "ecartee")
        v = _verifier_tout(client)
        assert ecartee in _ids(v)
        assert v["composition"]["deja_traitees"] == 1


class TestFinDeRun:
    def test_critere_05_sortie_du_run(self, client, base, capsys):
        import api.a_postuler as a_postuler
        from api.db import get_conn

        fin_de_run = importlib.import_module(
            "orchestrator.job_search.expiration.fin_de_run"
        )
        _sans_lien("refusee", titre="Développeur Cobol", entreprise="Odoo")
        _sans_lien(titre="Développeur Elixir", entreprise="Alan")
        _sans_lien(
            "candidature_envoyee", titre="Développeur Ada", entreprise="Aerospacelab"
        )
        _, _, profil, alias = a_postuler.charger()
        conn = get_conn()
        try:
            fin_de_run.verifier_en_fin_de_run(conn, profil, alias)
        finally:
            conn.close()
        assert "[run] vérification : 4 offres vérifiées" in capsys.readouterr().out


class TestCause:
    def _rendue(self, client, oid: int) -> dict:
        v = t225._verification(client)
        trouvees = [o for o in v["verifiees"] if o["id"] == oid]
        assert len(trouvees) == 1, v
        return trouvees[0]

    def test_critere_06_non_verifiable_a_sa_cause(
        self, client, monkeypatch, listes, horloge
    ):
        listes(fenetre_visible=["*"])
        page = t227.AUTRE
        navs = t232._bloquee(page)
        p = t227._temoin(client, monkeypatch, page, t227._rep(page, "", 403), navs)
        assert p.get("cause") == t232.CONTROLE
        oid = t225._verification(client)["verifiees"][0]["id"]
        o = self._rendue(client, oid)
        assert o["resultat"] == "non vérifiable"
        assert o.get("cause") == t232.CONTROLE

    def test_critere_06_ouverte_ou_fermee_sans_cause(self, client, base, horloge):
        v = _verifier_tout(client)
        for o in v["verifiees"]:
            if o["resultat"] in ("ouverte", "fermée"):
                assert o.get("cause") is None, o
        muette = self._rendue(client, base.muette)
        assert muette["resultat"] == "non vérifiable"
        assert "cause" in muette
