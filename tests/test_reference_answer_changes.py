"""Tests TCK-416: which answers changed between two series of runs?

Decisions of 29 December 2026 (ticket page): after each improvement Grégoire reads
only the offers whose answer changed, with the annotation, the answers before and
after, and what gets better or worse.
"""

import json
from collections import Counter
from dataclasses import replace

import pytest

from orchestrator.job_search.matching.profile import (
    Profile,
    RoleCeiling,
    SearchCriteria,
    SkillEntry,
)
from orchestrator.job_search.reference.changes import (
    ABSENT,
    BETTER,
    NEUTRAL,
    REFUSED,
    WORSE,
    chance_of_shift,
    count_effects,
    offer_changes,
)
from orchestrator.job_search.reference.compare import (
    gap_without_refusals,
    write_changes,
)
from orchestrator.job_search.reference.dataset import ReferenceEntry
from orchestrator.job_search.reference.metrics import compare_offer
from orchestrator.job_search.reference.provenance import current_provenance
from orchestrator.job_search.reference.run_file import load_run, save_run
from orchestrator.job_search.reference.series import load_series
from orchestrator.job_search.reference.spread import compare
from orchestrator.job_search.scoring.aliases import AliasTable
from orchestrator.job_search.scoring.extractor import answer_format
from orchestrator.job_search.sources.base import ExtractedFacts, TechRequirement

TABLE = AliasTable(_index={})
PROFILE = Profile(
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


def _facts(techs=(("python", "core"),), languages=("français",), seniority="junior"):
    return ExtractedFacts(
        seniority_required=seniority,
        techs_required=[TechRequirement(name=n, importance=i) for n, i in techs],
        domain="backend",
        role_level="ic",
        langues_requises=list(languages),
    )


EXPECTED = _facts()


def _series(*answers):
    """One run per answer, on a single offer."""
    return [
        {"1": compare_offer("1", facts, EXPECTED, PROFILE, TABLE, 1.0, "raw <answer>")}
        for facts in answers
    ]


def _changes(before, after):
    (offer,) = offer_changes(_series(*before), _series(*after), TABLE)
    return offer


def _effects(offer):
    return {c.item or c.field: c.effect for c in offer.changes}


def test_same_answers_change_nothing():
    assert _changes([_facts()] * 2, [_facts()] * 2).changes == []


def test_a_field_changes_when_its_usual_answer_does():
    senior, junior = _facts(seniority="senior"), _facts()
    # Still senior two times out of three: the usual answer holds.
    assert _changes([senior] * 3, [senior, senior, junior]).changes == []
    (change,) = _changes([senior] * 3, [senior, junior, junior]).changes
    assert (change.field, change.expected) == ("seniority", "junior")
    assert change.after == Counter(junior=2, senior=1)
    assert change.effect == BETTER


def test_a_change_is_firm_when_enough_runs_changed_their_mind():
    senior, junior = _facts(seniority="senior"), _facts()

    def may_be_luck(before: int, after: int) -> bool:
        """Runs out of five that answer junior, before and after."""
        (change,) = _changes(
            [junior] * before + [senior] * (5 - before),
            [junior] * after + [senior] * (5 - after),
        ).changes
        return change.may_be_luck

    assert not may_be_luck(0, 5) and not may_be_luck(0, 4) and not may_be_luck(1, 5)
    assert may_be_luck(1, 4) and may_be_luck(2, 5) and may_be_luck(2, 3)
    # Fisher's exact test, 0 of 5 against 4 of 5: 2 * 5 / 210.
    assert chance_of_shift(0, 5, 4, 5) == pytest.approx(10 / 210)


def test_techs_are_read_one_by_one():
    before = _facts([("java", "core"), ("python", "required")])
    after = _facts([("Python", "core"), ("kafka", "required")])
    offer = _changes([before] * 2, [after] * 2)
    # java was invented and leaves, python gets its right importance, kafka comes.
    assert _effects(offer) == {"java": BETTER, "python": BETTER, "kafka": WORSE}
    kafka = next(c for c in offer.changes if c.item == "kafka")
    assert kafka.expected == ABSENT and kafka.before == Counter({ABSENT: 2})


def test_two_spellings_of_a_tech_are_one_answer():
    offer = _changes([_facts([("Next.js", "core")])], [_facts([("nextjs", "core")])])
    assert offer.changes == []


def test_languages_and_wrong_answers_that_stay_wrong():
    before = _facts(languages=["français", "anglais"], seniority="senior")
    after = _facts(languages=[], seniority="lead")
    assert _effects(_changes([before], [after])) == {
        "seniority": NEUTRAL,
        "anglais": BETTER,
        "français": WORSE,
    }


def test_an_answer_no_longer_refused():
    after = _facts([("java", "core")])
    offer = _changes([None] * 2, [after] * 2)
    assert (offer.refused_before, offer.refused_after) == (2, 0)
    assert offer.score_before == 0 and offer.gap > 0
    effects = _effects(offer)
    # Reading the offer again is progress, inventing java is not.
    assert effects["seniority"] == BETTER and effects["français"] == BETTER
    assert effects["java"] == NEUTRAL and effects["python"] == NEUTRAL
    assert all(c.before == Counter({REFUSED: 2}) for c in offer.changes)


def test_gap_without_the_refused_offers():
    def run(first, second):
        return {
            i: compare_offer(i, facts, EXPECTED, PROFILE, TABLE, 1.0)
            for i, facts in (("1", first), ("2", second))
        }

    good, wrong = _facts(), _facts(seniority="senior")
    before, after = [run(None, good)] * 2, [run(good, wrong)] * 2
    n_offers, gap = gap_without_refusals(before, after)
    # Offer 1 is repaired and hides that offer 2 gets worse.
    assert n_offers == 1 and gap.value < 0
    assert gap_without_refusals(after, after) is None


def test_effects_are_counted_per_field():
    offer = _changes(
        [_facts([("java", "core")])], [_facts([("python", "core"), ("go", "core")])]
    )
    assert count_effects([offer])["techs"] == Counter({BETTER: 2, WORSE: 1})


# --- From run files to the page --------------------------------------------

ENTRIES = {
    "1": ReferenceEntry(title="offer <1>", text="x", attendu=EXPECTED, relu=True)
}


def _load(tmp_path, name, answers, **origin):
    paths = [
        save_run(
            tmp_path / f"{name}{i}.json",
            replace(current_provenance("m", "fp", TABLE), **origin),
            list(run.values()),
        )
        for i, run in enumerate(_series(*answers))
    ]
    return load_series(paths, ENTRIES, profile=PROFILE, alias_table=TABLE)


def test_page_shows_annotation_before_and_after(tmp_path):
    before = _load(
        tmp_path, "a", [None, None], extraction_version="m|old", output_format=None
    )
    after = _load(tmp_path, "b", [_facts(), _facts(seniority="senior")])
    gaps = compare(before.runs, after.runs, 20)
    path = write_changes(
        before, after, gaps, ENTRIES, alias_table=TABLE, reports_dir=tmp_path / "r"
    )
    html = path.read_text(encoding="utf-8")
    assert path.name.startswith("changes_m_")
    assert "1 · offer &lt;1&gt;" in html and "raw &lt;answer&gt;" in html
    assert "2 <small>sur 2</small> → 0 <small>sur 2</small>" in html
    assert "réponse refusée <span class='small'>2/2</span>" in html
    assert "peuvent être le hasard : 1" in html  # two runs per side prove nothing
    assert "m|old" in html and "imposé à Ollama" in html


def test_run_file_keeps_the_imposed_format(tmp_path):
    path = save_run(tmp_path / "a.json", current_provenance("m", "fp", TABLE), [])
    assert load_run(path)[0].output_format == answer_format()
    # A run made before TCK-416 has no such key.
    payload = json.loads(path.read_text(encoding="utf-8"))
    del payload["provenance"]["output_format"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_run(path)[0].output_format is None


def test_series_keep_the_format_of_their_runs(tmp_path):
    old = _load(tmp_path, "a", [_facts()], output_format=None)
    assert old.provenance.output_format is None
    with pytest.raises(ValueError, match="mix configurations"):
        load_series(
            [
                *old.paths,
                *_load(tmp_path, "b", [_facts()], extraction_version="z").paths,
            ],
            ENTRIES,
            profile=PROFILE,
            alias_table=TABLE,
        )
