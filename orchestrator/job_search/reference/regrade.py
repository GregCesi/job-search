"""CLI: grade the answers of an old run again, without calling the model (TCK-430).

Usage:
    python -m orchestrator.job_search.reference.regrade --run <file>.json --jeu <jeu>.json

Uses the current formula, aliases and dataset. Writes a new report and leaves the
old one, the run file and MLflow untouched.
"""

import argparse
from dataclasses import replace
from pathlib import Path

from orchestrator.job_search.matching.profile import Profile, load_profile
from orchestrator.job_search.paths import ALIAS_PATH, PROFILE_PATH
from orchestrator.job_search.reference.dataset import (
    JEU_PATH,
    ReferenceEntry,
    jeu_fingerprint,
    load_jeu,
)
from orchestrator.job_search.reference.metrics import aggregate, compare_offer
from orchestrator.job_search.reference.provenance import current_provenance
from orchestrator.job_search.reference.replay import REPORTS_DIR, write_reports
from orchestrator.job_search.reference.run_file import load_run
from orchestrator.job_search.scoring.aliases import AliasTable, load_alias_table


def regrade(
    run_path: Path,
    entries: dict[str, ReferenceEntry],
    *,
    profile: Profile,
    alias_table: AliasTable,
    reports_dir: Path = REPORTS_DIR,
) -> tuple[Path, float, list[str]]:
    """Path of the HTML report, average score, and the offers left out because
    they are not (or no longer) both answered and annotated."""
    old, answers = load_run(run_path)
    annotated = {k: e for k, e in entries.items() if e.relu}
    comparisons = [
        compare_offer(
            offer_id,
            answers[offer_id].facts,
            entry.attendu,
            profile,
            alias_table,
            answers[offer_id].duration_seconds,
            reponse_brute=answers[offer_id].raw_response,
        )
        for offer_id, entry in annotated.items()
        if offer_id in answers
    ]
    # The answers keep their origin; only what grades them is of today.
    today = current_provenance(old.model, jeu_fingerprint(entries), alias_table)
    provenance = replace(
        today,
        extraction_version=old.extraction_version,
        prompt=old.prompt,
        output_format=old.output_format,
        answered_at=old.answered_at,
    )
    aggregates = aggregate(comparisons)
    _, html_path = write_reports(
        reports_dir, "regrade", provenance, aggregates, comparisons, annotated
    )
    left_out = sorted(set(annotated) ^ set(answers), key=int)
    return html_path, aggregates.note_moyenne, left_out


def main() -> None:
    parser = argparse.ArgumentParser(description="Grade an old run again")
    parser.add_argument("--run", required=True)
    parser.add_argument("--jeu", default=str(JEU_PATH))
    parser.add_argument("--profile", default=str(PROFILE_PATH))
    args = parser.parse_args()

    profile, _ = load_profile(args.profile)
    html_path, score, left_out = regrade(
        Path(args.run),
        load_jeu(Path(args.jeu)),
        profile=profile,
        alias_table=load_alias_table(ALIAS_PATH),
    )
    print(f"[reference] note moyenne : {score:.2f} / 10")
    if left_out:
        print(f"[reference] offres laissées de côté : {', '.join(left_out)}")
    print(f"[reference] rapport HTML → {html_path}")


if __name__ == "__main__":
    main()
