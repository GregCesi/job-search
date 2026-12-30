"""What produced the score of a run (TCK-430).

Two scores compare only if we know what changed between them. A run records
the model, the exact prompt, the dataset, the formula, the tech aliases and the
code. The commit alone can lie: the reference run of 21 December 2026 was
recorded under a commit that did not contain the formula it used, because the
code was committed an hour later. Hence the list of uncommitted files.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from orchestrator.job_search.paths import REPO_ROOT
from orchestrator.job_search.reference.notes import FORMULA_VERSION
from orchestrator.job_search.scoring.aliases import AliasTable, table_fingerprint
from orchestrator.job_search.scoring.extractor import (
    answer_format,
    extraction_version,
    prompt_text,
)

# Folders whose content can change a score. A modified document elsewhere in the
# repository must not raise the warning.
CODE_FOLDERS = ("orchestrator", "profiles")


@dataclass(frozen=True)
class Provenance:
    """`uncommitted` is `None` when git could not answer. `answered_at` is when
    the model replied, `graded_at` when the score was computed: they differ when
    an old run is graded again with a newer formula. `output_format` is the JSON
    schema imposed on the answer; `None` for the runs before TCK-416, where only
    the prompt asked for JSON."""

    model: str
    extraction_version: str
    prompt: str
    jeu_fingerprint: str
    formula_version: int
    alias_fingerprint: str
    commit: str | None
    uncommitted: list[str] | None
    answered_at: str
    graded_at: str
    output_format: dict | None = None

    @property
    def code_state(self) -> str:
        if self.uncommitted is None:
            return "unknown"
        return "uncommitted changes" if self.uncommitted else "clean"

    def as_params(self) -> dict[str, str | int]:
        """What MLflow records next to the metrics, to filter and compare runs."""
        return {
            "model": self.model,
            "extraction_version": self.extraction_version,
            "jeu_empreinte": self.jeu_fingerprint,
            "formula_version": self.formula_version,
            "alias_fingerprint": self.alias_fingerprint,
            "commit": self.commit or "unknown",
            "code_state": self.code_state,
        }


def _git(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout


def code_version(root: Path = REPO_ROOT) -> tuple[str | None, list[str] | None]:
    """Current commit, and the files of `CODE_FOLDERS` it does not contain."""
    commit = _git(root, "rev-parse", "--short=7", "HEAD")
    status = _git(root, "status", "--porcelain", "--", *CODE_FOLDERS)
    return (
        commit.strip() if commit else None,
        None if status is None else [line[3:] for line in status.splitlines()],
    )


def current_provenance(
    model: str, jeu_fingerprint: str, table: AliasTable
) -> Provenance:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    commit, uncommitted = code_version()
    return Provenance(
        model=model,
        extraction_version=extraction_version(model),
        prompt=prompt_text(),
        jeu_fingerprint=jeu_fingerprint,
        formula_version=FORMULA_VERSION,
        alias_fingerprint=table_fingerprint(table),
        commit=commit,
        uncommitted=uncommitted,
        answered_at=now,
        graded_at=now,
        output_format=answer_format(),
    )
