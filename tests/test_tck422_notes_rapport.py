"""Tests TCK-422 — notes par offre et rapport HTML du rejeu du jeu de référence.

Décisions du 21 décembre 2026 (page du ticket) : on compare la sortie du
modèle à l'annotation, sur chaque champ que le prompt demande. Chaque offre
pèse 1 dans les moyennes du run, quel que soit son nombre de technos. Aucun
appel Ollama, aucune écriture sous data/.
"""

import json

import pytest

from orchestrator.job_search.matching.profile import (
    Profile,
    RoleCeiling,
    SearchCriteria,
    SkillEntry,
)
from orchestrator.job_search.reference.dataset import ReferenceEntry
from orchestrator.job_search.reference.metrics import aggregate, compare_offer
from orchestrator.job_search.reference.notes import (
    ECART_ECHEC,
    ECART_IMPORTANCE,
    ECART_MAL_FORMEE,
    ECART_RIEN_TROUVE,
    f1,
)
from orchestrator.job_search.reference.replay import last_raw_response
from orchestrator.job_search.reference.report_html import render_html
from orchestrator.job_search.scoring.aliases import AliasTable
from orchestrator.job_search.sources.base import ExtractedFacts, TechRequirement


def _profile() -> Profile:
    return Profile(
        profile_id="test",
        role_ceiling=RoleCeiling.ic,
        skills={"python": SkillEntry(level=8, desire=8)},
        search_criteria=SearchCriteria(
            keywords=["python"],
            domains=["backend"],
            locations=["remote"],
            contract_types=["cdi"],
        ),
    )


def _facts(techs, langues=(), seniority="intermediate", parse_failed=False):
    return ExtractedFacts(
        seniority_required=seniority,
        techs_required=[TechRequirement(name=n, importance=i) for n, i in techs],
        domain="backend",
        langues_requises=list(langues),
        parse_failed=parse_failed,
    )


def _compare(offer_id, extrait, attendu):
    return compare_offer(offer_id, extrait, attendu, _profile(), AliasTable(), 1.0)


# ---------------------------------------------------------------------------
# Le F1 des technos ramène chaque offre sur la même échelle
# ---------------------------------------------------------------------------


def test_f1_meme_proportion_meme_note_quel_que_soit_le_nombre_de_technos():
    petite = f1(trouvees=1, n_extrait=1, n_attendu=2)
    grande = f1(trouvees=8, n_extrait=8, n_attendu=16)
    assert petite == pytest.approx(2 / 3)
    assert grande == pytest.approx(petite)


def test_f1_cas_limites():
    assert f1(trouvees=0, n_extrait=0, n_attendu=0) == 1.0
    assert f1(trouvees=0, n_extrait=2, n_attendu=0) == 0.0
    assert f1(trouvees=0, n_extrait=0, n_attendu=3) == 0.0


# ---------------------------------------------------------------------------
# Notes par champ et notes de l'offre
# ---------------------------------------------------------------------------


def test_importance_fausse_est_relevee_et_notee():
    attendu = _facts([("python", "core"), ("fastapi", "required")], ["français"])
    extrait = _facts([("python", "required"), ("fastapi", "required")], ["français"])

    c = _compare("1", extrait, attendu)

    assert c.importances_fausses == [("python", "core", "required")]
    assert c.notes.technos == 1.0
    assert c.notes.importance == 0.5
    assert c.notes.note_technos == pytest.approx(7.5)
    assert ECART_IMPORTANCE in c.etiquettes


def test_langues_comparees_a_l_annotation():
    attendu = _facts([("python", "core")], ["français", "anglais"])
    extrait = _facts([("python", "core")], ["Français"])

    c = _compare("1", extrait, attendu)

    assert c.langues_trouvees == ["français"]
    assert c.langues_manquees == ["anglais"]
    assert c.notes.langues == pytest.approx(2 / 3)


def test_rien_trouve_importance_sans_objet_et_note_globale_sur_cinq_champs():
    attendu = _facts([("python", "core"), ("fastapi", "required")], ["français"])
    extrait = _facts([], ["français"])

    c = _compare("1", extrait, attendu)

    assert c.notes.technos == 0.0
    assert c.notes.importance is None
    assert c.notes.note_technos == 0.0
    # technos 0, langues 1, séniorité 1, domaine 1, rôle 1 → 4/5
    assert c.notes.note_globale == pytest.approx(8.0)
    assert ECART_RIEN_TROUVE in c.etiquettes


def test_sortie_mal_formee_relevee():
    attendu = _facts([("python", "core")])
    extrait = _facts([("python", "core")], parse_failed=True)

    c = _compare("1", extrait, attendu)

    assert c.mal_formee is True
    assert ECART_MAL_FORMEE in c.etiquettes


def test_extraction_echouee_vaut_zero():
    c = _compare("1", None, _facts([("python", "core")], ["français"]))

    assert c.notes.note_globale == 0.0
    assert c.notes.note_technos == 0.0
    assert c.etiquettes == [ECART_ECHEC]


def test_offre_parfaite_vaut_dix():
    attendu = _facts([("python", "core")], ["français"])
    c = _compare("1", attendu, attendu)

    assert c.notes.note_globale == 10.0
    assert c.etiquettes == []


# ---------------------------------------------------------------------------
# Agrégats : chaque offre pèse 1
# ---------------------------------------------------------------------------


def test_moyenne_du_run_pondere_chaque_offre_pareil():
    grosse_attendu = _facts([(f"t{i}", "required") for i in range(16)])
    grosse_extrait = _facts([(f"t{i}", "required") for i in range(16)])
    petite_attendu = _facts([("a", "required"), ("b", "required")])
    petite_extrait = _facts([], seniority="senior")

    c1 = _compare("1", grosse_extrait, grosse_attendu)
    c2 = _compare("2", petite_extrait, petite_attendu)
    agg = aggregate([c1, c2])

    assert agg.note_moyenne == pytest.approx(
        (c1.notes.note_globale + c2.notes.note_globale) / 2
    )
    assert agg.technos_f1_moyen == pytest.approx(0.5)
    assert agg.taux_reussite == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# Rapport HTML
# ---------------------------------------------------------------------------


def test_rapport_html_autonome_lisible():
    attendu = _facts([("python", "core"), ("claude code", "required")], ["français"])
    extrait = _facts([("python", "core"), ("claudia code", "required")], ["français"])
    c = _compare("179", extrait, attendu)
    entries = {
        "179": ReferenceEntry(
            title="AI Engineer <SFEIR>", text="Texte & offre", attendu=attendu
        )
    }

    html = render_html("llama3", "abc123", aggregate([c]), [c], entries)

    assert html.startswith("<!DOCTYPE html>")
    assert "llama3" in html
    assert "179" in html
    assert "AI Engineer &lt;SFEIR&gt;" in html
    assert "Texte &amp; offre" in html
    assert "claude code" in html and "claudia code" in html
    assert "<script" not in html
    assert "http://" not in html and "https://" not in html


# ---------------------------------------------------------------------------
# Réponse brute du modèle, lue dans la trace éphémère du rejeu
# ---------------------------------------------------------------------------


def test_reponse_brute_lue_dans_la_derniere_ligne_de_trace(tmp_path):
    trace = tmp_path / "rejeu.jsonl"
    assert last_raw_response(trace) is None
    trace.write_text(
        json.dumps({"raw_response": "premier"})
        + "\n"
        + json.dumps({"raw_response": '{"domain": "x"}'})
        + "\n",
        encoding="utf-8",
    )
    assert last_raw_response(trace) == '{"domain": "x"}'
