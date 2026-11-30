"""Modèle de titre du CV (EXE-230, EXE-236) : un appel à Haiku par titre demandé.

Il part de la génération d'un CV (cv/titre_generation.py, appelé par run_cv) et de
la commande de rejeu lancée à la main (cv/rejeu_titres.py) : jamais d'un changement
de titre, d'une correction, d'un changement de profil, de la version anglaise, d'un
rescore ni d'un démarrage de l'API. Un appel par titre, sans outil, sortie
json_schema, délai de 120 secondes réglable par CV_TITRE_DELAI_S, jamais relancé.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

MODELE = "haiku"
TIMEOUT_S = 120
DELAI_ENV = "CV_TITRE_DELAI_S"
CAUSE_DELAI = "délai dépassé"
LONGUEUR_MAX = 70
BASES = ("offre", "profil")
PLANCHER = "plancher"

MOTIF_VIDE = "titre vide"
MOTIF_TROP_LONG = "titre trop long"
MOTIF_LIGNES = "titre sur plusieurs lignes"
MOTIF_ENTREPRISE = "nom de l'entreprise dans le titre"
MOTIF_ILLISIBLE = "réponse illisible"
MOTIF_ECHEC = "appel en échec"

# cwd fixe et vide, hors du dépôt, comme les autres appels par claude-agent-sdk.
TITRE_CWD = Path.home() / ".cache" / "job-search" / "cv_titre_cwd"

_TOOLS: list[str] = []
_FORBIDDEN_TOOLS = ["Bash", "Write", "Edit", "NotebookEdit", "WebSearch", "WebFetch"]

SCHEMA = {
    "type": "object",
    "properties": {
        "titre_fr": {"type": "string"},
        "titre_en": {"type": "string"},
        "base": {"type": "string", "enum": list(BASES)},
    },
    "required": ["titre_fr", "titre_en", "base"],
    "additionalProperties": False,
}

# Consigne de la fiche EXE-230 (H4), mot pour mot.
CONSIGNE = (
    "Tu écris le titre du CV d'un candidat pour une offre d'emploi, une fois en "
    "français et une fois en anglais. Pose-toi cette question : si ce candidat "
    "occupait ce poste, quel titre mettrait-il sur son CV, au vu de son profil ? "
    "Pars de l'intitulé du poste. Quand il décrit un métier que le candidat exerce, "
    "garde-le en entier, spécialité comprise : 'Ingénieur QA – Automatisation des "
    "tests' reste tel quel. Retire seulement ce qui ne décrit pas le métier : ville, "
    "région, secteur d'activité, nom d'entreprise, de cabinet ou d'équipe, niveau "
    "d'études, date, slogan, marque de genre, type de contrat. Garde 'Junior' quand "
    "l'intitulé le porte. Corrige un mot mal orthographié. Quand l'intitulé nomme un "
    "métier que le candidat n'exerce pas, par exemple data scientist, analyste ou "
    "chef de projet, ou qu'il n'en nomme aucun, écris à la place le titre du "
    "candidat le plus proche du poste et garde le sujet du poste s'il en a un : "
    "'Data Scientist - GenAI' devient un titre d'ingénieur en IA générative. Une "
    "techno n'entre dans le titre que si elle est dans l'intitulé ou dans les "
    "technos principales de l'offre. Les exemples sont les titres que le candidat a "
    "réellement envoyés : suis leur façon d'écrire. Un nom de métier anglais "
    "d'usage courant peut rester en anglais dans le titre français. base vaut "
    "'offre' si tu as gardé le métier de l'intitulé, 'profil' si tu l'as remplacé."
)


@dataclass(frozen=True)
class Exemple:
    intitule: str
    titre_fr: str
    titre_en: str | None


@dataclass(frozen=True)
class Appel:
    """Un appel au modèle : sa sortie, son coût, sa durée, et sa cause d'échec
    (« délai dépassé », « erreur : » suivi du message, ou vide s'il a répondu)."""

    sortie: object
    cout_usd: float
    duree_s: float
    cause: str


@dataclass(frozen=True)
class Titres:
    titre_fr: str
    titre_en: str
    base: str
    motif: str | None


def construire_demande(
    *,
    intitule_nettoye: str,
    entreprise: str | None,
    lieu: str | None,
    famille: str | None,
    technos_core: list[str],
    profil: str | None,
    exemples: list[Exemple],
) -> str:
    lignes = [
        CONSIGNE,
        "",
        "Offre à traiter",
        f"Intitulé du poste : {intitule_nettoye}",
        f"Entreprise : {entreprise or '-'}",
        f"Lieu de l'offre : {lieu or '-'}",
        f"Famille de poste : {famille or '-'}",
        f"Technos principales : {', '.join(technos_core) or '-'}",
        "",
        "Profil du candidat (paragraphe de profil de son CV) :",
        profil or "-",
        "",
        "Exemples : titres que le candidat a réellement envoyés, du plus ancien au "
        "plus récent.",
    ]
    if not exemples:
        lignes.append("(aucun)")
    for ex in exemples:
        lignes.append(f"- Intitulé de l'offre : {ex.intitule}")
        lignes.append(f"  Titre du CV français : {ex.titre_fr}")
        if ex.titre_en:
            lignes.append(f"  Titre du CV anglais : {ex.titre_en}")
    return "\n".join(lignes) + "\n"


def delai() -> float:
    """Délai d'un appel, en secondes : CV_TITRE_DELAI_S si elle est posée, lue à
    chaque appel, sinon TIMEOUT_S."""
    valeur = os.environ.get(DELAI_ENV, "").strip()
    return float(valeur) if valeur else float(TIMEOUT_S)


async def appeler(demande: str) -> tuple[object, float]:
    """(sortie du modèle, coût en dollars). Lève si l'appel échoue, rend une erreur
    ou ne répond pas dans le délai : l'appelant n'en refait aucun."""
    TITRE_CWD.mkdir(parents=True, exist_ok=True)
    options = ClaudeAgentOptions(
        tools=_TOOLS,
        allowed_tools=_TOOLS,
        disallowed_tools=_FORBIDDEN_TOOLS,
        output_format={"type": "json_schema", "schema": SCHEMA},
        model=MODELE,
        setting_sources=[],
        cwd=str(TITRE_CWD),
        max_turns=3,
    )
    result: ResultMessage | None = None

    async def _consume() -> None:
        nonlocal result
        async for msg in query(prompt=demande, options=options):
            if isinstance(msg, ResultMessage):
                result = msg

    await asyncio.wait_for(_consume(), timeout=delai())
    if result is None:
        raise RuntimeError("aucun ResultMessage reçu du SDK")
    if result.is_error:
        detail = f" : {result.result[:300]}" if result.result else ""
        raise RuntimeError(f"SDK en erreur ({result.subtype}){detail}")
    sortie = result.structured_output
    if sortie is None and result.result:
        try:
            sortie = json.loads(result.result)
        except ValueError:
            sortie = None
    return sortie, float(result.total_cost_usd or 0.0)


async def demander(demande: str) -> Appel:
    """Un appel, jamais relancé, mesuré : un échec ne lève pas, il rend sa cause."""
    debut = time.monotonic()
    try:
        sortie, cout = await appeler(demande)
    except TimeoutError:
        return Appel(None, 0.0, time.monotonic() - debut, CAUSE_DELAI)
    except Exception as exc:  # noqa: BLE001 — l'échec est une donnée
        message = str(exc) or type(exc).__name__
        return Appel(None, 0.0, time.monotonic() - debut, f"erreur : {message}")
    return Appel(sortie, cout, time.monotonic() - debut, "")


def plancher(titre_nettoye: str, motif: str) -> Titres:
    return Titres(titre_nettoye, titre_nettoye, PLANCHER, motif)


def _motif_refus(fr: str, en: str, entreprise: str | None) -> str | None:
    if not fr or not en:
        return MOTIF_VIDE
    if any("\n" in t or "\r" in t for t in (fr, en)):
        return MOTIF_LIGNES
    if len(fr) > LONGUEUR_MAX or len(en) > LONGUEUR_MAX:
        return MOTIF_TROP_LONG
    nom = (entreprise or "").strip().casefold()
    if len(nom) >= 3 and (nom in fr.casefold() or nom in en.casefold()):
        return MOTIF_ENTREPRISE
    return None


def lire_titres(sortie: object, entreprise: str | None, titre_nettoye: str) -> Titres:
    """Les titres du modèle, ou le titre nettoyé avec le motif du refus."""
    if not isinstance(sortie, dict):
        return plancher(titre_nettoye, MOTIF_ILLISIBLE)
    fr, en, base = sortie.get("titre_fr"), sortie.get("titre_en"), sortie.get("base")
    if not isinstance(fr, str) or not isinstance(en, str) or base not in BASES:
        return plancher(titre_nettoye, MOTIF_ILLISIBLE)
    fr, en = fr.strip(), en.strip()
    motif = _motif_refus(fr, en, entreprise)
    if motif:
        return plancher(titre_nettoye, motif)
    return Titres(fr, en, base, None)
