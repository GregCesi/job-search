"""How to read the score of a single-value field (TCK-430).

Seniority, domain and role level have one right answer each. A share of right
answers means little alone: 53 of the 60 offers are `ic`, so answering `ic`
every time scores 88 % without reading anything. Two readings stand next to the
score: that baseline, and what the model answered for each true value.

Pure functions over (expected, extracted) facts, no model call.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from orchestrator.job_search.sources.base import ExtractedFacts

FactsPair = tuple[ExtractedFacts, ExtractedFacts | None]

FIELDS = ("seniority", "domain", "role_level")


def field_values(facts: ExtractedFacts) -> dict[str, str]:
    return {
        "seniority": facts.seniority_required.value,
        "domain": facts.domain,
        "role_level": facts.role_level.value,
    }


@dataclass(frozen=True)
class FieldReading:
    """One field over a run. In `answers`, the key `None` counts the offers
    whose extraction failed: they are wrong, and they are not a value."""

    n_offers: int
    n_right: int
    baseline_value: str
    n_baseline_right: int
    answers: dict[str, dict[str | None, int]]

    @property
    def baseline_share(self) -> float:
        return self.n_baseline_right / self.n_offers

    def n_expected(self, value: str) -> int:
        return sum(self.answers[value].values())

    def n_recognised(self, value: str) -> int:
        return self.answers[value].get(value, 0)


def read_field(pairs: list[FactsPair], field: str) -> FieldReading | None:
    """`None` without any offer: there is nothing to read."""
    if not pairs:
        return None
    counts: dict[str, Counter[str | None]] = {}
    for expected, extracted in pairs:
        answer = field_values(extracted)[field] if extracted is not None else None
        counts.setdefault(field_values(expected)[field], Counter())[answer] += 1
    # Most frequent true value first; the name settles a tie, so that two runs
    # on the same dataset always name the same baseline.
    ordered = sorted(counts, key=lambda v: (-counts[v].total(), v))
    return FieldReading(
        n_offers=len(pairs),
        n_right=sum(counts[v][v] for v in ordered),
        baseline_value=ordered[0],
        n_baseline_right=counts[ordered[0]].total(),
        answers={v: dict(counts[v]) for v in ordered},
    )
