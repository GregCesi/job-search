"""Nom de fichier des pièces PDF (CV, lettre) — EXE-102.

Résolution de l'entreprise affichée dans le nom (critères 11-13, EXE-238) :
l'entreprise de l'offre si elle est utilisable, sinon, quand l'offre est vide ou
un intermédiaire connu (`profiles/intermediaires.yaml`), l'employeur trouvé par la
fiche entreprise, puis l'entreprise que nomme l'annonce EDITx (lue à la
vérification de l'offre, jamais au téléchargement), puis l'entreprise de l'offre
telle qu'elle est écrite, même intermédiaire. Sans aucune, le nom s'arrête au nom
de famille : l'intitulé de l'offre n'entre jamais dans un nom de fichier.

Assainissement (critère 14) : accents retirés, toute suite de caractères hors
lettres/chiffres/tiret devient un seul « _ », sans « _ » de bord par partie.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata

from orchestrator.job_search.fiche.intermediaires import is_known
from orchestrator.job_search.parcours import stockage as parcours_stockage
from orchestrator.job_search.pdf.coordonnees import Coordonnees

_NON_ALNUM_DASH = re.compile(r"[^A-Za-z0-9-]+")


def sanitize_part(value: str) -> str:
    sans_accents = unicodedata.normalize("NFKD", value)
    sans_accents = "".join(c for c in sans_accents if not unicodedata.combining(c))
    return _NON_ALNUM_DASH.sub("_", sans_accents).strip("_")


def resolve_entreprise(company: str | None, employeur_fiche: str | None) -> str | None:
    """Entreprise de l'offre hors intermédiaire, sinon employeur de la fiche
    entreprise, ou None. Sert aussi au texte de la lettre, au mail et à
    l'avancement, qui n'en reçoivent pas davantage (EXE-238)."""
    company = (company or "").strip()
    if company and not is_known(company):
        return company
    employeur_fiche = (employeur_fiche or "").strip()
    return employeur_fiche or None


def piece_filename(prefix: str, prenom: str, nom: str, entreprise: str) -> str:
    parts = [
        prefix,
        sanitize_part(prenom),
        sanitize_part(nom),
        sanitize_part(entreprise),
    ]
    return "_".join(part for part in parts if part) + ".pdf"


def resolve_piece_filename(
    conn: sqlite3.Connection, offer_id: int, prefix: str, coordonnees: Coordonnees
) -> str:
    """Nom de fichier complet d'une pièce (critères 4, 10-14, EXE-238) : lit
    l'offre, sa fiche entreprise et l'entreprise que nomme son annonce EDITx,
    résout l'entreprise, puis assainit. Aucun appel à un site ni à un modèle."""
    offer = conn.execute(
        "SELECT company FROM offers WHERE id = ?", (offer_id,)
    ).fetchone()
    company = (offer["company"] if offer else None) or ""
    fiche = conn.execute(
        "SELECT employeur_nom FROM fiches_entreprise WHERE offer_id = ?", (offer_id,)
    ).fetchone()
    entreprise = (
        resolve_entreprise(company, fiche["employeur_nom"] if fiche else None)
        or parcours_stockage.entreprise_editx(conn, offer_id)
        or company.strip()
    )
    return piece_filename(
        prefix, coordonnees.prenom, coordonnees.nom_de_famille, entreprise
    )
