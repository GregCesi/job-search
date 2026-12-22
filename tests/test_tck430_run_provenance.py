"""Tests TCK-430: is a score good, and what produced it?

Decisions of 22 December 2026 (ticket page): the score of always answering the
most frequent value stands next to seniority, domain and role level, with a table
of the answers per true value; every run records the formula version, the aliases,
the prompt and the state of the code; the answers of the model are kept in a file
that can be graded again.
"""

import json
import subprocess
from dataclasses import replace

import pytest
from mlflow.tracking import MlflowClient

import orchestrator.job_search.reference.provenance as provenance_module
import orchestrator.job_search.reference.replay as replay
from orchestrator.job_search.matching.profile import (
    Profile,
    RoleCeiling,
    SearchCriteria,
    SkillEntry,
)
from orchestrator.job_search.reference.dataset import ReferenceEntry
from orchestrator.job_search.reference.metrics import (
    aggregate,
    compare_offer,
    field_readings,
)
from orchestrator.job_search.reference.notes import FORMULA_HISTORY, FORMULA_VERSION
from orchestrator.job_search.reference.provenance import (
    code_version,
    current_provenance,
)
from orchestrator.job_search.reference.regrade import regrade
from orchestrator.job_search.reference.report import render_report
from orchestrator.job_search.reference.report_html import render_html
from orchestrator.job_search.reference.run_file import load_run
from orchestrator.job_search.scoring.aliases import AliasTable, table_fingerprint
from orchestrator.job_search.scoring.extractor import prompt_text
from orchestrator.job_search.sources.base import ExtractedFacts, TechRequirement

TABLE = AliasTable(_index={"js": "javascript", "javascript": "javascript"})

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


def _facts(techs=(), languages=(), role="ic", seniority="intermediate"):
    return ExtractedFacts(
        seniority_required=seniority,
        techs_required=[TechRequirement(name=n, importance=i) for n, i in techs],
        domain="backend",
        role_level=role,
        langues_requises=list(languages),
    )


def _compare(offer_id, extracted, expected):
    return compare_offer(offer_id, extracted, expected, PROFILE, TABLE, 1.0)


def _roles(*pairs):
    """One comparison per (true role, answered role); `None` is a failure."""
    return [
        _compare(
            str(i),
            None if answer is None else _facts(role=answer),
            _facts(role=true),
        )
        for i, (true, answer) in enumerate(pairs)
    ]


# --- Formula version -------------------------------------------------------

# Score out of 10 of the same five offers, per formula version. When the test
# below turns red, the formula changed: add a version to FORMULA_HISTORY and its
# scores here. Never edit the scores of an existing version.
SCORES_PER_VERSION = {2: [10.0, 8.61, 6.0, 6.67, 0.0]}


def _fixed_offers():
    full = [("python", "core"), ("Next.js", "required")]
    return [
        # Same tech, two spellings.
        _compare(
            "1", _facts([("python", "core"), ("nextjs", "required")]), _facts(full)
        ),
        # One found with the wrong importance, one missed, one invented.
        _compare(
            "2",
            _facts(
                [("python", "required"), ("js", "core"), ("java", "core")], ["anglais"]
            ),
            _facts(
                [("python", "core"), ("javascript", "core"), ("go", "core")],
                ["anglais"],
            ),
        ),
        # No expected tech, one invented; importance does not apply.
        _compare("3", _facts([("java", "core")], role="lead"), _facts()),
        # Wrong seniority and missed language.
        _compare("4", _facts(full, seniority="senior"), _facts(full, ["français"])),
        _compare("5", None, _facts(full)),
    ]


def test_formula_change_needs_a_new_version():
    scores = [round(c.notes.note_globale, 2) for c in _fixed_offers()]
    assert scores == SCORES_PER_VERSION[FORMULA_VERSION], (
        "The same answers get another score: add a version to FORMULA_HISTORY."
    )


# --- Baseline and answers per true value -----------------------------------


def test_baseline_and_answers_per_true_value():
    run = _roles(
        ("ic", "ic"), ("ic", "ic"), ("ic", "lead"), ("ic", None), ("lead", "ic"),
        ("manager", "manager"),
    )  # fmt: skip
    role = field_readings(run)["role_level"]
    assert (role.baseline_value, role.n_baseline_right, role.n_right) == ("ic", 4, 3)
    assert role.answers == {
        "ic": {"ic": 2, "lead": 1, None: 1},
        "lead": {"ic": 1},
        "manager": {"manager": 1},
    }
    assert (role.n_recognised("lead"), role.n_expected("lead")) == (0, 1)
    agg = aggregate(run)
    assert agg.role_level_baseline == pytest.approx(4 / 6)
    assert agg.as_dict()["role_level_baseline"] == agg.role_level_baseline


def test_tie_always_names_the_same_baseline():
    one = field_readings(_roles(("lead", "ic"), ("ic", "ic")))["role_level"]
    other = field_readings(_roles(("ic", "ic"), ("lead", "ic")))["role_level"]
    assert one.baseline_value == other.baseline_value == "ic"


def test_no_offer_no_reading():
    assert field_readings([]) == {}
    assert aggregate([]).role_level_baseline == 0.0


def test_reports_show_the_baseline_and_the_table():
    run = _roles(("ic", "lead"), ("ic", "ic"), ("ic", None), ("lead", "lead"))
    html = render_html("m", "fp", aggregate(run), run, {})
    assert '75% <span class="small">toujours « ic »</span>' in html
    assert "1 offre de moins" in html
    assert "<th>ic</th><th>lead</th><th>extraction échouée</th>" in html
    assert (
        "<tr><td>ic</td><td><b>1</b></td><td>1</td><td>1</td><td>1 sur 3</td></tr>"
        in html
    )
    text = render_report("m", "fp", aggregate(run), run)
    assert (
        "Niveau de rôle juste : 50.00% (en répondant toujours « ic » : 75.00%)" in text
    )


# --- What produced the score -----------------------------------------------


def _git(root, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(root), *args],
        check=True,
        capture_output=True,
    )


def test_uncommitted_code_is_listed_and_documents_are_not(tmp_path):
    (tmp_path / "orchestrator").mkdir()
    (tmp_path / "docs").mkdir()
    code, doc = tmp_path / "orchestrator" / "a.py", tmp_path / "docs" / "b.md"
    code.write_text("1")
    doc.write_text("1")
    _git(tmp_path, "init")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "x")
    commit, uncommitted = code_version(tmp_path)
    assert len(commit) == 7 and uncommitted == []

    doc.write_text("2")
    assert code_version(tmp_path)[1] == []
    code.write_text("2")
    (tmp_path / "orchestrator" / "new.py").write_text("1")
    assert code_version(tmp_path)[1] == ["orchestrator/a.py", "orchestrator/new.py"]


def test_without_git_the_state_is_unknown(tmp_path):
    assert code_version(tmp_path) == (None, None)


def test_alias_fingerprint_follows_the_aliases():
    more = AliasTable(_index={**TABLE._index, "py": "python"})
    assert table_fingerprint(TABLE) != table_fingerprint(more)
    reordered = AliasTable(_index=dict(reversed(TABLE._index.items())))
    assert table_fingerprint(TABLE) == table_fingerprint(reordered)


def test_html_says_what_produced_the_score(monkeypatch):
    monkeypatch.setattr(
        provenance_module, "code_version", lambda: ("abc1234", ["orchestrator/x.py"])
    )
    run = _roles(("ic", "ic"))
    dirty = current_provenance("llama3", "fp", TABLE)
    html = render_html("llama3", "fp", aggregate(run), run, {}, provenance=dirty)
    assert f"<b>v{FORMULA_VERSION}</b>" in html
    assert "commit abc1234" in html and "orchestrator/x.py" in html
    assert "du code n'était pas commité" in html
    assert "You are a technical job offer analyzer" in html
    clean = render_html(
        "llama3", "fp", aggregate(run), run, {},
        provenance=replace(dirty, uncommitted=[]),
    )  # fmt: skip
    assert "tout était commité" in clean and "Attention" not in clean


# --- The answers are kept and can be graded again --------------------------


@pytest.fixture
def replayed(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "ensure_models_available", lambda *a, **k: None)
    monkeypatch.setattr(
        replay,
        "_extract_one",
        lambda offer, model, host: (
            (_facts([("python", "core")]), '{"raw": 1}')
            if offer.source_id == "1"
            else (None, "unreadable")
        ),
    )
    entry = ReferenceEntry(
        title="t", text="x", attendu=_facts([("python", "core")]), relu=True
    )
    entries = {"1": entry, "2": entry}
    result = replay.replay_jeu(
        entries,
        "m",
        profile=PROFILE,
        alias_table=TABLE,
        reports_dir=tmp_path / "reports",
    )
    return result, entries, tmp_path


def test_run_records_what_produced_the_score(replayed):
    result, _, _ = replayed
    client = MlflowClient()
    experiment = client.get_experiment_by_name(replay.EXPERIMENT_NAME)
    run = client.search_runs([experiment.experiment_id])[0]
    assert run.data.params["formula_version"] == str(FORMULA_VERSION)
    assert run.data.params["alias_fingerprint"] == table_fingerprint(TABLE)
    assert {"commit", "code_state"} <= set(run.data.params)
    names = {a.path for a in client.list_artifacts(run.info.run_id)}
    assert result.run_path.name in names
    saved = json.loads(result.run_path.read_text(encoding="utf-8"))
    assert saved["provenance"]["prompt"] == prompt_text()
    assert saved["answers"]["1"]["raw_response"] == '{"raw": 1}'
    assert saved["answers"]["2"]["facts"] is None


def test_regrade_gives_the_same_score_without_the_model(replayed):
    result, entries, tmp_path = replayed
    before = result.run_path.read_bytes()
    html_path, score, left_out = regrade(
        result.run_path,
        entries,
        profile=PROFILE,
        alias_table=TABLE,
        reports_dir=tmp_path / "again",
    )
    assert score == pytest.approx(result.aggregates.note_moyenne)
    assert left_out == []
    assert html_path.exists()
    assert result.run_path.read_bytes() == before


def test_regrade_uses_the_formula_of_today_and_keeps_the_origin(replayed):
    result, entries, tmp_path = replayed
    saved = json.loads(result.run_path.read_text(encoding="utf-8"))
    saved["provenance"] |= {
        "formula_version": 1,
        "answered_at": "2026-12-21T12:48:41+00:00",
        "prompt": "an older prompt",
    }
    result.run_path.write_text(json.dumps(saved), encoding="utf-8")
    assert load_run(result.run_path)[0].formula_version == 1
    html_path, _, left_out = regrade(
        result.run_path,
        {"1": entries["1"], "3": entries["1"]},
        profile=PROFILE,
        alias_table=TABLE,
        reports_dir=tmp_path / "again",
    )
    html = html_path.read_text(encoding="utf-8")
    assert f"<b>v{FORMULA_VERSION}</b>" in html
    assert FORMULA_HISTORY[FORMULA_VERSION].split(".")[0] in html
    assert "réponses du 21/12/2026 12:48 UTC" in html
    assert "an older prompt" in html
    # "2" is no longer annotated, "3" was never answered.
    assert left_out == ["2", "3"]
