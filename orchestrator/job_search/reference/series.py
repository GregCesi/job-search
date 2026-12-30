"""Loads repeated runs of one configuration and grades them today (TCK-431).

The runs of a series must share the model, the prompt and the schema: averaging
two prompts would measure nothing. They are graded with the current formula,
aliases and dataset, so that two series always compare under the same rules.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from orchestrator.job_search.matching.profile import Profile
from orchestrator.job_search.reference.dataset import ReferenceEntry, jeu_fingerprint
from orchestrator.job_search.reference.metrics import compare_offer
from orchestrator.job_search.reference.provenance import (
    Provenance,
    current_provenance,
)
from orchestrator.job_search.reference.run_file import load_run
from orchestrator.job_search.reference.spread import Series
from orchestrator.job_search.scoring.aliases import AliasTable


@dataclass(frozen=True)
class LoadedSeries:
    """`durations` holds the seconds spent on the model, per run."""

    paths: list[Path]
    provenance: Provenance
    answered_at: list[str]
    durations: list[float]
    runs: Series


def load_series(
    paths: list[Path],
    entries: dict[str, ReferenceEntry],
    *,
    profile: Profile,
    alias_table: AliasTable,
) -> LoadedSeries:
    loaded = [load_run(path) for path in paths]
    versions = {origin.extraction_version for origin, _ in loaded}
    if len(versions) > 1:
        raise ValueError(f"these runs mix configurations: {sorted(versions)}")
    annotated = {k: e for k, e in entries.items() if e.relu}
    runs: Series = []
    for path, (_, answers) in zip(paths, loaded):
        if set(answers) != set(annotated):
            raise ValueError(f"{path.name} does not cover the offers of the dataset")
        runs.append(
            {
                offer_id: compare_offer(
                    offer_id,
                    answers[offer_id].facts,
                    entry.attendu,
                    profile,
                    alias_table,
                    answers[offer_id].duration_seconds,
                    reponse_brute=answers[offer_id].raw_response,
                )
                for offer_id, entry in annotated.items()
            }
        )
    origin = loaded[0][0]
    # The answers keep their origin; only what grades them is of today.
    today = current_provenance(origin.model, jeu_fingerprint(entries), alias_table)
    return LoadedSeries(
        paths=paths,
        provenance=replace(
            today,
            extraction_version=origin.extraction_version,
            prompt=origin.prompt,
            output_format=origin.output_format,
            answered_at=origin.answered_at,
        ),
        answered_at=[o.answered_at for o, _ in loaded],
        durations=[sum(a.duration_seconds for a in ans.values()) for _, ans in loaded],
        runs=runs,
    )
