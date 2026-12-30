"""Rapport HTML du rejeu du jeu de référence (TCK-422).

Une page autonome, sans script ni ressource externe : un bandeau de
chiffres, les notes par champ sur le run, les types d'écart, puis une ligne
par offre avec ses notes, l'attendu et la sortie côte à côte, le texte de
l'offre et la réponse brute du modèle dépliables. Mise en page reprise du
rapport d'évaluation du cours Claude Academy ; les notes sont calculées en
Python contre l'annotation, sans modèle juge.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from html import escape

from orchestrator.job_search.reference.dataset import ReferenceEntry
from orchestrator.job_search.reference.metrics import (
    AggregateMetrics,
    OfferComparison,
    field_readings,
)
from orchestrator.job_search.reference.notes import FORMULA_HISTORY, SEUIL_REUSSITE
from orchestrator.job_search.reference.provenance import Provenance
from orchestrator.job_search.reference.readings import FieldReading
from orchestrator.job_search.sources.base import ExtractedFacts

FIELD_LABELS = {
    "technos": "Technos (F1)",
    "importance": "Importance des technos trouvées",
    "langues": "Langues exigées (F1)",
    "seniorite": "Séniorité",
    "domaine": "Domaine",
    "role": "Niveau de rôle",
}

# Score field → field of the extracted facts, for the single-value fields.
_SINGLE_VALUE = {"seniorite": "seniority", "domaine": "domain", "role": "role_level"}

CSS = """
:root { --bg:#f4f5f7; --card:#fff; --ink:#1d2430; --muted:#6b7380; --line:#e3e6ea;
  --head:#2b2f36; --ok:#1f9d55; --ok-bg:#e3f5ea; --mid:#b8740b; --mid-bg:#fcf1dc;
  --bad:#cc3434; --bad-bg:#fbe3e3; --err:#7a7f87; --err-bg:#eceef1 }
* { box-sizing:border-box }
body { margin:0; background:var(--bg); color:var(--ink);
  font:14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Helvetica, sans-serif }
main { padding:36px 28px 60px }
h1 { font-size:28px; margin:0 0 4px } h2 { font-size:18px; margin:28px 0 12px }
.sub { color:var(--muted); margin-bottom:22px }
.top { display:grid; grid-template-columns:repeat(6, 1fr) 2fr; gap:14px }
.stat { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:16px 18px }
.stat .l { color:var(--muted); font-size:13px; margin-bottom:6px }
.stat .v { font-size:26px; font-weight:700 } .stat .v small { font-size:15px; color:var(--muted) }
.bars { display:flex; gap:5px; align-items:flex-end; height:64px }
.bar { flex:1; height:100%; display:flex; flex-direction:column; justify-content:flex-end;
  align-items:center; position:relative; padding-bottom:16px }
.fill { width:100%; border-radius:4px 4px 1px 1px; min-height:2px }
.fill.ok { background:var(--ok) } .fill.mid { background:var(--mid) } .fill.bad { background:var(--bad) }
.bn, .bl { font-size:11px; color:var(--muted) } .bl { position:absolute; bottom:0 }
.wrap { background:var(--card); border:1px solid var(--line); border-radius:12px; overflow:hidden }
table { border-collapse:collapse; width:100% }
th { background:var(--head); color:#fff; text-align:left; font-weight:600; padding:10px 12px }
td { padding:10px 12px; border-top:1px solid var(--line); vertical-align:top; overflow-wrap:anywhere }
.offres > tbody > tr:nth-child(even) { background:#fafbfc }
.champs td { padding:3px 6px; border:0; font-size:13px } .champs .k { color:var(--muted); white-space:nowrap }
.badge { display:inline-block; min-width:42px; padding:4px 8px; border-radius:6px;
  font-weight:700; text-align:center }
.badge.ok, .chip.ok { color:var(--ok); background:var(--ok-bg) }
.badge.mid, .chip.mid { color:var(--mid); background:var(--mid-bg) }
.badge.bad, .chip.bad { color:var(--bad); background:var(--bad-bg) }
.badge.err, .chip.err { color:var(--err); background:var(--err-bg) }
.chip { display:inline-block; margin:0 4px 4px 0; padding:1px 7px; border-radius:10px; font-size:12px }
.warn { color:var(--mid); font-weight:600 }
.answers { width:auto; margin:8px 0 4px } .answers td, .answers th { padding:4px 10px; text-align:right }
.answers td:first-child, .answers th:first-child { text-align:left }
.ko { color:var(--bad); font-weight:600 }
.small { color:var(--muted); font-size:12px }
details { margin-top:8px } summary { cursor:pointer; color:var(--muted); font-size:12px }
pre { margin:6px 0 0; background:#f1f3f5; border:1px solid var(--line); border-radius:6px;
  padding:10px; white-space:pre-wrap; font:12px/1.5 ui-monospace, Menlo, monospace;
  max-height:320px; overflow:auto }
"""


def _classe(note: float) -> str:
    if note >= SEUIL_REUSSITE:
        return "ok"
    return "mid" if note >= 4 else "bad"


def _pct(x: float) -> str:
    return f"{x:.0%}"


def stat(label: str, valeur: str) -> str:
    return f'<div class="stat"><div class="l">{label}</div><div class="v">{valeur}</div></div>'


def _histogramme(comparisons: list[OfferComparison]) -> str:
    compte = Counter(round(c.notes.note_globale) for c in comparisons)
    haut = max(compte.values(), default=1)
    barres = []
    for note in range(11):
        n = compte.get(note, 0)
        barres.append(
            f'<div class="bar"><span class="bn">{n or ""}</span>'
            f'<div class="fill {_classe(note)}" style="height:{100 * n // haut}%"></div>'
            f'<span class="bl">{note}</span></div>'
        )
    return (
        '<div class="stat"><div class="l">Répartition des notes globales</div>'
        f'<div class="bars">{"".join(barres)}</div></div>'
    )


def _bandeau(agg: AggregateMetrics, comparisons: list[OfferComparison]) -> str:
    echecs = sum(1 for c in comparisons if c.extraction_failed)
    mal_formees = sum(1 for c in comparisons if c.mal_formee)
    return (
        '<div class="top">'
        + stat("Offres rejouées", str(agg.n_offres))
        + stat("Note moyenne", f"{agg.note_moyenne:.2f} <small>/ 10</small>")
        + stat("Note technos", f"{agg.note_technos_moyenne:.2f} <small>/ 10</small>")
        + stat(f"Réussite (≥ {SEUIL_REUSSITE:g})", _pct(agg.taux_reussite))
        + stat("Extractions échouées", str(echecs))
        + stat("Sorties mal formées", str(mal_formees))
        + _histogramme(comparisons)
        + "</div>"
    )


def moment(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M UTC")


def _code_cell(p: Provenance) -> str:
    commit = f"commit {escape(p.commit)}" if p.commit else "commit inconnu"
    if p.uncommitted is None:
        return f'{commit}. <span class="warn">Impossible de savoir si tout était commité.</span>'
    if not p.uncommitted:
        return f"{commit}, tout était commité"
    files = "".join(f"<div>{escape(f)}</div>" for f in p.uncommitted)
    return (
        f'{commit}. <span class="warn">Attention : du code n\'était pas commité, ce '
        "commit ne suffit pas à retrouver la note.</span>"
        f'<details><summary>Fichiers concernés</summary><div class="small">{files}</div>'
        "</details>"
    )


def _format_cell(p: Provenance) -> str:
    if p.output_format is None:
        return "demandé dans le prompt, sans rien imposer"
    schema = escape(json.dumps(p.output_format, ensure_ascii=False, indent=2))
    return (
        "imposé à Ollama par un schéma JSON"
        f"<details><summary>Schéma envoyé</summary><pre>{schema}</pre></details>"
    )


def provenance_section(p: Provenance | None) -> str:
    """What produced the score, to compare two reports (TCK-430)."""
    if p is None:
        return ""
    rows = [
        ("Modèle", f"{escape(p.model)}, réponses du {moment(p.answered_at)}"),
        (
            "Prompt",
            f"{escape(p.extraction_version)} "
            '<span class="small">(modèle | empreinte du prompt | version du schéma)'
            "</span><details><summary>Texte exact du prompt</summary>"
            f"<pre>{escape(p.prompt)}</pre></details>",
        ),
        ("Format de la réponse", _format_cell(p)),
        ("Jeu", f"empreinte {escape(p.jeu_fingerprint)}"),
        (
            "Formule de note",
            f"<b>v{p.formula_version}</b>, calculée le {moment(p.graded_at)}. "
            f"{escape(FORMULA_HISTORY[p.formula_version])}",
        ),
        ("Alias des technos", f"empreinte {escape(p.alias_fingerprint)}"),
        ("Code", _code_cell(p)),
    ]
    body = "".join(
        f"<tr><td>{label}</td><td>{value}</td></tr>" for label, value in rows
    )
    return (
        "<h2>Ce qui a produit cette note</h2>"
        f'<div class="wrap"><table><tbody>{body}</tbody></table></div>'
    )


def _moyennes_par_champ(comparisons: list[OfferComparison]) -> dict[str, str]:
    out = {}
    for champ in FIELD_LABELS:
        vals = [c.notes.par_champ()[champ] for c in comparisons]
        presentes = [v for v in vals if v is not None]
        out[champ] = _pct(sum(presentes) / len(presentes)) if presentes else "—"
    return out


def _baseline_cells(reading: FieldReading | None) -> str:
    """The score of a program that never reads the offer, and how many more or
    fewer offers the model gets right (TCK-430)."""
    if reading is None:
        return '<td class="small">sans objet</td><td class="small">sans objet</td>'
    gap = reading.n_right - reading.n_baseline_right
    plural = "s" if abs(gap) > 1 else ""
    if gap > 0:
        verdict = f"{gap} offre{plural} de mieux"
    elif gap < 0:
        verdict = f'<span class="ko">{-gap} offre{plural} de moins</span>'
    else:
        verdict = "pareil"
    return (
        f"<td>{_pct(reading.baseline_share)} "
        f'<span class="small">toujours « {escape(reading.baseline_value)} »</span></td>'
        f"<td>{verdict}</td>"
    )


def _answers_table(label: str, reading: FieldReading) -> str:
    """One row per true value, one column per answer of the model (TCK-430)."""
    given = {a for row in reading.answers.values() for a in row}
    columns: list[str | None] = [v for v in reading.answers if v in given]
    columns += sorted(a for a in given if a is not None and a not in columns)
    if None in given:
        columns.append(None)
    head = "".join(
        f"<th>{escape(c) if c else 'extraction échouée'}</th>" for c in columns
    )
    rows = ""
    for value, answers in reading.answers.items():
        cells = "".join(
            f"<td>{f'<b>{n}</b>' if c == value else n or ''}</td>"
            for c, n in ((c, answers.get(c, 0)) for c in columns)
        )
        rows += (
            f"<tr><td>{escape(value)}</td>{cells}<td>{reading.n_recognised(value)} "
            f"sur {reading.n_expected(value)}</td></tr>"
        )
    return (
        f"<details><summary>{label} : ce que le modèle a répondu pour chaque vraie "
        f'valeur</summary><table class="answers"><tr><th>Vraie valeur</th>{head}'
        f"<th>Reconnues</th></tr>{rows}</table>"
        '<p class="small">Une ligne par vraie valeur, une colonne par réponse du '
        "modèle. En gras, les bonnes réponses.</p></details>"
    )


def _par_champ(agg: AggregateMetrics, comparisons: list[OfferComparison]) -> str:
    moyennes = _moyennes_par_champ(comparisons)
    readings = field_readings(comparisons)
    lignes = "".join(
        f"<tr><td>{FIELD_LABELS[k]}</td><td>{v}</td>"
        f"{_baseline_cells(readings.get(_SINGLE_VALUE.get(k, '')))}</tr>"
        for k, v in moyennes.items()
    )
    tables = "".join(
        _answers_table(FIELD_LABELS[k], readings[f])
        for k, f in _SINGLE_VALUE.items()
        if f in readings
    )
    secondaires = (
        f"Rappel du tri (catégorie, indicateur "
        f"secondaire) : {_pct(agg.rappel_tri)}. Durée médiane : "
        f"{agg.duree_mediane_s:.1f} s par offre."
    )
    return (
        "<h2>Notes par champ</h2>"
        '<div class="wrap"><table><thead><tr><th>Champ</th>'
        "<th>Moyenne sur les offres</th>"
        "<th>En répondant toujours la valeur la plus fréquente</th>"
        "<th>Le modèle fait</th></tr></thead>"
        f"<tbody>{lignes}</tbody></table></div>"
        f"{tables}"
        f'<p class="small">{secondaires}</p>'
    )


def _decimal(x: float) -> str:
    return "0" if x == 0 else "1" if x == 1 else f"{x:.2f}".replace(".", ",")


def _tech_score(agg: AggregateMetrics) -> str:
    """The tech score with precision and recall next to it (TCK-429)."""
    right, total = agg.n_offres_sans_techno_justes, agg.n_offres_sans_techno
    rows = [
        (
            "<b>F1 par offre, puis moyenne (macro)</b>",
            f"<b>{_pct(agg.technos_f1_moyen)}</b>",
            "Le score retenu : chaque offre compte autant, petite ou grosse.",
        ),
        (
            "Toutes les technos ensemble (micro)",
            f"{_pct(agg.technos_f1_micro)}",
            f"Précision {_pct(agg.technos_precision)} : part des technos sorties "
            f"qui sont justes. Rappel {_pct(agg.technos_rappel)} : part des technos "
            "attendues qui sont trouvées. Une grosse offre pèse plus.",
        ),
        (
            "Offres sans techno attendue",
            f"{right} juste{'s' if right > 1 else ''} sur {total}",
            "Juste : le modèle n'a rien sorti non plus. Sinon il a inventé, ou "
            "l'extraction a échoué.",
        ),
    ]
    body = "".join(
        f"<tr><td>{label}</td><td>{value}</td><td>{note}</td></tr>"
        for label, value, note in rows
    )
    return (
        "<h2>Technos : le score, la précision et le rappel</h2>"
        '<div class="wrap"><table><thead><tr><th>Mesure</th><th>Valeur</th>'
        f"<th>Ce qu'elle dit</th></tr></thead><tbody>{body}</tbody></table></div>"
    )


def _ecarts(comparisons: list[OfferComparison]) -> str:
    compte = Counter(e for c in comparisons for e in c.etiquettes)
    if not compte:
        return "<h2>Types d'écart</h2><p>Aucun écart.</p>"
    lignes = "".join(
        f"<tr><td>{escape(e)}</td><td>{n}</td></tr>" for e, n in compte.most_common()
    )
    return (
        "<h2>Types d'écart</h2>"
        '<div class="wrap"><table><thead><tr><th>Écart</th>'
        "<th>Offres concernées</th></tr></thead>"
        f"<tbody>{lignes}</tbody></table></div>"
    )


def _valeurs(facts: ExtractedFacts | None) -> dict[str, str]:
    if facts is None:
        return {"seniority": "—", "domain": "—", "role_level": "—", "langues": "—"}
    return {
        "seniority": facts.seniority_required.value,
        "domain": facts.domain,
        "role_level": facts.role_level.value,
        "langues": ", ".join(facts.langues_requises) or "aucune",
    }


def _champs(c: OfferComparison) -> str:
    att, ext = _valeurs(c.attendu), _valeurs(c.extrait)
    justes = dict(c.champs_ok)
    justes["langues"] = not (c.langues_manquees or c.langues_inventees)
    libelles = {
        "seniority": "Séniorité",
        "domain": "Domaine",
        "role_level": "Rôle",
        "langues": "Langues",
    }
    lignes = "".join(
        f'<tr><td class="k">{lib}</td><td>{escape(att[k])}</td>'
        f'<td class="{"" if justes[k] else "ko"}">{escape(ext[k])}</td></tr>'
        for k, lib in libelles.items()
    )
    return (
        '<table class="champs"><tr><td></td><td class="k">attendu</td>'
        f'<td class="k">sortie</td></tr>{lignes}</table>'
    )


def _chips(noms: list[str], classe: str, suffixe: str = "") -> str:
    return "".join(
        f'<span class="chip {classe}">{escape(n)}{suffixe}</span>' for n in noms
    )


def _tech_detail(c: OfferComparison) -> str:
    """Counts behind the F1 of one offer, to check it by hand (TCK-429)."""
    if c.extraction_failed:
        return ""
    found, missed = len(c.techs_trouvees), len(c.techs_manquees)
    invented = len(c.techs_inventees)
    score = f"F1 = {_decimal(c.notes.technos)}"
    if not found and not missed:
        out = f"{invented} inventée{'s' if invented > 1 else ''}" if invented else ""
        text = f"aucune techno attendue, {out or 'aucune sortie'} · {score}"
    else:
        precision = f"{found}/{found + invented}" if found + invented else "sans objet"
        text = f"précision {precision} · rappel {found}/{found + missed} · {score}"
        if found:
            right = found - len(c.importances_fausses)
            text += f" · importance {right}/{found}"
    return f'<div class="small">{text}</div>'


def _technos(c: OfferComparison) -> str:
    importances = "".join(
        f'<div class="small">{escape(n)} : attendu {a}, sorti {s}</div>'
        for n, a, s in c.importances_fausses
    )
    return (
        _tech_detail(c)
        + _chips(c.techs_trouvees, "ok")
        + _chips(c.techs_manquees, "bad", " · manquée")
        + _chips(c.techs_inventees, "mid", " · inventée")
        + importances
    )


def _notes(c: OfferComparison) -> str:
    if c.extraction_failed:
        return '<span class="badge err">0</span>'
    g, t = c.notes.note_globale, c.notes.note_technos
    return (
        f'<span class="badge {_classe(g)}">{g:.1f}</span>'
        f'<div class="small">technos <span class="badge {_classe(t)}">{t:.1f}</span></div>'
    )


def _offre(c: OfferComparison, entry: ReferenceEntry | None) -> str:
    titre = escape(entry.title) if entry else ""
    cat_ext = c.categorie_extrait.value if c.categorie_extrait else "—"
    cat_att = c.categorie_attendu.value if c.categorie_attendu else "—"
    return (
        f"<b>{escape(c.offer_id)}</b> · {titre}"
        f"<div>{_chips(c.etiquettes, 'err')}</div>"
        f'<div class="small">catégorie : sortie {cat_ext}, attendue {cat_att}</div>'
    )


def _details(c: OfferComparison, entry: ReferenceEntry | None) -> str:
    texte = escape(entry.text) if entry else ""
    brute = escape(c.reponse_brute) if c.reponse_brute else "non disponible"
    return (
        f"<details><summary>Texte de l'offre</summary><pre>{texte}</pre></details>"
        f"<details><summary>Réponse brute du modèle</summary><pre>{brute}</pre></details>"
    )


def _lignes(
    comparisons: list[OfferComparison], entries: dict[str, ReferenceEntry]
) -> str:
    ordre = sorted(comparisons, key=lambda c: (c.notes.note_globale, c.offer_id))
    rangs = []
    for c in ordre:
        entry = entries.get(c.offer_id)
        rangs.append(
            f"<tr><td>{_offre(c, entry)}{_details(c, entry)}</td>"
            f"<td>{_notes(c)}</td><td>{_champs(c)}</td><td>{_technos(c)}</td></tr>"
        )
    return (
        "<h2>Offres, de la plus basse note à la plus haute</h2>"
        '<div class="wrap"><table class="offres"><thead><tr>'
        '<th style="width:30%">Offre</th><th style="width:9%">Note</th>'
        '<th style="width:28%">Champs</th><th>Technos</th></tr></thead>'
        f"<tbody>{''.join(rangs)}</tbody></table></div>"
    )


_METHODE = (
    "Chaque champ demandé par le prompt reçoit une note entre 0 et 1, calculée "
    "dans l'offre contre l'annotation : F1 pour les technos et les langues, part "
    "juste pour l'importance des technos trouvées (sans objet si aucune), 1 ou 0 "
    "pour la séniorité, le domaine et le niveau de rôle. Note technos = moyenne du "
    "F1 et de l'importance ; note globale = moyenne des six champs à poids égaux, "
    "sur 10. Une extraction échouée vaut 0. Chaque offre pèse 1 dans les moyennes, "
    "quel que soit son nombre de technos."
)


def render_html(
    model: str,
    jeu_fp: str,
    aggregates: AggregateMetrics,
    comparisons: list[OfferComparison],
    entries: dict[str, ReferenceEntry],
    *,
    now: datetime | None = None,
    provenance: Provenance | None = None,
) -> str:
    quand = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    titre = f"Rejeu du jeu de référence — {escape(model)}"
    return (
        '<!DOCTYPE html>\n<html lang="fr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{titre} — {aggregates.note_moyenne:.2f}/10</title>"
        f"<style>{CSS}</style></head><body><main>"
        f"<h1>{titre}</h1>"
        f'<div class="sub">{quand} · empreinte du jeu {escape(jeu_fp)}</div>'
        + _bandeau(aggregates, comparisons)
        + provenance_section(provenance)
        + _par_champ(aggregates, comparisons)
        + _tech_score(aggregates)
        + _ecarts(comparisons)
        + _lignes(comparisons, entries)
        + f'<p class="small">{_METHODE}</p>'
        + "</main></body></html>\n"
    )
