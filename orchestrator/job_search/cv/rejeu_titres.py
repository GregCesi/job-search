"""Rejeu des titres du CV (EXE-230), lancé à la main :

    python -m orchestrator.job_search.cv.rejeu_titres --depuis AAAA-MM-JJ

Pour chaque candidature envoyée dont le CV a été généré le jour de --depuis ou
après, dans l'ordre de génération, demande au modèle de titre (cv/titre_modele.py)
le titre qu'il aurait écrit, et le met à côté de celui que le CV envoyé affiche.
Les exemples donnés au modèle sont les 20 candidatures envoyées les plus récentes
dont le CV a été généré strictement avant. Chaque appel suit le délai de la
génération (CV_TITRE_DELAI_S comprise) et garde sa durée et sa cause (EXE-236).

Il n'écrit rien dans la base (ouverte en lecture seule) ni dans un CV : il écrit
une page HTML et un fichier JSON sous data/rejeux/, et un run MLflow sous
l'expérience « cv-titre-rejeu ».
"""

from __future__ import annotations

import argparse
import asyncio
import html as html_lib
import json
import re
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

from orchestrator.job_search import paths
from orchestrator.job_search.cv import stockage
from orchestrator.job_search.cv import titre_modele as modele
from orchestrator.job_search.cv.skills import extract_lead_text
from orchestrator.job_search.cv.titre import mots_lieu, nettoyer_titre, titre_affiche
from orchestrator.job_search.cv.titre_generation import lire_envoyees, technos_core
from orchestrator.job_search.matching.profile import load_profile
from orchestrator.job_search.paths import REPO_ROOT
from orchestrator.job_search.tracking.mlflow_tracking import RunTracker

REJEUX_DIR = REPO_ROOT / "data" / "rejeux"
PROFILE_PATH = paths.PROFILE_PATH
EXPERIENCE = "cv-titre-rejeu"
MAX_EXEMPLES = 20
SANS_TITRE = "-"
_FORMAT = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class Candidature:
    offre_id: int
    intitule: str
    entreprise: str | None
    lieu: str | None
    famille: str | None
    technos_core: list[str]
    profil: str | None
    cv_at: str
    reference_fr: str
    reference_en: str | None


@dataclass(frozen=True)
class Ligne:
    offre_id: int
    entreprise: str
    intitule: str
    titre_nettoye: str
    titre_modele_fr: str
    titre_modele_en: str
    base: str
    motif: str | None
    reference_fr: str
    reference_en: str
    duree_s: float
    cause: str


def _date_valide(valeur: str | None) -> bool:
    if not valeur or not _FORMAT.match(valeur):
        return False
    try:
        date.fromisoformat(valeur)
    except ValueError:
        return False
    return True


def _candidature(row) -> Candidature:
    faits = json.loads(row["extracted_facts_json"] or "{}")
    return Candidature(
        offre_id=row["id"],
        intitule=row["title"] or "",
        entreprise=row["company"],
        lieu=row["location"],
        famille=faits.get("domain"),
        technos_core=technos_core(faits),
        profil=extract_lead_text(row["html"]),
        cv_at=row["created_at"],
        reference_fr=titre_affiche(row["html"]) or SANS_TITRE,
        reference_en=titre_affiche(row["en_html"]),
    )


def lire_candidatures(db_path: Path) -> list[Candidature]:
    """Candidatures envoyées (geste « marquer_envoyee » non annulé) qui ont un CV,
    dans l'ordre de génération de leur CV."""
    conn = stockage.ouvrir_lecture(db_path)
    try:
        rows = lire_envoyees(conn)
    finally:
        conn.close()
    return sorted((_candidature(r) for r in rows), key=lambda c: (c.cv_at, c.offre_id))


def exemples_pour(
    candidature: Candidature, toutes: list[Candidature]
) -> list[modele.Exemple]:
    """Les `MAX_EXEMPLES` candidatures les plus récentes dont le CV a été généré
    strictement avant celui de `candidature`, de la plus ancienne à la plus récente."""
    avant = [c for c in toutes if c.cv_at < candidature.cv_at]
    return [
        modele.Exemple(c.intitule, c.reference_fr, c.reference_en)
        for c in avant[-MAX_EXEMPLES:]
    ]


async def _rejouer_une(
    c: Candidature, toutes: list[Candidature], lieux_profil: list[str]
) -> tuple[Ligne, float]:
    nettoye = nettoyer_titre(c.intitule, c.entreprise, c.lieu, lieux_profil)
    demande = modele.construire_demande(
        intitule_nettoye=nettoye,
        entreprise=c.entreprise,
        lieu=c.lieu,
        famille=c.famille,
        technos_core=c.technos_core,
        profil=c.profil,
        exemples=exemples_pour(c, toutes),
    )
    appel = await modele.demander(demande)
    if appel.cause:
        titres = modele.plancher(nettoye, modele.MOTIF_ECHEC)
    else:
        titres = modele.lire_titres(appel.sortie, c.entreprise, nettoye)
    ligne = Ligne(
        offre_id=c.offre_id,
        entreprise=c.entreprise or "",
        intitule=c.intitule,
        titre_nettoye=nettoye,
        titre_modele_fr=titres.titre_fr,
        titre_modele_en=titres.titre_en,
        base=titres.base,
        motif=titres.motif,
        reference_fr=c.reference_fr,
        reference_en=c.reference_en or SANS_TITRE,
        duree_s=round(appel.duree_s, 3),
        cause=appel.cause,
    )
    return ligne, appel.cout_usd


async def _rejouer(
    cibles: list[Candidature], toutes: list[Candidature], lieux_profil: list[str]
) -> tuple[list[Ligne], float]:
    lignes: list[Ligne] = []
    cout_total = 0.0
    for c in cibles:
        ligne, cout = await _rejouer_une(c, toutes, lieux_profil)
        lignes.append(ligne)
        cout_total += cout
    return lignes, cout_total


def _meme(a: str, b: str) -> bool:
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split())


def entete(depuis: str, lignes: list[Ligne], cout: float, duree: float) -> dict:
    return {
        "modele": modele.MODELE,
        "depuis": depuis,
        "nb_rejouees": len(lignes),
        "nb_plancher": sum(1 for x in lignes if x.base == modele.PLANCHER),
        "identiques_fr": sum(
            1 for x in lignes if _meme(x.titre_modele_fr, x.reference_fr)
        ),
        "identiques_en": sum(
            1
            for x in lignes
            if x.reference_en != SANS_TITRE and _meme(x.titre_modele_en, x.reference_en)
        ),
        "cout_usd": round(cout, 6),
        "duree_s": round(duree, 3),
        "nb_delai_depasse": sum(1 for x in lignes if x.cause == modele.CAUSE_DELAI),
        "duree_mediane_s": _mediane([x.duree_s for x in lignes if not x.cause]),
    }


def _mediane(durees: list[float]) -> float | None:
    """Durée médiane des appels qui ont répondu ; `None` si aucun n'a répondu."""
    return round(statistics.median(durees), 3) if durees else None


_COLONNES = [
    ("offre_id", "Offre"),
    ("entreprise", "Entreprise"),
    ("intitule", "Intitulé de l'offre"),
    ("titre_nettoye", "Titre nettoyé"),
    ("titre_modele_fr", "Titre du modèle (FR)"),
    ("titre_modele_en", "Titre du modèle (EN)"),
    ("base", "Base"),
    ("motif", "Motif"),
    ("reference_fr", "Ton titre (FR)"),
    ("reference_en", "Ton titre (EN)"),
    ("duree_s", "Durée (s)"),
    ("cause", "Cause"),
]


def _e(valeur: object) -> str:
    return html_lib.escape("" if valeur is None else str(valeur), quote=False)


def page_html(tete: dict, lignes: list[Ligne]) -> str:
    resume = [
        ("Modèle", tete["modele"]),
        ("Date --depuis", tete["depuis"]),
        ("Candidatures rejouées", tete["nb_rejouees"]),
        ("Lignes à la base « plancher »", tete["nb_plancher"]),
        ("Identiques en français", tete["identiques_fr"]),
        ("Identiques en anglais", tete["identiques_en"]),
        ("Coût total", f"{tete['cout_usd']:.4f} $"),
        ("Durée totale", f"{tete['duree_s']:.1f} s"),
        ("Appels au délai dépassé", tete["nb_delai_depasse"]),
        (
            "Durée médiane des appels qui ont répondu",
            SANS_TITRE if tete["duree_mediane_s"] is None else tete["duree_mediane_s"],
        ),
    ]
    tete_html = "".join(f"<li>{_e(k)} : {_e(v)}</li>" for k, v in resume)
    entetes = "".join(f"<th>{_e(lib)}</th>" for _, lib in _COLONNES)
    corps = "".join(
        "<tr>"
        + "".join(f"<td>{_e(getattr(x, champ))}</td>" for champ, _ in _COLONNES)
        + "</tr>"
        for x in lignes
    )
    return (
        '<!doctype html>\n<html lang="fr"><head><meta charset="utf-8">'
        "<title>Rejeu des titres du CV</title>"
        "<style>body{font-family:sans-serif}table{border-collapse:collapse}"
        "td,th{border:1px solid #ccc;padding:4px 8px;text-align:left}</style>"
        "</head><body><h1>Rejeu des titres du CV</h1>"
        f"<ul>{tete_html}</ul><table><thead><tr>{entetes}</tr></thead>"
        f"<tbody>{corps}</tbody></table></body></html>\n"
    )


def ecrire_rapport(tete: dict, lignes: list[Ligne]) -> tuple[Path, Path]:
    REJEUX_DIR.mkdir(parents=True, exist_ok=True)
    nom = f"rejeu-titres-{tete['depuis']}-{datetime.now():%Y%m%d-%H%M%S}"
    page = REJEUX_DIR / f"{nom}.html"
    donnees = REJEUX_DIR / f"{nom}.json"
    page.write_text(page_html(tete, lignes), encoding="utf-8")
    donnees.write_text(
        json.dumps(
            {"entete": tete, "lignes": [asdict(x) for x in lignes]},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return page, donnees


def _suivre(tete: dict, page: Path) -> None:
    suivi = RunTracker(EXPERIENCE)
    suivi.start(
        {
            "modele": tete["modele"],
            "depuis": tete["depuis"],
            "max_exemples": MAX_EXEMPLES,
        },
        run_name=f"rejeu-titres-{tete['depuis']}",
    )
    suivi.log_metrics(
        {
            k: float(tete[k])
            for k in (
                "nb_rejouees",
                "nb_plancher",
                "identiques_fr",
                "identiques_en",
                "cout_usd",
                "duree_s",
            )
        }
    )
    suivi.log_artifact(page)
    suivi.end()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m orchestrator.job_search.cv.rejeu_titres",
        description="Rejoue le titre du CV de tes candidatures envoyées.",
    )
    parser.add_argument("--depuis", help="date AAAA-MM-JJ")
    args = parser.parse_args(argv)
    if not _date_valide(args.depuis):
        print("--depuis attendu au format AAAA-MM-JJ, par exemple --depuis 2026-11-16.")
        return 2
    depuis: str = args.depuis

    toutes = lire_candidatures(paths.DB_PATH)
    cibles = [c for c in toutes if c.cv_at[:10] >= depuis]
    if not cibles:
        print(f"aucune candidature envoyée depuis {depuis}")
        return 0

    profile, _digest = load_profile(PROFILE_PATH)
    debut = time.monotonic()
    lignes, cout = asyncio.run(_rejouer(cibles, toutes, mots_lieu(profile)))
    tete = entete(depuis, lignes, cout, time.monotonic() - debut)
    page, donnees = ecrire_rapport(tete, lignes)
    _suivre(tete, page)
    print(f"{tete['nb_rejouees']} candidatures rejouées depuis {depuis}.")
    print(f"Page : {page}")
    print(f"Données : {donnees}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
