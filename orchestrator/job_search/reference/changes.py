"""What changed in the answers between two series of runs (TCK-416).

`compare` says whether a score moved. This module says which answers moved it:
offer by offer and field by field, the annotation, the answers before and the
answers after. Every run of a series votes, and a field has changed when its most
frequent answer has changed.

Pure functions over graded runs, no model call.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from math import comb
from statistics import mean

from orchestrator.job_search.reference.metrics import language_set, tech_importances
from orchestrator.job_search.reference.readings import FIELDS, field_values
from orchestrator.job_search.reference.spread import Series, offer_scores
from orchestrator.job_search.scoring.aliases import (
    AliasTable,
    canonicalize,
    readable_name,
)
from orchestrator.job_search.sources.base import ExtractedFacts

TECHS = "techs"
LANGUAGES = "languages"

# Answers that are not a value of the schema.
REFUSED = "refused"
ABSENT = "absent"
PRESENT = "present"

BETTER, WORSE, NEUTRAL = "better", "worse", "neutral"

Answers = list[ExtractedFacts | None]

# Below this chance of seeing such a shift without any real change, a change is
# not put down to luck. With five runs per side: 0 to 4 runs passes, 1 to 4 not.
LUCK_LIMIT = 0.05


def chance_of_shift(old: int, n_old: int, new: int, n_new: int) -> float:
    """Fisher's exact test, two-sided: an answer given by `old` runs out of `n_old`
    before and `new` out of `n_new` after. How often would luck alone split them at
    least as far?"""
    total = old + new
    ways = {
        k: comb(n_old, k) * comb(n_new, total - k)
        for k in range(max(0, total - n_new), min(n_old, total) + 1)
    }
    return sum(w for w in ways.values() if w <= ways[old]) / sum(ways.values())


@dataclass(frozen=True)
class Change:
    """One field, or one tech or language of a list, whose usual answer changed.
    `before` and `after` count the runs that gave each answer."""

    field: str
    item: str
    expected: str
    before: Counter[str]
    after: Counter[str]

    @property
    def effect(self) -> str:
        old, new = (
            _rightness(self.field, self.expected, usual(votes))
            for votes in (self.before, self.after)
        )
        if new == old:
            return NEUTRAL
        return BETTER if new > old else WORSE

    @property
    def may_be_luck(self) -> bool:
        """The runs did not move far enough from one answer to the other:
        repeating them without changing anything could have done it too."""
        n, m = self.before.total(), self.after.total()
        return all(
            chance_of_shift(self.before[v], n, self.after[v], m) >= LUCK_LIMIT
            for v in (usual(self.before), usual(self.after))
        )


@dataclass(frozen=True)
class OfferChanges:
    offer_id: str
    score_before: float
    score_after: float
    refused_before: int
    refused_after: int
    changes: list[Change] = field(default_factory=list)

    @property
    def gap(self) -> float:
        return self.score_after - self.score_before


def usual(votes: Counter[str]) -> str:
    """Most frequent answer; the name settles a tie, to stay repeatable."""
    return min(votes, key=lambda v: (-votes[v], v))


def _rightness(name: str, expected: str, answer: str) -> int:
    """How right an answer is. A tech found with the wrong importance is halfway.
    A refused answer is never right, even on what should be left out."""
    if answer == expected:
        return 2
    found = name == TECHS and ABSENT not in (expected, answer) and answer != REFUSED
    return 1 if found else 0


def _votes(
    answers: Answers, read: Callable[[ExtractedFacts], str | None]
) -> Counter[str]:
    return Counter(
        REFUSED if facts is None else read(facts) or ABSENT for facts in answers
    )


def _tech_names(answers: Answers, table: AliasTable) -> dict[str, str]:
    """Matching key → readable name, the first spelling met wins."""
    names: dict[str, str] = {}
    for facts in answers:
        for tech in facts.techs_required if facts else []:
            key = canonicalize(tech.name, table)
            if key is not None:
                names.setdefault(key, readable_name(tech.name, table))
    return names


def _candidates(
    expected: ExtractedFacts, before: Answers, after: Answers, table: AliasTable
) -> list[Change]:
    """Every field and every item met on either side, changed or not."""
    found = []
    for name in FIELDS:

        def value(facts: ExtractedFacts, name: str = name) -> str:
            return field_values(facts)[name]

        found.append(
            Change(
                name, "", value(expected), _votes(before, value), _votes(after, value)
            )
        )
    everyone = [expected, *before, *after]
    for language in sorted({x for f in everyone if f for x in language_set(f)}):

        def spoken(facts: ExtractedFacts, language: str = language) -> str:
            return PRESENT if language in language_set(facts) else ABSENT

        found.append(
            Change(
                LANGUAGES,
                language,
                spoken(expected),
                _votes(before, spoken),
                _votes(after, spoken),
            )
        )
    names = _tech_names(everyone, table)
    for key in sorted(names, key=names.__getitem__):

        def importance(facts: ExtractedFacts, key: str = key) -> str:
            return tech_importances(facts, table).get(key, ABSENT)

        found.append(
            Change(
                TECHS,
                names[key],
                importance(expected),
                _votes(before, importance),
                _votes(after, importance),
            )
        )
    return found


def _has_changed(change: Change) -> bool:
    old, new = usual(change.before), usual(change.after)
    # An item that should be out and is out says nothing, even when the other side
    # was refused as a whole.
    if {old, new} == {REFUSED, ABSENT} and change.expected == ABSENT:
        return False
    return old != new


def offer_changes(
    before: Series, after: Series, table: AliasTable
) -> list[OfferChanges]:
    """One entry per offer, changed or not, in the order of the dataset."""
    old_scores, new_scores = offer_scores(before), offer_scores(after)
    out = []
    for offer_id in before[0]:
        expected = before[0][offer_id].attendu
        if expected is None:
            raise ValueError(f"offer {offer_id} has no annotation")
        old: Answers = [run[offer_id].extrait for run in before]
        new: Answers = [run[offer_id].extrait for run in after]
        out.append(
            OfferChanges(
                offer_id=offer_id,
                score_before=mean(old_scores[offer_id]),
                score_after=mean(new_scores[offer_id]),
                refused_before=old.count(None),
                refused_after=new.count(None),
                changes=[
                    c for c in _candidates(expected, old, new, table) if _has_changed(c)
                ],
            )
        )
    return out


def answered_everywhere(before: Series, after: Series) -> tuple[Series, Series]:
    """Both series without the offers refused at least once: what the change does
    to the answers that were already readable."""
    kept = [
        i for i in before[0] if not any(r[i].extraction_failed for r in before + after)
    ]
    return (
        [{i: run[i] for i in kept} for run in before],
        [{i: run[i] for i in kept} for run in after],
    )


def count_effects(offers: list[OfferChanges]) -> dict[str, Counter[str]]:
    """Field → how many of its changes are better, worse or neutral."""
    counts: dict[str, Counter[str]] = {
        name: Counter() for name in (TECHS, LANGUAGES, *FIELDS)
    }
    for offer in offers:
        for change in offer.changes:
            counts[change.field][change.effect] += 1
    return counts
