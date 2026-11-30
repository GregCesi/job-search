"""Titre du CV à la génération (EXE-236) : un titre français et un titre anglais.

Avec un titre par défaut enregistré, il vaut pour les deux langues et le modèle de
titre n'est pas appelé. Sinon le modèle de titre (cv/titre_modele.py) reçoit la
demande du rejeu d'EXE-230 : intitulé nettoyé, entreprise, lieu, famille de poste,
technos « core », paragraphe de profil français du CV, et en exemples les 20
candidatures envoyées dont le CV est le plus récent. Un appel, jamais relancé. Un
appel en échec ou une réponse refusée donnent le titre nettoyé dans les deux
langues, avec le motif et la cause : le CV sort quand même.

Ce module ne part que de run_cv (cv/service.py), c'est-à-dire de la génération d'un
CV. Il n'écrit rien : run_cv enregistre ce qu'il rend.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from orchestrator.job_search.cv import stockage
from orchestrator.job_search.cv import titre_modele as modele
from orchestrator.job_search.cv.skills import extract_lead_text
from orchestrator.job_search.cv.titre import mots_lieu, nettoyer_titre, titre_affiche
from orchestrator.job_search.matching.profile import Profile
from orchestrator.job_search.suivi import etats
from orchestrator.job_search.suivi import storage as suivi_storage

MAX_EXEMPLES = 20
ORIGINE_DEFAUT = "défaut"
ORIGINE_MANUEL = "manuel"

_PHRASES = {
    "offre": "Titre repris de l'intitulé de l'offre.",
    "profil": "Titre réécrit d'après ton profil.",
    ORIGINE_DEFAUT: "Titre par défaut.",
    ORIGINE_MANUEL: "Titre modifié à la main.",
}


@dataclass(frozen=True)
class TitreGenere:
    titre_fr: str
    titre_en: str
    origine: str
    motif: str | None
    cause: str | None
    duree_s: float | None
    cout_usd: float | None


def technos_core(faits: dict) -> list[str]:
    """Noms des technos d'importance « core » des faits extraits de l'offre."""
    noms = [
        t.get("name", "")
        for t in faits.get("techs_required") or []
        if isinstance(t, dict) and t.get("importance") == "core"
    ]
    return [n for n in noms if n]


def lire_envoyees(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Offre et CV terminé de chaque candidature envoyée (geste « marquer_envoyee »
    non annulé), lus par le module d'états puis par cv/stockage.py."""
    envoyees = [
        offer_id
        for offer_id, hist in suivi_storage.historique_map(conn).items()
        if any(e.geste == etats.MARQUER_ENVOYEE and e.annule_at is None for e in hist)
    ]
    return stockage.lire_cvs(conn, envoyees)


def exemples_envoyes(conn: sqlite3.Connection, offer_id: int) -> list[modele.Exemple]:
    """Les `MAX_EXEMPLES` candidatures envoyées dont le CV est le plus récent, hors
    l'offre elle-même, de la plus ancienne à la plus récente."""
    rows = sorted(
        (r for r in lire_envoyees(conn) if r["id"] != offer_id),
        key=lambda r: (r["created_at"], r["id"]),
    )
    return [
        modele.Exemple(
            r["title"] or "",
            titre_affiche(r["html"]) or "-",
            titre_affiche(r["en_html"]),
        )
        for r in rows[-MAX_EXEMPLES:]
    ]


async def titrer(
    conn: sqlite3.Connection,
    offer_id: int,
    offer: sqlite3.Row,
    profile: Profile,
    lead_fr: str | None,
    cv_html_ref: str,
    titre_defaut: str | None,
) -> TitreGenere:
    """Les deux titres du CV de l'offre, leur origine, et ce qu'a coûté l'appel."""
    if titre_defaut:
        return TitreGenere(
            titre_defaut, titre_defaut, ORIGINE_DEFAUT, None, None, None, None
        )
    nettoye = nettoyer_titre(
        offer["title"] or "", offer["company"], offer["location"], mots_lieu(profile)
    )
    faits = json.loads(offer["extracted_facts_json"] or "{}")
    demande = modele.construire_demande(
        intitule_nettoye=nettoye,
        entreprise=offer["company"],
        lieu=offer["location"],
        famille=faits.get("domain"),
        technos_core=technos_core(faits),
        profil=lead_fr if lead_fr is not None else extract_lead_text(cv_html_ref),
        exemples=exemples_envoyes(conn, offer_id),
    )
    appel = await modele.demander(demande)
    if appel.cause:
        titres = modele.plancher(nettoye, modele.MOTIF_ECHEC)
    else:
        titres = modele.lire_titres(appel.sortie, offer["company"], nettoye)
    return TitreGenere(
        titres.titre_fr,
        titres.titre_en,
        titres.base,
        titres.motif,
        appel.cause or None,
        round(appel.duree_s, 3),
        appel.cout_usd,
    )


def phrase(origine: str | None, motif: str | None, cause: str | None) -> str | None:
    """La phrase qui dit d'où vient le titre ; `None` pour un CV généré avant
    EXE-236 et jamais modifié (aucune origine enregistrée)."""
    if origine != modele.PLANCHER:
        return _PHRASES.get(origine or "")
    if motif == modele.MOTIF_ECHEC:
        return f"Titre nettoyé de l'intitulé : le modèle n'a pas répondu ({cause})."
    return (
        f"Titre nettoyé de l'intitulé : la réponse du modèle a été refusée ({motif})."
    )
