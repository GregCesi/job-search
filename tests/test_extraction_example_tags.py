"""Tests TCK-390: the examples of the extraction prompt sit in XML tags.

Decision of 29 December 2026 (ticket page): tag the examples and change nothing
else, so that the next runs measure the tags alone.
"""

import hashlib
import json
import re
from datetime import datetime, timezone
from types import SimpleNamespace

import orchestrator.job_search.scoring.extractor as extractor
from orchestrator.job_search.sources.base import JobOffer

# The examples as they were in the five runs of 30 December 2026, before the tags.
TEXT_BEFORE_TAGS = "d8f7bfa9fac9e5df4c317ff665e5b921f67733a4d291385e0791ff8baf3b5f11"
VERSION_BEFORE_TAGS = "llama3|pdf4296cd|s1"


def test_each_example_sits_in_its_own_tag():
    block = re.fullmatch(
        r"<examples>\n(.*)</examples>\n", extractor._FEW_SHOT, flags=re.DOTALL
    )
    assert block is not None
    examples = re.findall(
        r"<example>\n(.*?)\n</example>", block.group(1), flags=re.DOTALL
    )
    assert [text.split(" — ")[0] for text in examples] == [
        "Example 1",
        "Example 2",
        "Example 3",
    ]
    for text in examples:
        json.loads(text.split("\n→ ")[1])


def test_the_text_of_the_examples_did_not_change():
    without_tags = re.sub(r"</?examples?>\n", "", extractor._FEW_SHOT)
    assert hashlib.sha256(without_tags.encode()).hexdigest() == TEXT_BEFORE_TAGS


def test_the_offer_comes_after_the_examples_and_outside_the_tags(monkeypatch, tmp_path):
    sent = []

    class _Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def chat(self, **kwargs):
            sent.append(kwargs["messages"][1]["content"])
            return SimpleNamespace(message=SimpleNamespace(content="{}"))

    monkeypatch.setattr("ollama.Client", _Client)
    monkeypatch.setattr(extractor, "TRACE_PATH", tmp_path / "trace.jsonl")
    offer = JobOffer(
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
    extractor.extract_facts(offer, model="m")
    assert sent[0].split("</examples>\n")[1] == (
        "\nTitle: Développeur Python\n"
        "Description: Python en production.\n"
        "Extract facts now:"
    )


def test_version_differs_from_the_runs_without_tags():
    assert extractor.extraction_version("llama3") != VERSION_BEFORE_TAGS
