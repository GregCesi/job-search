"""Tests TCK-431: how far does a score move by luck, and is a gap real?

Decisions of 28 December 2026 (ticket page): the reference is the average of
repeated runs; a change counts only when the gap exceeds the luck of the model
AND its paired interval leaves zero out.
"""

import json
from pathlib import Path

import pytest

from orchestrator.job_search.matching.profile import (
    Profile,
    RoleCeiling,
    SearchCriteria,
    SkillEntry,
)
from orchestrator.job_search.reference.baseline import write_baseline
from orchestrator.job_search.reference.compare import render_comparison
from orchestrator.job_search.reference.dataset import ReferenceEntry
from orchestrator.job_search.reference.metrics import aggregate, compare_offer
from orchestrator.job_search.reference.provenance import current_provenance
from orchestrator.job_search.reference.run_file import save_run
from orchestrator.job_search.reference.series import load_series
from orchestrator.job_search.reference.spread import (
    OVERALL,
    Gap,
    compare,
    measure,
    moved_offers,
    noise_between_averages,
)
from orchestrator.job_search.scoring.aliases import AliasTable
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
N = 20


def _facts(seniority="intermediate", domain="backend"):
    return ExtractedFacts(
        seniority_required=seniority,
        techs_required=[TechRequirement(name="python", importance="core")],
        domain=domain,
        role_level="ic",
        langues_requises=[],
    )


def _run(wrong_seniority=(), wrong_domain=(), failed=()):
    """One run over N offers. A wrong single-value field costs an offer 1/6."""
    return {
        str(i): compare_offer(
            str(i),
            None
            if i in failed
            else _facts(
                "senior" if i in wrong_seniority else "intermediate",
                "devops" if i in wrong_domain else "backend",
            ),
            _facts(),
            PROFILE,
            TABLE,
            2.0,
        )
        for i in range(N)
    }


# --- Luck of the model -----------------------------------------------------


def test_identical_runs_have_no_noise():
    spread = measure([_run({1}), _run({1})], n_draws=50)[OVERALL]
    assert spread.noise == 0
    assert spread.per_run[0] == spread.per_run[1] == pytest.approx(spread.average)


def test_noise_is_the_student_bound_on_two_averages():
    # Both series have a variance of 1; 4 degrees of freedom → 2.776.
    assert noise_between_averages([1, 2, 3], [4, 5, 6]) == pytest.approx(
        2.776 * (2 / 3) ** 0.5
    )


def test_one_run_measures_no_noise():
    with pytest.raises(ValueError, match="at least two runs"):
        measure([_run()], n_draws=10)


# --- Luck of the offers ----------------------------------------------------


def test_average_is_the_score_of_the_report():
    runs = [_run({1, 2}), _run({1}, failed={3})]
    spread = measure(runs, n_draws=50)[OVERALL]
    assert spread.per_run == [
        pytest.approx(aggregate(list(r.values())).note_moyenne) for r in runs
    ]


def test_interval_surrounds_the_average_and_is_repeatable():
    series = [_run(range(10)), _run(range(9))]
    first, again = measure(series), measure(series)
    low, high = first["seniorite_part_juste"].interval
    assert low < first["seniorite_part_juste"].average < high
    assert first == again


def test_offers_that_all_score_the_same_leave_no_doubt():
    spread = measure([_run(), _run()], n_draws=50)[OVERALL]
    assert spread.interval == (pytest.approx(10), pytest.approx(10))


# --- Is a gap real? --------------------------------------------------------


def test_large_and_steady_gain_is_proven():
    before = [_run(range(15), range(15)), _run(range(14), range(15))]
    after = [_run({0}), _run({0, 1})]
    gap = compare(before, after)[OVERALL]
    assert gap.value > gap.noise and gap.verdict == "better"
    assert compare(after, before)[OVERALL].verdict == "worse"


def test_same_answers_prove_nothing():
    series = [_run({1}), _run({2})]
    gap = compare(series, series)[OVERALL]
    assert (gap.value, gap.interval, gap.verdict) == (0, (0, 0), "not proven")


@pytest.mark.parametrize(
    ("gap", "verdict"),
    [
        (Gap(5.0, 5.5, noise=0.2, interval=(0.1, 0.9)), "better"),
        (Gap(5.5, 5.0, noise=0.2, interval=(-0.9, -0.1)), "worse"),
        # The interval alone called two halves of the same series different.
        (Gap(5.83, 5.68, noise=0.18, interval=(-0.27, -0.06)), "not proven"),
        # A gain carried by a few offers.
        (Gap(5.0, 5.5, noise=0.2, interval=(-0.1, 1.1)), "not proven"),
    ],
)
def test_a_gap_must_pass_both_tests(gap, verdict):
    assert gap.verdict == verdict


def test_stable_average_can_hide_offers_that_move():
    before, after = [_run({1}, {1})] * 2, [_run({2}, {2})] * 2
    assert compare(before, after, 20)[OVERALL].value == pytest.approx(0)
    assert moved_offers(before, after) == (["1"], ["2"])
    text = render_comparison(before, after, compare(before, after, 20))
    assert "montent d'au moins 0,5 point : 1 (1)" in text
    assert "baissent d'au moins 0,5 point : 1 (2)" in text


def test_series_must_cover_the_same_offers():
    short = {k: v for k, v in _run().items() if k != "0"}
    with pytest.raises(ValueError, match="same offers"):
        compare([_run(), _run()], [short, short], 10)


# --- From run files to the report ------------------------------------------

ENTRIES = {
    str(i): ReferenceEntry(title=f"offer <{i}>", text="x", attendu=_facts(), relu=True)
    for i in range(N)
}


def _saved(tmp_path: Path, name: str, run) -> Path:
    return save_run(
        tmp_path / name, current_provenance("m", "fp", TABLE), list(run.values())
    )


def test_report_of_repeated_runs(tmp_path):
    paths = [
        _saved(tmp_path, "a.json", _run({1}, failed={5})),
        _saved(tmp_path, "b.json", _run({1, 2}, failed={5})),
    ]
    path, spreads = write_baseline(
        paths, ENTRIES, profile=PROFILE, alias_table=TABLE, reports_dir=tmp_path / "r"
    )
    html = path.read_text(encoding="utf-8")
    average = f"{spreads[OVERALL].average:.2f}".replace(".", ",")
    assert f"{average} <small>/ 10</small>" in html
    assert "19 <small>sur 20</small>" in html  # only offer 2 moves
    assert "<b>2</b> · offer &lt;2&gt;" in html and "<b>1</b> · offer" not in html
    assert "note 0</h2><ul><li><b>5</b>" in html
    assert "0 min 40 s" in html  # 20 offers of 2 s
    assert "Ce qui a produit cette note" in html


def test_series_refuses_mixed_prompts_and_missing_offers(tmp_path):
    a, b = _saved(tmp_path, "a.json", _run()), _saved(tmp_path, "b.json", _run())
    payload = json.loads(b.read_text(encoding="utf-8"))
    payload["provenance"]["extraction_version"] = "m|other|s1"
    b.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="mix configurations"):
        load_series([a, b], ENTRIES, profile=PROFILE, alias_table=TABLE)
    more = ENTRIES | {"99": ENTRIES["1"]}
    with pytest.raises(ValueError, match="does not cover"):
        load_series([a], more, profile=PROFILE, alias_table=TABLE)
