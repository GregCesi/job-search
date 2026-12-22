"""The answers of a run, in a file next to its report (TCK-430).

The model takes twenty minutes to answer, the score takes a second. Keeping the
answers lets an old run be graded again with a newer formula, without calling
the model (`regrade`).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from orchestrator.job_search.reference.metrics import OfferComparison
from orchestrator.job_search.reference.provenance import Provenance
from orchestrator.job_search.sources.base import ExtractedFacts


@dataclass(frozen=True)
class Answer:
    """`facts` is `None` when the extraction failed."""

    facts: ExtractedFacts | None
    raw_response: str | None
    duration_seconds: float


def save_run(
    path: Path, provenance: Provenance, comparisons: list[OfferComparison]
) -> Path:
    payload = {
        "provenance": asdict(provenance),
        "answers": {
            c.offer_id: {
                "facts": c.extrait.model_dump(mode="json") if c.extrait else None,
                "raw_response": c.reponse_brute,
                "duration_seconds": round(c.duration_seconds, 3),
            }
            for c in comparisons
        },
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


def load_run(path: Path) -> tuple[Provenance, dict[str, Answer]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    answers = {
        offer_id: Answer(
            facts=ExtractedFacts.model_validate(a["facts"]) if a["facts"] else None,
            raw_response=a["raw_response"],
            duration_seconds=a["duration_seconds"],
        )
        for offer_id, a in payload["answers"].items()
    }
    return Provenance(**payload["provenance"]), answers
