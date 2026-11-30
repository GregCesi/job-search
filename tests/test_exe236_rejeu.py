"""Tests EXE-236, critères 32 à 34 : le rejeu des titres du CV (EXE-230) rend la
durée et la cause de chaque appel, suit le délai de la génération, et son en-tête
compte les appels au délai dépassé et la durée médiane des appels qui ont répondu.

La commande est lancée par sa fonction `main`, sur une base de test sous tmp_path.
Aucun test n'appelle un modèle : `query` du modèle de titre est remplacé par une
fausse réponse. La page et le fichier JSON vont dans tmp_path.
"""

import asyncio
import json
import sqlite3
import statistics

import pytest
from claude_agent_sdk import ResultMessage

import orchestrator.job_search.cv.rejeu_titres as rejeu
import orchestrator.job_search.cv.titre_modele as titre_modele
import orchestrator.job_search.paths as paths
import orchestrator.job_search.storage.db as storage_db
from orchestrator.job_search.storage.db import init_db

DEPUIS = "2026-11-16"

PROFILE_YAML = """
profile_id: test
role_ceiling: ic
skills:
  python: {level: 6, desire: 8}
zones:
  belgique_area:
    insee: []
    dept: []
    keywords: ["bruxelles"]
search_criteria:
  keywords: [python]
  domains: [backend]
  locations: [remote]
  contract_types: [cdi]
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "base_test.sqlite"
    monkeypatch.setattr(paths, "DB_PATH", db)
    monkeypatch.setattr(storage_db, "DB_PATH", db)
    conn = sqlite3.connect(db)
    init_db(conn)
    conn.close()
    profile = tmp_path / "profile.yaml"
    profile.write_text(PROFILE_YAML, encoding="utf-8")
    monkeypatch.setattr(rejeu, "PROFILE_PATH", profile)
    rejeux = tmp_path / "rejeux"
    monkeypatch.setattr(rejeu, "REJEUX_DIR", rejeux)
    monkeypatch.delenv("CV_TITRE_DELAI_S", raising=False)
    return {"db": db, "rejeux": rejeux}


def _envoyee(db, offer_id: int, cv_at: str) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "INSERT INTO offers (id, source, source_id, fingerprint, title, company, "
            "location, extracted_facts_json) VALUES (?, 'test', ?, 'fp', ?, ?, "
            "'Bruxelles', '{}')",
            (offer_id, str(offer_id), f"Intitulé {offer_id}", f"Entreprise{offer_id}"),
        )
        conn.execute(
            "INSERT INTO cvs (offer_id, statut, html, titre, created_at, profil) "
            "VALUES (?, 'done', ?, ?, ?, 'base')",
            (
                offer_id,
                f'<div class="role">Titre {offer_id}</div>',
                f"Titre {offer_id}",
                cv_at,
            ),
        )
        conn.execute(
            "INSERT INTO etats_offre (offer_id, etat) VALUES (?, 'envoyee')",
            (offer_id,),
        )
        conn.execute(
            "INSERT INTO historique_gestes (offer_id, geste, etat_depart, "
            "etat_arrivee, effet_at, enregistre_at, annule_at) VALUES "
            "(?, 'marquer_envoyee', 'retenue', 'envoyee', ?, ?, NULL)",
            (offer_id, cv_at[:10], cv_at),
        )
        conn.commit()
    finally:
        conn.close()


def _result(structured_output=None, *, is_error=False, result=None):
    return ResultMessage(
        subtype="error_during_execution" if is_error else "success",
        duration_ms=1,
        duration_api_ms=1,
        is_error=is_error,
        num_turns=1,
        session_id="faux",
        total_cost_usd=0.001,
        result=result,
        structured_output=structured_output,
    )


def _entreprise_de(prompt: str) -> str:
    for ligne in prompt.splitlines():
        if ligne.startswith("Entreprise : "):
            return ligne.removeprefix("Entreprise : ").strip()
    raise AssertionError("demande sans entreprise")


def _faux(monkeypatch, reponses: dict) -> None:
    """`reponses[entreprise]` : dict de titres, exception, ou « lent »."""

    async def _query(*, prompt, options):
        rep = reponses[_entreprise_de(prompt)]
        if isinstance(rep, Exception):
            raise rep
        if rep == "lent":
            await asyncio.sleep(5)
        yield _result({"titre_fr": "Titre FR", "titre_en": "Title EN", "base": "offre"})

    monkeypatch.setattr(titre_modele, "query", _query)


def _quatre(env) -> None:
    for n, jour in ((1, 16), (2, 17), (3, 18), (4, 19)):
        _envoyee(env["db"], n, f"2026-11-{jour}T08:00:00+00:00")


def _lancer(env, capsys) -> tuple[dict, str]:
    assert rejeu.main(["--depuis", DEPUIS]) == 0
    capsys.readouterr()
    (donnees,) = list(env["rejeux"].glob("*.json"))
    (page,) = list(env["rejeux"].glob("*.html"))
    return json.loads(donnees.read_text(encoding="utf-8")), page.read_text(
        encoding="utf-8"
    )


REPONSES = {
    "Entreprise1": "ok",
    "Entreprise2": RuntimeError("panne réseau"),
    "Entreprise3": "lent",
    "Entreprise4": "ok",
}


class TestCritere32DureeEtCause:
    def test_chaque_ligne(self, env, monkeypatch, capsys):
        _quatre(env)
        monkeypatch.setattr(titre_modele, "TIMEOUT_S", 0.05)
        _faux(monkeypatch, REPONSES)
        rapport, page = _lancer(env, capsys)
        lignes = {x["offre_id"]: x for x in rapport["lignes"]}
        for ligne in lignes.values():
            assert isinstance(ligne.get("duree_s"), float)
            assert str(ligne["duree_s"]) in page
        assert lignes[1].get("cause") == ""
        assert lignes[4].get("cause") == ""
        assert lignes[2].get("cause", "").startswith("erreur")
        assert "panne réseau" in lignes[2]["cause"]
        assert lignes[3].get("cause") == "délai dépassé"
        assert lignes[2]["motif"] == lignes[3]["motif"] == "appel en échec"
        assert lignes[2]["cause"] in page
        assert "délai dépassé" in page


class TestCritere33MemeDelai:
    def test_variable_d_environnement(self, env, monkeypatch, capsys):
        _quatre(env)
        monkeypatch.setenv("CV_TITRE_DELAI_S", "0.05")
        _faux(monkeypatch, {f"Entreprise{n}": "lent" for n in (1, 2, 3, 4)})
        rapport, _page = _lancer(env, capsys)
        assert [x.get("cause") for x in rapport["lignes"]] == ["délai dépassé"] * 4


class TestCritere34EnTete:
    def test_delais_et_mediane(self, env, monkeypatch, capsys):
        _quatre(env)
        monkeypatch.setattr(titre_modele, "TIMEOUT_S", 0.05)
        _faux(monkeypatch, REPONSES)
        rapport, page = _lancer(env, capsys)
        tete = rapport["entete"]
        assert tete.get("nb_delai_depasse") == 1
        repondu = [x["duree_s"] for x in rapport["lignes"] if x["cause"] == ""]
        assert tete.get("duree_mediane_s") == round(statistics.median(repondu), 3)
        assert "Appels au délai dépassé : 1" in page
        assert (
            f"Durée médiane des appels qui ont répondu : {tete['duree_mediane_s']}"
            in (page)
        )
