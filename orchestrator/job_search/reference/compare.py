"""CLI: is a new prompt better than the reference, or just lucky? (TCK-431).

Usage:
    python -m orchestrator.job_search.reference.compare --jeu <jeu>.json --before <run>.json ... --after <run>.json ...

Does not call the model. Both series are graded with the current formula, on the
same offers. Writes one HTML page of the answers that changed (TCK-416) and leaves
the runs untouched.
"""

import argparse
from datetime import datetime, timezone
from pathlib import Path

from orchestrator.job_search.matching.profile import load_profile
from orchestrator.job_search.paths import ALIAS_PATH, PROFILE_PATH
from orchestrator.job_search.reference.baseline_html import LABELS, number
from orchestrator.job_search.reference.changes import answered_everywhere, offer_changes
from orchestrator.job_search.reference.changes_html import VERDICTS, render_changes
from orchestrator.job_search.reference.dataset import (
    JEU_PATH,
    ReferenceEntry,
    load_jeu,
)
from orchestrator.job_search.reference.replay import REPORTS_DIR
from orchestrator.job_search.reference.series import LoadedSeries, load_series
from orchestrator.job_search.reference.spread import (
    OFFER_STEP,
    OVERALL,
    Gap,
    Series,
    compare,
    moved_offers,
)
from orchestrator.job_search.scoring.aliases import AliasTable, load_alias_table


def _signed(value: float, name: str) -> str:
    return ("+" if value > 0 else "") + number(value, name)


def render_comparison(before: Series, after: Series, gaps: dict[str, Gap]) -> str:
    lines = [
        f"{LABELS[name]:<34}{number(g.before, name):>6} → {number(g.after, name):<6}"
        f" écart {_signed(g.value, name):>6} (hasard du modèle : {number(g.noise, name)},"
        f" fourchette : {_signed(g.interval[0], name)} à {_signed(g.interval[1], name)})"
        f" : {VERDICTS[g.verdict]}"
        for name, g in gaps.items()
    ]
    lines.append(
        "Progrès ou recul : l'écart dépasse le hasard du modèle et sa fourchette ne "
        "contient pas zéro."
    )
    up, down = moved_offers(before, after)
    step = str(OFFER_STEP).replace(".", ",")
    lines += [
        f"Offres qui montent d'au moins {step} point : {len(up)} ({', '.join(up)})",
        f"Offres qui baissent d'au moins {step} point : {len(down)} ({', '.join(down)})",
    ]
    return "\n".join(lines)


def write_changes(
    before: LoadedSeries,
    after: LoadedSeries,
    gaps: dict[str, Gap],
    entries: dict[str, ReferenceEntry],
    readable: tuple[int, Gap] | None = None,
    *,
    alias_table: AliasTable,
    reports_dir: Path = REPORTS_DIR,
) -> Path:
    offers = offer_changes(before.runs, after.runs, alias_table)
    reports_dir.mkdir(parents=True, exist_ok=True)
    model = after.provenance.model.replace(":", "-").replace("/", "-")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = reports_dir / f"changes_{model}_{stamp}.html"
    path.write_text(
        render_changes(before, after, gaps, offers, entries, readable),
        encoding="utf-8",
    )
    return path


def gap_without_refusals(before: Series, after: Series) -> tuple[int, Gap] | None:
    """Number of offers never refused, and their gap. `None` when no offer was
    refused, or when every one was."""
    old, new = answered_everywhere(before, after)
    if len(old[0]) in (0, len(before[0])):
        return None
    return len(old[0]), compare(old, new)[OVERALL]


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare two series of runs")
    parser.add_argument("--before", required=True, nargs="+", type=Path)
    parser.add_argument("--after", required=True, nargs="+", type=Path)
    parser.add_argument("--jeu", default=str(JEU_PATH))
    parser.add_argument("--profile", default=str(PROFILE_PATH))
    args = parser.parse_args()

    profile, _ = load_profile(args.profile)
    table = load_alias_table(ALIAS_PATH)
    entries = load_jeu(Path(args.jeu))
    before, after = (
        load_series(paths, entries, profile=profile, alias_table=table)
        for paths in (args.before, args.after)
    )
    gaps = compare(before.runs, after.runs)
    print(render_comparison(before.runs, after.runs, gaps))
    readable = gap_without_refusals(before.runs, after.runs)
    if readable:
        n_offers, gap = readable
        print(
            f"Sans les offres refusées au moins une fois ({n_offers} offres) : "
            f"{number(gap.before, OVERALL)} → {number(gap.after, OVERALL)}, "
            f"{VERDICTS[gap.verdict]}"
        )
    path = write_changes(before, after, gaps, entries, readable, alias_table=table)
    print(f"Page des différences : {path}")


if __name__ == "__main__":
    main()
