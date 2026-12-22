"""Tests TCK-429: what the tech score counts.

Decisions of 22 December 2026 (ticket page): F1 per offer, averaged over offers
(macro), with precision, recall and the pooled F1 (micro) shown next to it; two
spellings of the same tech that differ only by case, spaces, dashes, underscores
or dots are the same tech; an alias never covers a typo.
"""

import pytest

from orchestrator.job_search.matching.profile import (
    Profile,
    RoleCeiling,
    SearchCriteria,
    SkillEntry,
)
from orchestrator.job_search.paths import ALIAS_PATH
from orchestrator.job_search.reference.metrics import aggregate, compare_offer
from orchestrator.job_search.reference.report_html import render_html
from orchestrator.job_search.scoring.aliases import canonicalize, load_alias_table
from orchestrator.job_search.sources.base import ExtractedFacts, TechRequirement

TABLE = load_alias_table(ALIAS_PATH)


def _facts(*names):
    return ExtractedFacts(
        seniority_required="intermediate",
        techs_required=[TechRequirement(name=n, importance="required") for n in names],
        domain="backend",
        langues_requises=["français"],
    )


def _compare(extracted, expected, offer_id="1"):
    profile = Profile(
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
    return compare_offer(offer_id, extracted, expected, profile, TABLE, 1.0)


@pytest.mark.parametrize(
    "left, right",
    [
        ("Next.js", "nextjs"),
        ("ni teststand", "NITestStand"),
        ("visual studio", "visualstudio"),
        ("Power-BI", "powerbi"),
        (".net core", "netcore"),
        ("GitHub Actions", "github_actions"),
        # Real aliases: normalisation cannot guess these.
        ("vs code", "Visual Studio Code"),
        ("vs code", "visualstudiocode"),
        ("vs code", "VSC"),
        ("azure service bus", "servicebus"),
        ("agent ia", "agents"),
        ("javascript", "js"),
    ],
)
def test_same_tech_written_differently(left, right):
    assert canonicalize(left, TABLE) == canonicalize(right, TABLE)


@pytest.mark.parametrize(
    "left, right",
    [
        ("c", "c++"),
        ("c", "c#"),
        ("c++", "c#"),
        ("c/c++", "c++"),
        ("visual studio", "vs code"),
        # Typos stay errors.
        ("primevue", "primvue"),
        ("llamaindex", "llmaindex"),
        ("codeceptjs", "cocedeptjs"),
    ],
)
def test_different_techs_stay_different(left, right):
    assert canonicalize(left, TABLE) != canonicalize(right, TABLE)


def test_report_names_stay_readable():
    c = _compare(
        _facts("visualstudio", "infrastructure as code"),
        _facts("visual studio", "red hat enterprise linux"),
    )
    assert c.techs_trouvees == ["visual_studio"]
    assert c.techs_manquees == ["red hat enterprise linux"]
    assert c.techs_inventees == ["infrastructure as code"]


def _run():
    small = _compare(_facts("a1", "b1", "x1"), _facts("a1", "b1"), "1")
    big = _compare(_facts("t1"), _facts("t1", "t2", "t3", "t4"), "2")
    empty_right = _compare(_facts(), _facts(), "3")
    empty_wrong = _compare(_facts("java"), _facts(), "4")
    return [small, big, empty_right, empty_wrong]


def test_macro_micro_and_offers_without_expected_tech():
    agg = aggregate(_run())
    # Per offer: 0.8, 0.4, 1 and 0. Pooled: 3 found, 3 missed, 2 invented.
    assert agg.technos_f1_moyen == pytest.approx((0.8 + 0.4 + 1 + 0) / 4)
    assert agg.technos_f1_micro == pytest.approx(6 / 11)
    assert agg.technos_precision == pytest.approx(3 / 5)
    assert agg.technos_rappel == pytest.approx(3 / 6)
    assert agg.n_offres_sans_techno == 2
    assert agg.n_offres_sans_techno_justes == 1


def test_html_shows_precision_and_recall_next_to_the_score():
    comparisons = _run()
    html = render_html("llama3", "abc", aggregate(comparisons), comparisons, {})
    assert "F1 par offre, puis moyenne (macro)" in html
    assert "Toutes les technos ensemble (micro)" in html
    assert "1 juste sur 2" in html
    # The two-tech offer can be checked by hand.
    assert "précision 2/3 · rappel 2/2 · F1 = 0,80 · importance 2/2" in html
    assert "aucune techno attendue, 1 inventée · F1 = 0" in html
    assert "aucune techno attendue, aucune sortie · F1 = 1" in html
