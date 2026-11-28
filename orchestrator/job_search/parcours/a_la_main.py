"""Mes verdicts à la main sur les offres que la machine n'a pas pu lire (EXE-228).

Python pur. Quand la dernière lecture d'une offre est « non vérifiable », je dis
moi-même « ouverte » ou « fermée ». Mon verdict ne s'écrit ni dans le parcours ni
dans les expirations : il se superpose à leur lecture, tant qu'il est en vigueur.

- « ouverte » tient le nombre de jours de `profiles/a_postuler.yaml` (section
  `parcours`, `verdict_a_la_main_jours`) ; une lecture réussie de la machine,
  ouverte ou fermée, faite après mon geste, le remplace.
- « fermée » tient jusqu'à ma remise de l'offre dans sa file ou jusqu'à mon
  « ouverte » ; aucune lecture de la machine ne l'efface.

Mon verdict n'est ni un tri ni une étape de candidature : il ne passe pas par le
module d'états et ne le change pas.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from orchestrator.job_search.parcours.lecture import INCONNUE, MAIL
from orchestrator.job_search.parcours.ouverture import FERMEE, OUVERTE, fermeture

CONSTATE_PAR_MOI = "constaté par moi"
VERDICTS = (OUVERTE, FERMEE)

A_POSTULER = "À postuler"
A_ETUDIER = "À étudier"
CANDIDATURE = "candidature"


@dataclass(frozen=True)
class Verdict:
    verdict: str
    pose_le: str


def horloge() -> datetime:
    """L'heure de mon geste et de la lecture de mes verdicts."""
    return datetime.now(timezone.utc)


def charger_jours(chemin: str | Path) -> int:
    """Les jours que tient mon « ouverte » ; 0 si le fichier ne les donne pas."""
    try:
        data = yaml.safe_load(Path(chemin).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return 0
    return int((data.get("parcours") or {}).get("verdict_a_la_main_jours") or 0)


def _plus_recente(a: str | None, b: str) -> bool:
    if not a:
        return False
    try:
        return datetime.fromisoformat(a) > datetime.fromisoformat(b)
    except ValueError:
        return False


def en_vigueur(
    v: Verdict,
    ouverture: str | None,
    verifiee_le: str | None,
    remise_le: str | None,
    jours: int,
    maintenant: datetime,
) -> bool:
    """Mon verdict tient-il encore, au vu de la dernière lecture de la machine
    (son ouverture et sa date de vérification) et de ma remise ?"""
    if v.verdict == FERMEE:
        return remise_le is None or not _plus_recente(remise_le, v.pose_le)
    if ouverture in VERDICTS and _plus_recente(verifiee_le, v.pose_le):
        return False
    return maintenant - datetime.fromisoformat(v.pose_le) < timedelta(days=jours)


def fermeture_constatee() -> dict:
    """Le signe de fermeture de mon « fermée »."""
    return fermeture(CONSTATE_PAR_MOI, None)


def adresse_a_ouvrir(
    fin_forme: str | None, fin_adresse: str | None, maillons: list[dict]
) -> str | None:
    """La page de fin quand elle est connue, sinon la dernière adresse que la
    machine a essayée ; une fin « mail » n'en a pas."""
    if fin_forme == MAIL:
        return None
    if fin_forme != INCONNUE and fin_adresse:
        return fin_adresse
    adresses = [m.get("adresse") for m in maillons if m.get("adresse")]
    return adresses[-1] if adresses else None
