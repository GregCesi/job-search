"""How far a score can move by luck, and whether a gap is real (TCK-431).

Two kinds of luck sit behind the score of a run:

- the model: asked twice, it does not always give the same answer. Repeating the
  same run shows how far the score moves when nothing changed;
- the offers: with 60 other offers the score would differ. The bootstrap shows
  it: draw 60 offers among the 60, with repeats, score them, a thousand times.
  95 % of those scores fall between two bounds, the interval.

To compare two prompts, the bootstrap runs on the gap, with the same offers drawn
on both sides: a hard offer is hard for both, so its difficulty cancels out. That
interval alone is not enough: it takes the answers of the runs as they are, and
called two halves of the same series different. A gap must also exceed the luck of
the model.

Pure functions over graded runs, no model call.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from statistics import mean, variance

from orchestrator.job_search.reference.metrics import OfferComparison, aggregate

# One run: offer id → graded answer. A series: the same configuration, repeated.
Run = dict[str, OfferComparison]
Series = list[Run]

# Metric of `AggregateMetrics` → factor to its display unit (points out of 10,
# or percent).
SCORES = {
    "note_moyenne": 1,
    "technos_f1_moyen": 100,
    "technos_f1_micro": 100,
    "importance_moyenne": 100,
    "langues_moyenne": 100,
    "seniorite_part_juste": 100,
    "domaine_part_juste": 100,
    "niveau_role_part_juste": 100,
}
OVERALL = "note_moyenne"

N_DRAWS = 1000
# Fixed, so that the same runs always print the same interval.
SEED = 431

# Student's t, two-sided 95 %, by degrees of freedom (runs of both series, minus
# two). Few runs estimate the noise badly: the fewer, the larger the factor.
_T_95 = {
    2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
    10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120,
}  # fmt: skip

# Points out of 10 from which an offer counts as better or worse.
OFFER_STEP = 0.5

Interval = tuple[float, float]


def _run_scores(run: Run, ids: list[str]) -> dict[str, float]:
    metrics = aggregate([run[i] for i in ids]).as_dict()
    return {name: factor * metrics[name] for name, factor in SCORES.items()}


def _series_scores(series: Series, ids: list[str]) -> dict[str, float]:
    """Average over the runs of a series, on the given offers."""
    runs = [_run_scores(run, ids) for run in series]
    return {name: mean(r[name] for r in runs) for name in SCORES}


def _bounds(values: list[float]) -> Interval:
    """The two values between which 95 % of the draws fall."""
    ordered = sorted(values)
    cut = round(len(ordered) * 0.025)
    return ordered[cut], ordered[-cut - 1]


def _draws(ids: list[str], n_draws: int) -> list[list[str]]:
    rng = random.Random(SEED)
    return [rng.choices(ids, k=len(ids)) for _ in range(n_draws)]


def _check_offers(series: Series) -> list[str]:
    ids = sorted(series[0])
    if any(sorted(run) != ids for run in series):
        raise ValueError("the runs do not cover the same offers")
    return ids


@dataclass(frozen=True)
class Spread:
    """One score over a series. `noise` is the gap that luck alone can put
    between the averages of two series of that many runs: below it, a change
    proves nothing."""

    per_run: list[float]
    average: float
    noise: float
    interval: Interval


def noise_between_averages(before: list[float], after: list[float]) -> float:
    """Gap that luck alone can put between the averages of two series of runs."""
    n, m = len(before), len(after)
    if min(n, m) < 2:
        raise ValueError("measuring the noise takes at least two runs per series")
    freedom = n + m - 2
    pooled = ((n - 1) * variance(before) + (m - 1) * variance(after)) / freedom
    return _T_95[min(freedom, max(_T_95))] * (pooled * (1 / n + 1 / m)) ** 0.5


def measure(series: Series, n_draws: int = N_DRAWS) -> dict[str, Spread]:
    ids = _check_offers(series)
    per_run = [_run_scores(run, ids) for run in series]
    drawn = [_series_scores(series, draw) for draw in _draws(ids, n_draws)]
    return {
        name: Spread(
            per_run=[r[name] for r in per_run],
            average=mean(r[name] for r in per_run),
            # A second series of as many runs, assumed to move as much.
            noise=noise_between_averages(*[[r[name] for r in per_run]] * 2),
            interval=_bounds([d[name] for d in drawn]),
        )
        for name in SCORES
    }


@dataclass(frozen=True)
class Gap:
    """After minus before, for one score. `noise` is what the luck of the model
    can put between the two averages, `interval` what the choice of offers can."""

    before: float
    after: float
    noise: float
    interval: Interval

    @property
    def value(self) -> float:
        return self.after - self.before

    @property
    def verdict(self) -> str:
        """Proven only past both kinds of luck."""
        if abs(self.value) <= self.noise:
            return "not proven"
        if self.interval[0] > 0:
            return "better"
        return "worse" if self.interval[1] < 0 else "not proven"


def compare(before: Series, after: Series, n_draws: int = N_DRAWS) -> dict[str, Gap]:
    """The gap between two series on the same offers. Every draw uses the same
    offers on both sides."""
    ids = _check_offers(before + after)
    old = [_run_scores(run, ids) for run in before]
    new = [_run_scores(run, ids) for run in after]
    gaps: dict[str, list[float]] = {name: [] for name in SCORES}
    for draw in _draws(ids, n_draws):
        a, b = _series_scores(before, draw), _series_scores(after, draw)
        for name in SCORES:
            gaps[name].append(b[name] - a[name])
    out = {}
    for name in SCORES:
        a, b = [r[name] for r in old], [r[name] for r in new]
        noise = noise_between_averages(a, b)
        out[name] = Gap(mean(a), mean(b), noise, _bounds(gaps[name]))
    return out


def offer_scores(series: Series) -> dict[str, list[float]]:
    """Score out of 10 of each offer in each run."""
    return {i: [run[i].notes.note_globale for run in series] for i in series[0]}


def moved_offers(before: Series, after: Series) -> tuple[list[str], list[str]]:
    """Offers whose average score rises, then falls, by `OFFER_STEP` or more. A
    stable average can hide offers that improved and others that broke."""
    old, new = offer_scores(before), offer_scores(after)
    change = {i: mean(new[i]) - mean(old[i]) for i in old}
    return (
        [i for i, c in change.items() if c >= OFFER_STEP],
        [i for i, c in change.items() if c <= -OFFER_STEP],
    )
