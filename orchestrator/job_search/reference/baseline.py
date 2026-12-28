"""CLI: reference score of repeated runs, with its margin of luck (TCK-431).

Usage:
    python -m orchestrator.job_search.reference.baseline --jeu <jeu>.json --runs <run>.json <run>.json ...

Does not call the model. Writes one HTML report and leaves the runs untouched.
"""

import argparse
from datetime import datetime, timezone
from pathlib import Path

from orchestrator.job_search.matching.profile import Profile, load_profile
from orchestrator.job_search.paths import ALIAS_PATH, PROFILE_PATH
from orchestrator.job_search.reference.baseline_html import render_baseline
from orchestrator.job_search.reference.dataset import (
    JEU_PATH,
    ReferenceEntry,
    load_jeu,
)
from orchestrator.job_search.reference.replay import REPORTS_DIR
from orchestrator.job_search.reference.series import load_series
from orchestrator.job_search.reference.spread import OVERALL, Spread, measure
from orchestrator.job_search.scoring.aliases import AliasTable, load_alias_table


def write_baseline(
    paths: list[Path],
    entries: dict[str, ReferenceEntry],
    *,
    profile: Profile,
    alias_table: AliasTable,
    reports_dir: Path = REPORTS_DIR,
) -> tuple[Path, dict[str, Spread]]:
    series = load_series(paths, entries, profile=profile, alias_table=alias_table)
    spreads = measure(series.runs)
    reports_dir.mkdir(parents=True, exist_ok=True)
    model = series.provenance.model.replace(":", "-").replace("/", "-")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = reports_dir / f"baseline_{model}_{stamp}.html"
    path.write_text(render_baseline(series, spreads, entries), encoding="utf-8")
    return path, spreads


def main() -> None:
    parser = argparse.ArgumentParser(description="Reference score of repeated runs")
    parser.add_argument("--runs", required=True, nargs="+", type=Path)
    parser.add_argument("--jeu", default=str(JEU_PATH))
    parser.add_argument("--profile", default=str(PROFILE_PATH))
    args = parser.parse_args()

    profile, _ = load_profile(args.profile)
    path, spreads = write_baseline(
        args.runs,
        load_jeu(Path(args.jeu)),
        profile=profile,
        alias_table=load_alias_table(ALIAS_PATH),
    )
    overall = spreads[OVERALL]
    print(f"[reference] note de référence : {overall.average:.2f} / 10")
    print(f"[reference] écart minimal à dépasser : {overall.noise:.2f}")
    print(f"[reference] rapport HTML → {path}")


if __name__ == "__main__":
    main()
