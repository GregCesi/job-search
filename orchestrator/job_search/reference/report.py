"""Rendu texte du rapport d'un rejeu — agrégats + détail par offre (critère 11,
TCK-221, EXE-107)."""

from __future__ import annotations

from orchestrator.job_search.reference.metrics import (
    AggregateMetrics,
    OfferComparison,
    field_readings,
)
from orchestrator.job_search.reference.notes import FORMULA_HISTORY
from orchestrator.job_search.reference.provenance import Provenance


def _provenance_lines(p: Provenance | None) -> list[str]:
    if p is None:
        return []
    return [
        f"Réponses du modèle : {p.answered_at}, note calculée : {p.graded_at}",
        f"Version d'extraction (modèle, prompt, schéma) : {p.extraction_version}",
        f"Formule de note : v{p.formula_version}. {FORMULA_HISTORY[p.formula_version]}",
        f"Empreinte des alias : {p.alias_fingerprint}",
        f"Code : commit {p.commit or 'inconnu'}, {p.code_state}",
    ]


def render_report(
    model: str,
    jeu_fp: str,
    aggregates: AggregateMetrics,
    comparisons: list[OfferComparison],
    provenance: Provenance | None = None,
) -> str:
    always = {
        field: f" (en répondant toujours « {r.baseline_value} » : {r.baseline_share:.2%})"
        for field, r in field_readings(comparisons).items()
    }
    lines = [
        f"# Rejeu du jeu de référence — {model}",
        f"Empreinte du jeu : {jeu_fp}",
        f"Offres rejouées : {aggregates.n_offres}",
        *_provenance_lines(provenance),
        "",
        "## Agrégats",
        f"- F1 technos par offre (macro) : {aggregates.technos_f1_moyen:.2%}",
        f"- F1 technos toutes ensemble (micro) : {aggregates.technos_f1_micro:.2%}",
        f"- Précision technos : {aggregates.technos_precision:.2%}",
        f"- Rappel technos : {aggregates.technos_rappel:.2%}",
        f"- Séniorité juste : {aggregates.seniorite_part_juste:.2%}"
        f"{always.get('seniority', '')}",
        f"- Domaine juste : {aggregates.domaine_part_juste:.2%}"
        f"{always.get('domain', '')}",
        f"- Niveau de rôle juste : {aggregates.niveau_role_part_juste:.2%}"
        f"{always.get('role_level', '')}",
        f"- Extractions échouées : {aggregates.extractions_echouees_part:.2%}",
        f"- Durée médiane : {aggregates.duree_mediane_s:.2f}s",
        f"- Rappel du tri : {aggregates.rappel_tri:.2%}",
        "",
        "## Détail par offre",
    ]
    for c in comparisons:
        if c.extraction_failed:
            lines.append(f"- {c.offer_id} : extraction échouée")
            continue
        extrait = c.categorie_extrait.value if c.categorie_extrait else "-"
        attendu = c.categorie_attendu.value if c.categorie_attendu else "-"
        lines.append(
            f"- {c.offer_id} : trouvées={c.techs_trouvees} "
            f"manquées={c.techs_manquees} inventées={c.techs_inventees} | "
            f"séniorité={'ok' if c.champs_ok['seniority'] else 'faux'} "
            f"domaine={'ok' if c.champs_ok['domain'] else 'faux'} "
            f"niveau_role={'ok' if c.champs_ok['role_level'] else 'faux'} | "
            f"catégorie extrait={extrait} attendu={attendu}"
        )
    return "\n".join(lines) + "\n"
