"""HTML report of a reference score with its margin of luck (TCK-431).

Reads repeated runs of one configuration: the average score, how far it moves
from one run to the next, the interval over the choice of offers, and the gap
from which a change of prompt counts. Same look as the report of a single run.
"""

from __future__ import annotations

from html import escape

from orchestrator.job_search.reference.dataset import ReferenceEntry
from orchestrator.job_search.reference.report_html import (
    CSS,
    FIELD_LABELS,
    moment,
    provenance_section,
    stat,
)
from orchestrator.job_search.reference.series import LoadedSeries
from orchestrator.job_search.reference.spread import OVERALL, Spread, offer_scores

LABELS = {
    "note_moyenne": "Note globale (sur 10)",
    "technos_f1_moyen": "Technos (F1 par offre)",
    "technos_f1_micro": "Technos (toutes ensemble)",
    "importance_moyenne": "Importance des technos trouvées",
    "langues_moyenne": "Langues exigées (F1)",
    "seniorite_part_juste": "Séniorité",
    "domaine_part_juste": "Domaine",
    "niveau_role_part_juste": "Niveau de rôle",
}

_CSS = """
.top.four { grid-template-columns:repeat(4, 1fr) }
.rule { background:var(--card); border:1px solid var(--line); border-radius:12px;
  padding:14px 18px; margin:0 0 10px }
.num { white-space:nowrap; font-variant-numeric:tabular-nums }
.strip { display:block; width:100%; min-width:260px; height:26px }
.strip .axis { stroke:#e3e6ea; stroke-width:1 }
.strip .band { stroke:#b7d3f6; stroke-width:8; stroke-linecap:round }
.strip .run { fill:#2a78d6; stroke:#fff; stroke-width:1 }
.legend { display:flex; gap:20px; margin:0 0 8px; color:var(--muted); font-size:13px }
.legend i { display:inline-block; vertical-align:middle; margin-right:6px }
.legend .b { width:26px; height:8px; border-radius:4px; background:#b7d3f6 }
.legend .r { width:9px; height:9px; border-radius:50%; background:#2a78d6 }
"""


def number(value: float, name: str) -> str:
    """Two decimals out of 10, one for a percentage, with a French comma."""
    digits = 2 if name == OVERALL else 1
    return f"{value:.{digits}f}".replace(".", ",")


def _unit(name: str) -> str:
    return "" if name == OVERALL else " %"


def _range(low: float, high: float, name: str) -> str:
    return f"{number(low, name)} à {number(high, name)}{_unit(name)}"


def _duration(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest:02d} s"


def _strip(name: str, s: Spread) -> str:
    """The interval as a band, one dot per run, on the full scale of the score."""
    top = 10 if name == OVERALL else 100

    def x(value: float) -> str:
        return f"{2 + 96 * value / top:.2f}%"

    low, high = s.interval
    dots = "".join(
        f'<circle class="run" cx="{x(v)}" cy="13" r="4.5">'
        f"<title>Run {i} : {number(v, name)}{_unit(name)}</title></circle>"
        for i, v in enumerate(s.per_run, 1)
    )
    return (
        f'<svg class="strip" role="img" aria-label="{escape(LABELS[name])}">'
        '<line class="axis" x1="2%" x2="98%" y1="13" y2="13"/>'
        f'<line class="band" x1="{x(low)}" x2="{x(high)}" y1="13" y2="13">'
        f"<title>Fourchette : {_range(low, high, name)}</title></line>{dots}</svg>"
    )


def _header(series: LoadedSeries, spreads: dict[str, Spread]) -> str:
    overall = spreads[OVERALL]
    scores = offer_scores(series.runs).values()
    stable = sum(1 for s in scores if max(s) - min(s) < 1e-9)
    average = sum(series.durations) / len(series.durations)
    return (
        '<div class="top four">'
        + stat(
            "Note de référence",
            f"{number(overall.average, OVERALL)} <small>/ 10</small>",
        )
        + stat(
            f"Sur {len(series.runs)} runs identiques",
            _range(min(overall.per_run), max(overall.per_run), OVERALL),
        )
        + stat(
            "Offres dont la note ne bouge pas",
            f"{stable} <small>sur {len(scores)}</small>",
        )
        + stat("Durée moyenne d'un run", _duration(average))
        + "</div>"
    )


def _how_to_read(spreads: dict[str, Spread], n_runs: int) -> str:
    noise = number(spreads[OVERALL].noise, OVERALL)
    return (
        "<h2>À partir de quel écart un nouveau prompt est un progrès</h2>"
        f'<div class="rule"><b>1. L\'écart dépasse {noise} point.</b> En dessous, le '
        "hasard du modèle suffit à l'expliquer : deux séries de "
        f"{n_runs} runs du même prompt peuvent s'écarter d'autant.</div>"
        '<div class="rule"><b>2. La fourchette de l\'écart ne contient pas zéro.</b> '
        "Elle se calcule sur les mêmes offres avant et après. Si elle contient zéro, le gain vient peut-être de "
        "quelques offres seulement.</div>"
        '<p class="small">Il faut les deux. La commande <code>compare</code> les '
        "vérifie et recalcule l'écart minimal avec les runs du nouveau prompt. Le "
        "verdict se lit sur la note globale : sur huit scores regardés à la fois, un "
        "champ peut dépasser son écart par chance.</p>"
        f'<p class="small">Le nouveau prompt se lance lui aussi {n_runs} fois. Un run '
        f"seul contre un run seul ne prouve rien : sans rien changer, la note a varié "
        f"de {number(_width(spreads[OVERALL].per_run), OVERALL)} point ici.</p>"
    )


def _width(values: list[float]) -> float:
    return max(values) - min(values)


def _fields(spreads: dict[str, Spread]) -> str:
    rows = "".join(
        f"<tr><td>{LABELS[name]}</td>"
        f'<td class="num"><b>{number(s.average, name)}{_unit(name)}</b></td>'
        f'<td class="num">{_range(min(s.per_run), max(s.per_run), name)}</td>'
        f'<td class="num">{number(s.noise, name)} point{"s" if round(s.noise, 1) >= 2 else ""}</td>'
        f'<td class="num">{_range(*s.interval, name)}</td>'
        f'<td style="width:34%">{_strip(name, s)}</td></tr>'
        for name, s in spreads.items()
    )
    return (
        "<h2>Par champ : la moyenne, le hasard du modèle, le hasard des offres</h2>"
        '<div class="legend"><span><i class="r"></i>un run</span>'
        '<span><i class="b"></i>fourchette à 95 %</span></div>'
        '<div class="wrap"><table><thead><tr><th>Champ</th><th>Moyenne</th>'
        "<th>Du plus bas au plus haut run</th><th>Écart minimal à dépasser</th>"
        "<th>Fourchette à 95 %</th><th>Échelle complète, de 0 au maximum</th></tr>"
        f"</thead><tbody>{rows}</tbody></table></div>"
        '<p class="small">Écart minimal : ce que le hasard du modèle peut mettre entre '
        "deux moyennes de séries. Fourchette : ce que la note aurait pu être avec "
        "d'autres offres du même genre, par 1 000 tirages. Elle ne sert pas à comparer "
        "deux prompts : pour ça, c'est la fourchette de l'écart qui compte.</p>"
    )


def _changing_fields(series: LoadedSeries, offer_id: str) -> str:
    notes = [run[offer_id].notes.par_champ() for run in series.runs]
    return ", ".join(
        label for key, label in FIELD_LABELS.items() if len({n[key] for n in notes}) > 1
    )


def _offers(series: LoadedSeries, entries: dict[str, ReferenceEntry]) -> str:
    moving = sorted(
        ((i, s) for i, s in offer_scores(series.runs).items() if _width(s) > 1e-9),
        key=lambda item: -_width(item[1]),
    )
    rows = "".join(
        f"<tr><td><b>{escape(i)}</b> · {escape(entries[i].title)}</td>"
        f'<td class="num">{" · ".join(number(s, OVERALL) for s in scores)}</td>'
        f'<td class="num">{number(_width(scores), OVERALL)}</td>'
        f"<td>{_changing_fields(series, i)}</td></tr>"
        for i, scores in moving
    )
    return (
        "<h2>Offres dont la note bouge sans rien changer</h2>"
        '<div class="wrap"><table><thead><tr><th>Offre</th><th>Note à chaque run</th>'
        "<th>Écart</th><th>Ce qui bouge</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
    )


def _always_failed(series: LoadedSeries, entries: dict[str, ReferenceEntry]) -> str:
    failed = [
        i for i in series.runs[0] if all(r[i].extraction_failed for r in series.runs)
    ]
    if not failed:
        return ""
    names = "".join(
        f"<li><b>{escape(i)}</b> · {escape(entries[i].title)}</li>" for i in failed
    )
    return f"<h2>Extraction échouée à tous les runs, note 0</h2><ul>{names}</ul>"


def _runs(series: LoadedSeries, spreads: dict[str, Spread]) -> str:
    rows = "".join(
        f"<tr><td>{i}</td><td>{moment(at)}</td>"
        f'<td class="num">{number(score, OVERALL)}</td>'
        f'<td class="num">{_duration(seconds)}</td>'
        f'<td class="small">{escape(path.name)}</td></tr>'
        for i, (at, score, seconds, path) in enumerate(
            zip(
                series.answered_at,
                spreads[OVERALL].per_run,
                series.durations,
                series.paths,
            ),
            1,
        )
    )
    return (
        "<h2>Les runs</h2>"
        '<div class="wrap"><table><thead><tr><th>Run</th><th>Lancé le</th><th>Note</th>'
        "<th>Durée</th><th>Réponses du modèle</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
    )


def render_baseline(
    series: LoadedSeries,
    spreads: dict[str, Spread],
    entries: dict[str, ReferenceEntry],
) -> str:
    title = f"Référence de départ : {escape(series.provenance.model)}"
    n_runs, n_offers = len(series.runs), len(series.runs[0])
    return (
        '<!DOCTYPE html>\n<html lang="fr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{CSS}{_CSS}</style></head><body><main>"
        f"<h1>{title}</h1>"
        f'<div class="sub">{n_offers} offres, {n_runs} runs sans rien changer</div>'
        + _header(series, spreads)
        + _how_to_read(spreads, n_runs)
        + _fields(spreads)
        + _offers(series, entries)
        + _always_failed(series, entries)
        + _runs(series, spreads)
        + provenance_section(series.provenance)
        + "</main></body></html>\n"
    )
