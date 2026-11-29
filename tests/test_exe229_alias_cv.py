"""Tests EXE-229 — les écritures du CV de référence rattachées aux compétences du profil.

Aucun modèle n'est appelé : tout passe par le calcul Python du scoring
(`compute_attainability`, technos reconnues / manquantes) et par le calcul des
ajouts permis du CV (`compute_permitted_additions`, celui qu'appelle la génération
dans `cv/service.py`). Le fichier d'alias est celui du dépôt ; le profil est un
profil de test construit en mémoire (`profiles/gregoire.yaml` n'est jamais lu).
"""

import pytest

from orchestrator.job_search.cv.config import skill_threshold
from orchestrator.job_search.cv.skills import (
    block_canonicals,
    compute_permitted_additions,
    parse_reference_block,
)
from orchestrator.job_search.matching.profile import Profile
from orchestrator.job_search.paths import ALIAS_PATH
from orchestrator.job_search.scoring.aliases import canonicalize, load_alias_table
from orchestrator.job_search.scoring.attainability import compute_attainability
from orchestrator.job_search.sources.base import ExtractedFacts

ALIAS_TABLE = load_alias_table(ALIAS_PATH)

# Profil de test du ticket (EXE-229, en-tête des critères), complété de ci_cd (crit. 6).
_NIVEAUX = {
    "agents": 4,
    "agile": 7,
    "outils_dev_ia": 7,
    "llmops": 5,
    "llm": 5,
    "spring": 7,
    "api_notion": 5,
    "revues_de_code": 5,
    "html": 9,
    "css": 8,
    "nuxt": 8,
    "gcp": 4,
    "ci_cd": 4,
}


def _profile(niveaux: dict[str, int]) -> Profile:
    return Profile.model_validate(
        {
            "profile_id": "test-exe229",
            "role_ceiling": "ic",
            "skills": {k: {"level": v, "desire": 5} for k, v in niveaux.items()},
            "search_criteria": {
                "keywords": ["python"],
                "domains": ["backend"],
                "locations": ["remote"],
                "contract_types": ["cdi"],
            },
        }
    )


PROFIL = _profile(_NIVEAUX)


def _reconnues_manquantes(*noms: str) -> tuple[list[str], list[str]]:
    facts = ExtractedFacts.model_validate(
        {
            "seniority_required": "junior",
            "techs_required": [{"name": n, "importance": "required"} for n in noms],
            "domain": "backend",
        }
    )
    att = compute_attainability(facts, PROFIL, ALIAS_TABLE)
    return att.techs_matched, att.techs_missing


# --- Critère 1 : les 14 écritures rattachées -------------------------------

_LOT_CRITERE_1 = [
    ("spring boot", "spring"),
    ("systèmes agentiques", "agents"),
    ("agentic systems", "agents"),
    ("agile scrum", "agile"),
    ("claude code", "outils_dev_ia"),
    ("claude agent sdk", "outils_dev_ia"),
    ("api anthropic", "outils_dev_ia"),
    ("anthropic api", "outils_dev_ia"),
    ("évaluation & tracing d'appels llm", "llmops"),
    ("llm call evaluation & tracing", "llmops"),
    ("llm local", "llm"),
    ("local llm", "llm"),
    ("notion api", "api_notion"),
    ("code reviews", "revues_de_code"),
]


def test_critere_1_le_lot_compte_bien_14_ecritures():
    assert len(_LOT_CRITERE_1) == 14


@pytest.mark.parametrize("ecriture, competence", _LOT_CRITERE_1)
def test_critere_1_ecriture_reconnue_au_titre_de_la_competence(ecriture, competence):
    reconnues, manquantes = _reconnues_manquantes(ecriture)
    assert ecriture in reconnues
    assert ecriture not in manquantes
    assert canonicalize(ecriture, ALIAS_TABLE) == competence


# --- Critère 2 : Spring Boot sous ses quatre écritures ---------------------


@pytest.mark.parametrize(
    "ecriture", ["Spring Boot", "SPRING BOOT", "spring-boot", "spring_boot"]
)
def test_critere_2_spring_boot_reconnu_au_titre_de_spring(ecriture):
    reconnues, manquantes = _reconnues_manquantes(ecriture)
    assert ecriture in reconnues
    assert ecriture not in manquantes
    assert canonicalize(ecriture, ALIAS_TABLE) == "spring"


# --- Critère 3 : « environnement cloud » sort du calcul --------------------


@pytest.mark.parametrize("ecriture", ["environnement cloud", "cloud environments"])
def test_critere_3_ni_reconnue_ni_manquante(ecriture):
    reconnues, manquantes = _reconnues_manquantes(ecriture)
    assert ecriture not in reconnues
    assert ecriture not in manquantes


# --- Critères 4 et 5 : Spring Boot dans les ajouts permis du CV -------------

# CV de référence de test : porte Java, pas Spring Boot.
_REF_CV_HTML = """<!doctype html>
<html><body><div class="page">
<div class="role">Titre</div>
<h2>Compétences</h2>
  <div class="grp">
    <div class="grp-label">Langages &amp; Frameworks</div>
    <div class="grp-list">Java · Python (FastAPI) · HTML/CSS</div>
  </div>
<h2>Formation</h2>
</div></body></html>
"""


def _ajouts(profil: Profile) -> list[str]:
    ref = parse_reference_block(_REF_CV_HTML)
    covered = block_canonicals(ref.groupes, ref.notions, ALIAS_TABLE)
    additions = compute_permitted_additions(
        [{"name": "Spring Boot", "importance": "required"}],
        profil,
        ALIAS_TABLE,
        covered,
        skill_threshold(),
    )
    return [a.raw_name for a in additions]


def test_critere_4_spring_boot_dans_les_ajouts_permis(monkeypatch):
    monkeypatch.delenv("CV_SKILL_THRESHOLD", raising=False)
    assert "Spring Boot" in _ajouts(_profile({"spring": 7, "java": 6}))


def test_critere_5_sans_spring_au_profil_pas_d_ajout(monkeypatch):
    monkeypatch.delenv("CV_SKILL_THRESHOLD", raising=False)
    assert "Spring Boot" not in _ajouts(_profile({"java": 6}))


# --- Critère 6 : ce qui était déjà rattaché le reste -----------------------

_LOT_CRITERE_6 = [
    ("html5", "html"),
    ("css3", "css"),
    ("nuxtjs", "nuxt"),
    ("google cloud", "gcp"),
    ("ci/cd", "ci_cd"),
]


@pytest.mark.parametrize("ecriture, competence", _LOT_CRITERE_6)
def test_critere_6_rattachement_existant_inchange(ecriture, competence):
    reconnues, manquantes = _reconnues_manquantes(ecriture)
    assert ecriture in reconnues
    assert ecriture not in manquantes
    assert canonicalize(ecriture, ALIAS_TABLE) == competence


# --- Critère 7 : le fichier se charge, aucune écriture sous deux compétences -


def test_critere_7_fichier_alias_se_charge_sans_doublon():
    # load_alias_table lève DuplicateAliasError si une écriture est rattachée
    # à deux compétences ; on recharge ici le fichier du dépôt.
    table = load_alias_table(ALIAS_PATH)
    assert table._index
