"""HTML page of what changed between two series of runs (TCK-416).

Made to be read after each change of the prompt or of the call: the score, what
improves and what gets worse per field, then the offers whose usual answer
changed, with the annotation next to the answers before and after. Same look as
the other reports of the reference dataset.
"""

from __future__ import annotations

from collections import Counter
from html import escape

from orchestrator.job_search.reference.baseline_html import LABELS, number
from orchestrator.job_search.reference.changes import (
    ABSENT,
    BETTER,
    LANGUAGES,
    NEUTRAL,
    PRESENT,
    REFUSED,
    TECHS,
    WORSE,
    Change,
    OfferChanges,
    count_effects,
)
from orchestrator.job_search.reference.dataset import ReferenceEntry
from orchestrator.job_search.reference.report_html import (
    CSS,
    provenance_section,
    stat,
)
from orchestrator.job_search.reference.series import LoadedSeries
from orchestrator.job_search.reference.spread import OVERALL, Gap

VERDICTS = {"better": "progrès", "worse": "recul", "not proven": "non prouvé"}

_FIELD_NAMES = {
    TECHS: "Techno",
    LANGUAGES: "Langue",
    "seniority": "Séniorité",
    "domain": "Domaine",
    "role_level": "Niveau de rôle",
}
_ANSWER_NAMES = {REFUSED: "réponse refusée", ABSENT: "absente", PRESENT: "présente"}
_EFFECTS = {
    BETTER: ("ok", "mieux"),
    WORSE: ("bad", "moins bien"),
    NEUTRAL: ("err", "toujours faux"),
}
# Score → the field whose changes explain it.
_EXPLAINED_BY = {
    "technos_f1_moyen": TECHS,
    "langues_moyenne": LANGUAGES,
    "seniorite_part_juste": "seniority",
    "domaine_part_juste": "domain",
    "niveau_role_part_juste": "role_level",
}

_CSS = """
main { max-width:1180px; margin:0 auto }
.top.wide { grid-template-columns:repeat(auto-fit, minmax(210px, 1fr)) }
.num { white-space:nowrap; font-variant-numeric:tabular-nums }
.offer { background:var(--card); border:1px solid var(--line); border-radius:12px;
  padding:16px 18px; margin:0 0 14px }
.offer h3 { font-size:16px; margin:0 0 2px } .offer .num { font-size:15px }
.offer table { margin-top:10px; font-size:14px }
.offer th { background:none; color:var(--muted); padding:4px 10px 4px 0; font-size:13px }
.offer td { padding:7px 10px 7px 0 }
.fold { margin:0 0 14px } .fold > summary { font-size:14px; margin-bottom:10px }
.up { color:var(--ok); font-weight:600 } .down { color:var(--bad); font-weight:600 }
"""


def _signed(value: float, name: str = OVERALL) -> str:
    text = ("+" if value > 0 else "") + number(value, name)
    tone = "up" if value > 0 else "down" if value < 0 else ""
    return f'<span class="{tone}">{text}</span>'


def _answer(value: str) -> str:
    return escape(_ANSWER_NAMES.get(value, value))


def _votes(votes: Counter[str]) -> str:
    total = votes.total()
    return "<br>".join(
        f"{_answer(value)} <span class='small'>{n}/{total}</span>"
        for value, n in sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))
    )


def _change_row(change: Change) -> str:
    tone, label = _EFFECTS[change.effect]
    item = f" <b>{escape(change.item)}</b>" if change.item else ""
    return (
        f"<tr><td>{_FIELD_NAMES[change.field]}{item}</td>"
        f"<td>{_answer(change.expected)}</td>"
        f"<td>{_votes(change.before)}</td><td>{_votes(change.after)}</td>"
        f'<td><span class="chip {tone}">{label}</span></td></tr>'
    )


def _raw(label: str, series: LoadedSeries, offer_id: str) -> str:
    raw = series.runs[0][offer_id].reponse_brute or "non disponible"
    return f"<details><summary>{label}</summary><pre>{escape(raw)}</pre></details>"


def _table(changes: list[Change]) -> str:
    return (
        '<table><thead><tr><th style="width:24%">Champ</th>'
        '<th style="width:16%">Annotation</th><th style="width:21%">Avant</th>'
        '<th style="width:21%">Après</th><th>Effet</th></tr></thead><tbody>'
        + "".join(_change_row(c) for c in changes)
        + "</tbody></table>"
    )


def _changes(offer: OfferChanges) -> str:
    """The firm changes, then the ones luck can explain, folded."""
    firm = [c for c in offer.changes if not c.may_be_luck]
    luck = [c for c in offer.changes if c.may_be_luck]
    if not firm:
        return _table(luck)
    if not luck:
        return _table(firm)
    return (
        _table(firm)
        + f"<details><summary>Changements que le hasard peut expliquer : {len(luck)}"
        f"</summary>{_table(luck)}</details>"
    )


def _offer(
    offer: OfferChanges,
    entry: ReferenceEntry,
    before: LoadedSeries,
    after: LoadedSeries,
) -> str:
    return (
        f'<section class="offer"><h3>{escape(offer.offer_id)} · {escape(entry.title)}</h3>'
        f'<div class="num">{number(offer.score_before, OVERALL)} → '
        f"{number(offer.score_after, OVERALL)} ({_signed(offer.gap)})</div>"
        + _changes(offer)
        + f"<details><summary>Texte de l'offre</summary><pre>{escape(entry.text)}</pre></details>"
        + _raw("Réponse brute avant (premier run)", before, offer.offer_id)
        + _raw("Réponse brute après (premier run)", after, offer.offer_id)
        + "</section>"
    )


def _group(title: str, cards: list[str]) -> str:
    return f"<h2>{title} : {len(cards)}</h2>{''.join(cards)}" if cards else ""


def _offers(
    offers: list[OfferChanges],
    entries: dict[str, ReferenceEntry],
    before: LoadedSeries,
    after: LoadedSeries,
) -> str:
    changed = [o for o in offers if o.changes]
    firm = [o for o in changed if any(not c.may_be_luck for c in o.changes)]

    def cards(selected: list[OfferChanges]) -> list[str]:
        ordered = sorted(selected, key=lambda o: (-abs(o.gap), int(o.offer_id)))
        return [_offer(o, entries[o.offer_id], before, after) for o in ordered]

    luck = cards([o for o in changed if o not in firm])
    same = len(offers) - len(changed)
    return (
        _group("Offres dont la note monte", cards([o for o in firm if o.gap > 1e-9]))
        + _group(
            "Offres dont la note baisse", cards([o for o in firm if o.gap < -1e-9])
        )
        + _group(
            "Offres dont la réponse change sans bouger la note",
            cards([o for o in firm if abs(o.gap) <= 1e-9]),
        )
        + (
            "<h2>Le reste</h2><details class='fold'><summary>Offres dont tous les "
            f"changements peuvent être le hasard : {len(luck)}</summary>"
            f"{''.join(luck)}</details>"
            if luck
            else ""
        )
        + f'<p class="small">{same} offres sur {len(offers)} gardent la même réponse '
        "habituelle et ne sont pas affichées. Leur note peut bouger un peu d'un run "
        "à l'autre.</p>"
    )


def _header(
    offers: list[OfferChanges],
    gap: Gap,
    readable: tuple[int, Gap] | None,
    before: LoadedSeries,
    after: LoadedSeries,
) -> str:
    def total(series: LoadedSeries) -> int:
        return len(series.runs) * len(offers)

    refused_before = sum(o.refused_before for o in offers)
    refused_after = sum(o.refused_after for o in offers)
    already_readable = (
        stat(
            f"Note des {readable[0]} offres jamais refusées",
            f"{number(readable[1].before, OVERALL)} → "
            f"{number(readable[1].after, OVERALL)} <small>/ 10, "
            f"{VERDICTS[readable[1].verdict]}</small>",
        )
        if readable
        else ""
    )
    return (
        '<div class="top wide">'
        + stat(
            "Note globale",
            f"{number(gap.before, OVERALL)} → {number(gap.after, OVERALL)}"
            " <small>/ 10</small>",
        )
        + stat("Verdict sur l'écart", VERDICTS[gap.verdict])
        + already_readable
        + stat(
            "Réponses refusées",
            f"{refused_before} <small>sur {total(before)}</small> → "
            f"{refused_after} <small>sur {total(after)}</small>",
        )
        + stat(
            "Offres dont la réponse change",
            f"{sum(1 for o in offers if o.changes)} <small>sur {len(offers)}</small>",
        )
        + "</div>"
    )


def _fields(gaps: dict[str, Gap], offers: list[OfferChanges]) -> str:
    counts = count_effects(offers)
    rows = ""
    for name, gap in gaps.items():
        source = _EXPLAINED_BY.get(name)
        cells = "".join(
            f'<td class="num">{counts[source][effect] if source else ""}</td>'
            for effect in (BETTER, WORSE, NEUTRAL)
        )
        rows += (
            f'<tr><td>{LABELS[name]}</td><td class="num">{number(gap.before, name)} → '
            f'{number(gap.after, name)}</td><td class="num">{_signed(gap.value, name)}</td>'
            f"<td>{VERDICTS[gap.verdict]}</td>{cells}</tr>"
        )
    return (
        "<h2>Par champ</h2>"
        '<div class="wrap"><table><thead><tr><th>Champ</th><th>Avant → après</th>'
        "<th>Écart</th><th>Verdict</th><th>Réponses mieux</th><th>Moins bien</th>"
        f"<th>Toujours fausses</th></tr></thead><tbody>{rows}</tbody></table></div>"
        '<p class="small">Verdict : un progrès ou un recul dépasse le hasard du modèle, '
        "et sa fourchette ne contient pas zéro. Les trois dernières colonnes comptent "
        "les changements listés plus bas ; pour les technos et les langues, chaque "
        "techno et chaque langue compte pour un.</p>"
    )


_HOW_TO_READ = (
    '<p class="small">Chaque série compte plusieurs runs. « senior 4/5 » veut dire que '
    "quatre runs sur cinq ont répondu senior. Une ligne apparaît quand la réponse la "
    "plus fréquente change. Un changement peut être le hasard quand trop peu de runs "
    "ont changé d'avis : passer de 0 à 4 runs sur 5 compte, de 1 à 4 non. Une techno trouvée avec la mauvaise "
    "importance vaut mieux qu'une techno manquée, et moins qu'une techno juste.</p>"
)


def render_changes(
    before: LoadedSeries,
    after: LoadedSeries,
    gaps: dict[str, Gap],
    offers: list[OfferChanges],
    entries: dict[str, ReferenceEntry],
    readable: tuple[int, Gap] | None = None,
) -> str:
    """`readable`: how many offers were never refused, and their gap; `None` when
    no offer was refused."""
    title = f"Ce qui change dans les réponses de {escape(after.provenance.model)}"
    return (
        '<!DOCTYPE html>\n<html lang="fr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{CSS}{_CSS}</style></head><body><main>"
        f"<h1>{title}</h1>"
        f'<div class="sub">{len(offers)} offres. Avant : {len(before.runs)} runs, '
        f"{escape(before.provenance.extraction_version)}. Après : {len(after.runs)} runs, "
        f"{escape(after.provenance.extraction_version)}.</div>"
        + _header(offers, gaps[OVERALL], readable, before, after)
        + _fields(gaps, offers)
        + "<h2>Offre par offre</h2>"
        + _HOW_TO_READ
        + _offers(offers, entries, before, after)
        + provenance_section(after.provenance)
        + "</main></body></html>\n"
    )
