"""Comparaison offre par offre et agrégats du rejeu (TCK-221, EXE-107).

Fonctions pures, testables sans Ollama ni base : canonicalisation des
technos comme au scoring (architecture.md §4), catégorie recalculée en
Python pur sur le profil courant. Depuis TCK-422, l'importance des technos,
les langues exigées et les sorties mal formées sont comparées aussi, et
chaque offre reçoit ses notes (module `notes`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean

from orchestrator.job_search.matching.profile import Profile
from orchestrator.job_search.reference.notes import (
    ECART_DOMAINE,
    ECART_ECHEC,
    ECART_IMPORTANCE,
    ECART_LANGUES,
    ECART_MAL_FORMEE,
    ECART_RIEN_TROUVE,
    ECART_ROLE,
    ECART_SENIORITE,
    ECART_TECHNO_INVENTEE,
    ECART_TECHNO_MANQUEE,
    NOTES_ECHEC,
    SEUIL_REUSSITE,
    NotesOffre,
    f1,
    part_importance_juste,
)
from orchestrator.job_search.reference.readings import (
    FIELDS,
    FactsPair,
    FieldReading,
    read_field,
)
from orchestrator.job_search.scoring.aliases import (
    AliasTable,
    canonicalize,
    readable_name,
)
from orchestrator.job_search.scoring.attainability import compute_attainability
from orchestrator.job_search.scoring.categorize import Category, categorize
from orchestrator.job_search.scoring.desirability import compute_desirability
from orchestrator.job_search.sources.base import ExtractedFacts

_TRI_CATEGORIES = {Category.parfait, Category.reve}


def canonical_tech_names(facts: ExtractedFacts, table: AliasTable) -> set[str]:
    names = {canonicalize(t.name, table) for t in facts.techs_required}
    names.discard(None)
    return names  # type: ignore[return-value]


def compare_techs(
    extracted: ExtractedFacts, expected: ExtractedFacts, table: AliasTable
) -> tuple[list[str], list[str], list[str]]:
    """Technos trouvées (intersection), manquées (attendues non trouvées) et
    inventées (trouvées non attendues), après canonicalisation (critère 4)."""
    ext = canonical_tech_names(extracted, table)
    exp = canonical_tech_names(expected, table)
    return sorted(ext & exp), sorted(exp - ext), sorted(ext - exp)


def compare_fields(
    extracted: ExtractedFacts, expected: ExtractedFacts
) -> dict[str, bool]:
    """Séniorité, domaine, niveau de rôle : égaux à l'attendu ? (critère 5)."""
    return {
        "seniority": extracted.seniority_required == expected.seniority_required,
        "domain": extracted.domain == expected.domain,
        "role_level": extracted.role_level == expected.role_level,
    }


def language_set(facts: ExtractedFacts) -> set[str]:
    """Languages of an answer, compared without case."""
    return {lang.strip().lower() for lang in facts.langues_requises if lang.strip()}


def compare_langues(
    extracted: ExtractedFacts, expected: ExtractedFacts
) -> tuple[list[str], list[str], list[str]]:
    """Langues trouvées, manquées et inventées, sans tenir compte de la casse
    (TCK-422 : le prompt demande les langues exigées)."""
    ext, exp = language_set(extracted), language_set(expected)
    return sorted(ext & exp), sorted(exp - ext), sorted(ext - exp)


def tech_importances(facts: ExtractedFacts, table: AliasTable) -> dict[str, str]:
    """Nom canonique → importance ; à nom répété, la première écriture gagne."""
    out: dict[str, str] = {}
    for tech in facts.techs_required:
        name = canonicalize(tech.name, table)
        if name is not None and name not in out:
            out[name] = tech.importance
    return out


def compare_importances(
    extracted: ExtractedFacts,
    expected: ExtractedFacts,
    table: AliasTable,
    trouvees: list[str],
) -> list[tuple[str, str, str]]:
    """Parmi les technos trouvées, celles dont l'importance diffère de
    l'attendu : (nom, importance attendue, importance sortie) (TCK-422)."""
    ext, exp = tech_importances(extracted, table), tech_importances(expected, table)
    return [(n, exp[n], ext[n]) for n in trouvees if exp[n] != ext[n]]


def _readable_names(
    extracted: ExtractedFacts, expected: ExtractedFacts, table: AliasTable
) -> dict[str, str]:
    """Matching key → name shown in the reports, the annotation's spelling first
    (TCK-429: the key of an unknown tech is glued and hard to read)."""
    names: dict[str, str] = {}
    for tech in [*expected.techs_required, *extracted.techs_required]:
        key = canonicalize(tech.name, table)
        if key is not None:
            names.setdefault(key, readable_name(tech.name, table))
    return names


def _etiquettes(c: OfferComparison) -> list[str]:
    """Les types d'écart d'une offre comparée, dans un ordre fixe (TCK-422)."""
    if c.extraction_failed:
        return [ECART_ECHEC]
    candidats = [
        (c.mal_formee, ECART_MAL_FORMEE),
        (not c.techs_trouvees and bool(c.techs_manquees), ECART_RIEN_TROUVE),
        (bool(c.techs_trouvees and c.techs_manquees), ECART_TECHNO_MANQUEE),
        (bool(c.techs_inventees), ECART_TECHNO_INVENTEE),
        (bool(c.importances_fausses), ECART_IMPORTANCE),
        (bool(c.langues_manquees or c.langues_inventees), ECART_LANGUES),
        (not c.champs_ok["seniority"], ECART_SENIORITE),
        (not c.champs_ok["domain"], ECART_DOMAINE),
        (not c.champs_ok["role_level"], ECART_ROLE),
    ]
    return [label for present, label in candidats if present]


def _notes(c: OfferComparison) -> NotesOffre:
    n_trouvees = len(c.techs_trouvees)
    n_langues = len(c.langues_trouvees)
    return NotesOffre(
        technos=f1(
            n_trouvees,
            n_trouvees + len(c.techs_inventees),
            n_trouvees + len(c.techs_manquees),
        ),
        importance=part_importance_juste(n_trouvees, len(c.importances_fausses)),
        langues=f1(
            n_langues,
            n_langues + len(c.langues_inventees),
            n_langues + len(c.langues_manquees),
        ),
        seniorite=float(c.champs_ok["seniority"]),
        domaine=float(c.champs_ok["domain"]),
        role=float(c.champs_ok["role_level"]),
    )


def compute_category(
    facts: ExtractedFacts, profile: Profile, table: AliasTable
) -> Category:
    """Catégorie désirabilité × atteignabilité sur le profil courant (critère 6)."""
    d = compute_desirability(facts, profile.search_criteria, profile, table)
    a = compute_attainability(facts, profile, table)
    return categorize(d.score, a.score)


@dataclass
class OfferComparison:
    """Le résultat d'une offre rejouée. `categorie_extrait=None` et tous les
    champs comparés à `False` si l'extraction a échoué — l'attendu, lui,
    reste calculable (indépendant de l'extraction)."""

    offer_id: str
    extraction_failed: bool
    techs_trouvees: list[str] = field(default_factory=list)
    techs_manquees: list[str] = field(default_factory=list)
    techs_inventees: list[str] = field(default_factory=list)
    champs_ok: dict[str, bool] = field(default_factory=dict)
    categorie_extrait: Category | None = None
    categorie_attendu: Category | None = None
    duration_seconds: float = 0.0
    # TCK-422 : importance, langues, sortie mal formée, notes et écarts, et
    # les deux jeux de faits pour le rapport côte à côte.
    importances_fausses: list[tuple[str, str, str]] = field(default_factory=list)
    langues_trouvees: list[str] = field(default_factory=list)
    langues_manquees: list[str] = field(default_factory=list)
    langues_inventees: list[str] = field(default_factory=list)
    mal_formee: bool = False
    notes: NotesOffre = NOTES_ECHEC
    etiquettes: list[str] = field(default_factory=list)
    attendu: ExtractedFacts | None = None
    extrait: ExtractedFacts | None = None
    reponse_brute: str | None = None


def compare_offer(
    offer_id: str,
    extracted: ExtractedFacts | None,
    expected: ExtractedFacts,
    profile: Profile,
    table: AliasTable,
    duration_seconds: float,
    reponse_brute: str | None = None,
) -> OfferComparison:
    categorie_attendu = compute_category(expected, profile, table)
    if extracted is None:
        c = OfferComparison(
            offer_id=offer_id,
            extraction_failed=True,
            techs_manquees=sorted(_readable_names(expected, expected, table).values()),
            champs_ok={"seniority": False, "domain": False, "role_level": False},
            categorie_attendu=categorie_attendu,
            duration_seconds=duration_seconds,
            langues_manquees=sorted(language_set(expected)),
            attendu=expected,
            reponse_brute=reponse_brute,
        )
        c.etiquettes = _etiquettes(c)
        return c
    trouvees, manquees, inventees = compare_techs(extracted, expected, table)
    names = _readable_names(extracted, expected, table)
    l_trouvees, l_manquees, l_inventees = compare_langues(extracted, expected)
    c = OfferComparison(
        offer_id=offer_id,
        extraction_failed=False,
        techs_trouvees=sorted(names[k] for k in trouvees),
        techs_manquees=sorted(names[k] for k in manquees),
        techs_inventees=sorted(names[k] for k in inventees),
        champs_ok=compare_fields(extracted, expected),
        categorie_extrait=compute_category(extracted, profile, table),
        categorie_attendu=categorie_attendu,
        duration_seconds=duration_seconds,
        importances_fausses=[
            (names[k], exp, ext)
            for k, exp, ext in compare_importances(extracted, expected, table, trouvees)
        ],
        langues_trouvees=l_trouvees,
        langues_manquees=l_manquees,
        langues_inventees=l_inventees,
        mal_formee=extracted.parse_failed,
        attendu=expected,
        extrait=extracted,
        reponse_brute=reponse_brute,
    )
    c.notes = _notes(c)
    c.etiquettes = _etiquettes(c)
    return c


@dataclass
class AggregateMetrics:
    n_offres: int
    technos_precision: float
    technos_rappel: float
    seniorite_part_juste: float
    domaine_part_juste: float
    niveau_role_part_juste: float
    extractions_echouees_part: float
    duree_mediane_s: float
    rappel_tri: float
    # TCK-422 : moyennes sur les offres, chacune pesant 1.
    note_moyenne: float = 0.0
    note_technos_moyenne: float = 0.0
    taux_reussite: float = 0.0
    sorties_mal_formees_part: float = 0.0
    technos_f1_moyen: float = 0.0
    importance_moyenne: float = 0.0
    langues_moyenne: float = 0.0
    # TCK-429: pooled F1 over every tech of the run, and how the offers without
    # any expected tech behave (right = nothing extracted either).
    technos_f1_micro: float = 0.0
    n_offres_sans_techno: int = 0
    n_offres_sans_techno_justes: int = 0
    # TCK-430: score of always answering the most frequent true value.
    seniority_baseline: float = 0.0
    domain_baseline: float = 0.0
    role_level_baseline: float = 0.0

    def as_dict(self) -> dict[str, float]:
        return {
            "note_moyenne": self.note_moyenne,
            "note_technos_moyenne": self.note_technos_moyenne,
            "taux_reussite": self.taux_reussite,
            "sorties_mal_formees_part": self.sorties_mal_formees_part,
            "technos_f1_moyen": self.technos_f1_moyen,
            "importance_moyenne": self.importance_moyenne,
            "langues_moyenne": self.langues_moyenne,
            "technos_f1_micro": self.technos_f1_micro,
            "n_offres_sans_techno": self.n_offres_sans_techno,
            "n_offres_sans_techno_justes": self.n_offres_sans_techno_justes,
            "seniority_baseline": self.seniority_baseline,
            "domain_baseline": self.domain_baseline,
            "role_level_baseline": self.role_level_baseline,
            "technos_precision": self.technos_precision,
            "technos_rappel": self.technos_rappel,
            "seniorite_part_juste": self.seniorite_part_juste,
            "domaine_part_juste": self.domaine_part_juste,
            "niveau_role_part_juste": self.niveau_role_part_juste,
            "extractions_echouees_part": self.extractions_echouees_part,
            "duree_mediane_s": self.duree_mediane_s,
            "rappel_tri": self.rappel_tri,
        }


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 1.0


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _moyenne(values: list[float | None]) -> float:
    presentes = [v for v in values if v is not None]
    return mean(presentes) if presentes else 0.0


def _moyennes_par_offre(comparisons: list[OfferComparison]) -> dict[str, float]:
    """Moyennes du run où chaque offre pèse 1 (TCK-422)."""
    notes = [c.notes for c in comparisons]
    globales = [n.note_globale for n in notes]
    return {
        "note_moyenne": _moyenne(globales),
        "note_technos_moyenne": _moyenne([n.note_technos for n in notes]),
        "taux_reussite": _ratio(
            sum(1 for g in globales if g >= SEUIL_REUSSITE), len(globales)
        ),
        "sorties_mal_formees_part": _ratio(
            sum(1 for c in comparisons if c.mal_formee), len(comparisons)
        ),
        "technos_f1_moyen": _moyenne([n.technos for n in notes]),
        "importance_moyenne": _moyenne([n.importance for n in notes]),
        "langues_moyenne": _moyenne([n.langues for n in notes]),
    }


def _pooled_techs(comparisons: list[OfferComparison]) -> dict[str, float]:
    """Precision, recall and F1 with every tech of the run in one pool (micro)."""
    found = sum(len(c.techs_trouvees) for c in comparisons)
    extracted = found + sum(len(c.techs_inventees) for c in comparisons)
    expected = found + sum(len(c.techs_manquees) for c in comparisons)
    return {
        "technos_precision": _ratio(found, extracted),
        "technos_rappel": _ratio(found, expected),
        "technos_f1_micro": f1(found, extracted, expected),
    }


def _offers_without_expected_tech(comparisons: list[OfferComparison]) -> dict[str, int]:
    """How many offers expect no tech, and how many got none (TCK-429)."""
    scores = [
        c.notes.technos
        for c in comparisons
        if not c.techs_trouvees and not c.techs_manquees
    ]
    return {
        "n_offres_sans_techno": len(scores),
        "n_offres_sans_techno_justes": scores.count(1.0),
    }


def field_readings(comparisons: list[OfferComparison]) -> dict[str, FieldReading]:
    """Baseline and answers per true value of each single-value field (TCK-430)."""
    pairs: list[FactsPair] = [
        (c.attendu, c.extrait) for c in comparisons if c.attendu is not None
    ]
    readings = {field: read_field(pairs, field) for field in FIELDS}
    return {field: r for field, r in readings.items() if r is not None}


def _baselines(comparisons: list[OfferComparison]) -> dict[str, float]:
    return {
        f"{field}_baseline": reading.baseline_share
        for field, reading in field_readings(comparisons).items()
    }


def aggregate(comparisons: list[OfferComparison]) -> AggregateMetrics:
    """Précision/rappel technos, part juste par champ, part d'échecs, durée
    médiane (critères 7, 8) et rappel du tri (critère 9) ; notes moyennes par
    offre (TCK-422)."""
    n = len(comparisons)

    cibles = [c for c in comparisons if c.categorie_attendu in _TRI_CATEGORIES]

    return AggregateMetrics(
        n_offres=n,
        seniorite_part_juste=_ratio(
            sum(1 for c in comparisons if c.champs_ok.get("seniority")), n
        ),
        domaine_part_juste=_ratio(
            sum(1 for c in comparisons if c.champs_ok.get("domain")), n
        ),
        niveau_role_part_juste=_ratio(
            sum(1 for c in comparisons if c.champs_ok.get("role_level")), n
        ),
        extractions_echouees_part=_ratio(
            sum(1 for c in comparisons if c.extraction_failed), n
        ),
        duree_mediane_s=_median([c.duration_seconds for c in comparisons]),
        rappel_tri=_ratio(
            sum(1 for c in cibles if c.categorie_extrait in _TRI_CATEGORIES),
            len(cibles),
        ),
        **_pooled_techs(comparisons),
        **_offers_without_expected_tech(comparisons),
        **_moyennes_par_offre(comparisons),
        **_baselines(comparisons),
    )
