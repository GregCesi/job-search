"""Tests TCK-416: the extractor imposes its output format on Ollama.

Decisions of 29 December 2026 (ticket page): the call carries the JSON schema of
the expected facts, the prompt does not move, and two extractions made with and
without the imposed format never share a version.
"""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import orchestrator.job_search.scoring.extractor as extractor
from orchestrator.job_search.sources.base import (
    ExtractedFacts,
    JobOffer,
    RoleLevel,
    SeniorityLevel,
)

ANSWER = {
    "seniority_required": "senior",
    "techs_required": [{"name": "Python", "importance": "core"}],
    "domain": "backend",
    "role_level": "ic",
    "langues_requises": ["français"],
}


@pytest.fixture
def ollama_calls(monkeypatch, tmp_path):
    """Fake `ollama.Client`: records each call, answers from `state["answers"]`."""
    state = {"answers": [json.dumps(ANSWER)], "calls": []}

    class _Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def chat(self, **kwargs):
            answer = state["answers"][
                min(len(state["calls"]), len(state["answers"]) - 1)
            ]
            state["calls"].append(kwargs)
            return SimpleNamespace(message=SimpleNamespace(content=answer))

    monkeypatch.setattr("ollama.Client", _Client)
    monkeypatch.setattr(extractor, "TRACE_PATH", tmp_path / "trace.jsonl")
    return state


def _offer() -> JobOffer:
    return JobOffer(
        source="test",
        source_id="1",
        fingerprint="",
        title="Développeur Python",
        description="Python en production.",
        company=None,
        location=None,
        remote=False,
        contract_type=None,
        url=None,
        fetched_at=datetime.now(timezone.utc),
    )


def test_call_carries_the_schema_and_a_length_cap(ollama_calls):
    facts = extractor.extract_facts(_offer(), model="m")
    (call,) = ollama_calls["calls"]
    assert call["format"] == extractor.answer_format()
    assert call["options"]["num_predict"] == extractor._MAX_ANSWER_TOKENS
    assert facts is not None and not facts.parse_failed


def test_schema_asks_for_every_field_in_the_order_of_the_prompt():
    schema = extractor.answer_format()
    fields = list(schema["properties"])
    positions = [extractor._SYSTEM_PROMPT.index(f'"{name}"') for name in fields]
    assert positions == sorted(positions)
    assert schema["required"] == fields
    assert set(fields) == set(ExtractedFacts.model_fields) - {"parse_failed"}
    assert schema["additionalProperties"] is False


def test_schema_allows_the_values_of_the_prompt_and_no_other():
    schema = extractor.answer_format()
    defs = schema["$defs"]
    allowed = {
        "seniority_required": defs["SeniorityLevel"]["enum"],
        "domain": schema["properties"]["domain"]["enum"],
        "role_level": defs["RoleLevel"]["enum"],
    }
    for name, values in allowed.items():
        assert f'"{name}": "<{"|".join(values)}>"' in extractor._SYSTEM_PROMPT
    assert allowed["seniority_required"] == [s.value for s in SeniorityLevel]
    assert allowed["role_level"] == [r.value for r in RoleLevel]


def test_a_cut_answer_is_asked_again(ollama_calls):
    whole = json.dumps(ANSWER)
    ollama_calls["answers"] = [whole[:60], whole]
    facts = extractor.extract_facts(_offer(), model="m")
    assert len(ollama_calls["calls"]) == 2
    assert facts is not None and facts.seniority_required is SeniorityLevel.senior


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("answer_format", lambda: {"type": "object"}),
        ("_MAX_ANSWER_TOKENS", 64),
    ],
)
def test_changing_the_call_changes_the_version(monkeypatch, name, value):
    before = extractor.extraction_version("m")
    monkeypatch.setattr(extractor, name, value)
    assert extractor.extraction_version("m") != before


def test_version_differs_from_the_runs_without_imposed_format():
    # Version of the five runs of 23 December 2026, before the format.
    assert extractor.extraction_version("llama3") != "llama3|p67c49594|s1"
