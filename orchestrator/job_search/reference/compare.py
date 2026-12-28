"""CLI: is a new prompt better than the reference, or just lucky? (TCK-431).

Usage:
    python -m orchestrator.job_search.reference.compare --jeu <jeu>.json --before <run>.json ... --after <run>.json ...

Does not call the model and writes nothing. Both series are graded with the
current formula, on the same offers.
"""

import argparse
from pathlib import Path

from orchestrator.job_search.matching.profile import load_profile
from orchestrator.job_search.paths import ALIAS_PATH, PROFILE_PATH
from orchestrator.job_search.reference.baseline_html import LABELS, number
from orchestrator.job_search.reference.dataset import JEU_PATH, load_jeu
from orchestrator.job_search.reference.series import load_series
from orchestrator.job_search.reference.spread import (
    OFFER_STEP,
    Gap,
    Series,
    compare,
    moved_offers,
)
from orchestrator.job_search.scoring.aliases import load_alias_table

_VERDICTS = {"better": "progrès", "worse": "recul", "not proven": "non prouvé"}


def _signed(value: float, name: str) -> str:
    return ("+" if value > 0 else "") + number(value, name)


def render_comparison(before: Series, after: Series, gaps: dict[str, Gap]) -> str:
    lines = [
        f"{LABELS[name]:<34}{number(g.before, name):>6} → {number(g.after, name):<6}"
        f" écart {_signed(g.value, name):>6} (hasard du modèle : {number(g.noise, name)},"
        f" fourchette : {_signed(g.interval[0], name)} à {_signed(g.interval[1], name)})"
        f" : {_VERDICTS[g.verdict]}"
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
        load_series(paths, entries, profile=profile, alias_table=table).runs
        for paths in (args.before, args.after)
    )
    print(render_comparison(before, after, compare(before, after)))


if __name__ == "__main__":
    main()
