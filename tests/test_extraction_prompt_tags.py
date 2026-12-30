"""Tests TCK-390: every part of the extraction prompt sits in its own XML tag.

Decisions of Grégoire (ticket page): the examples first, on 29 December 2026, then
the whole prompt and the offer, on 30 December. The text never changes, so that the
runs measure the tags alone.
"""

import hashlib
import json
import re
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import orchestrator.job_search.scoring.extractor as extractor
from orchestrator.job_search.sources.base import JobOffer

# The prompt as it was in the runs of the morning of 30 December 2026, before the tags.
SYSTEM_BEFORE_TAGS = "d440b4bbe41104effa389903fb93177cf1776a7f3924aad21914fc1f81bf177a"
EXAMPLES_BEFORE_TAGS = (
    "d8f7bfa9fac9e5df4c317ff665e5b921f67733a4d291385e0791ff8baf3b5f11"
)
# Without any tag, then with the examples alone in tags.
EARLIER_VERSIONS = {"llama3|pdf4296cd|s1", "llama3|p617cf95e|s1"}


def _without_tags(text: str) -> str:
    return re.sub(r"^</?[a-z_]+>\n", "", text, flags=re.MULTILINE)


def test_the_system_prompt_is_three_tagged_parts():
    parts = re.findall(
        r"^<([a-z_]+)>\n(.*?)\n</\1>$",
        extractor._SYSTEM_PROMPT,
        flags=re.DOTALL | re.MULTILINE,
    )
    assert [(tag, text.split()[0]) for tag, text in parts] == [
        ("instructions", "You"),
        ("output_format", "Reply"),
        ("rules", "Rules:"),
    ]
    assert extractor._SYSTEM_PROMPT.endswith("</rules>\n")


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


@pytest.mark.parametrize(
    ("text", "before"),
    [
        (extractor._SYSTEM_PROMPT, SYSTEM_BEFORE_TAGS),
        (extractor._FEW_SHOT, EXAMPLES_BEFORE_TAGS),
    ],
)
def test_the_text_of_the_prompt_did_not_change(text, before):
    assert hashlib.sha256(_without_tags(text).encode()).hexdigest() == before


def test_the_offer_sits_in_its_own_tag_after_the_examples(monkeypatch, tmp_path):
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
        description="Python en {production}.",
        company=None,
        location=None,
        remote=False,
        contract_type=None,
        url=None,
        fetched_at=datetime.now(timezone.utc),
        experience_required="D",
    )
    extractor.extract_facts(offer, model="m")
    assert sent[0].split("</examples>\n")[1] == (
        "\n<offer_to_analyze>\n"
        "Title: Développeur Python\n"
        "Description: Python en {production}.\n"
        "Experience hint: Débutant accepté\n"
        "</offer_to_analyze>\n"
        "Extract facts now:"
    )


def test_version_differs_from_the_earlier_runs():
    assert extractor.extraction_version("llama3") not in EARLIER_VERSIONS


def test_changing_what_surrounds_the_offer_changes_the_version(monkeypatch):
    before = extractor.extraction_version("m")
    monkeypatch.setattr(extractor, "_OFFER_BLOCK", "{title} {description} {hints}")
    assert extractor.extraction_version("m") != before
