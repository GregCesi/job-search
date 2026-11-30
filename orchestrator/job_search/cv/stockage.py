"""Requêtes des titres du CV (EXE-230, EXE-236).

Le rejeu ouvre la base en lecture seule : il n'y écrit rien, et le fichier reste
identique octet pour octet. La génération lit ici les CV des candidatures envoyées,
ses exemples. La remise d'accord des titres enregistrés (EXE-236) est la seule
écriture de ce fichier : elle ne touche que les colonnes de titre, jamais un HTML.
Le suivi des candidatures (envoyée ou non) se lit par le module d'états, jamais ici.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from orchestrator.job_search.cv.titre import titre_affiche


def ouvrir_lecture(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def lire_cvs(conn: sqlite3.Connection, offer_ids: list[int]) -> list[sqlite3.Row]:
    """Offre et CV terminé de chacune des offres données."""
    if not offer_ids:
        return []
    marques = ",".join("?" * len(offer_ids))
    return conn.execute(
        "SELECT o.id, o.title, o.company, o.location, o.extracted_facts_json, "
        "c.html, c.en_html, c.created_at FROM offers o JOIN cvs c ON c.offer_id = o.id "
        f"WHERE c.statut = 'done' AND c.html IS NOT NULL AND o.id IN ({marques})",
        tuple(offer_ids),
    ).fetchall()


def remettre_titres_d_accord(conn: sqlite3.Connection) -> int:
    """Le titre français enregistré devient celui que le CV français affiche, le
    titre anglais enregistré celui que le CV anglais affiche (EXE-236, critères 10
    à 14). Aucun HTML n'est écrit ; une seconde passe ne change plus rien. Rend le
    nombre de CV remis d'accord."""
    rows = conn.execute(
        "SELECT offer_id, html, en_html, titre, titre_en FROM cvs "
        "WHERE statut = 'done' AND html IS NOT NULL"
    ).fetchall()
    remis = 0
    for r in rows:
        titre = titre_affiche(r["html"]) or r["titre"]
        titre_en = titre_affiche(r["en_html"]) or r["titre_en"]
        if (titre, titre_en) == (r["titre"], r["titre_en"]):
            continue
        conn.execute(
            "UPDATE cvs SET titre = ?, titre_en = ? WHERE offer_id = ?",
            (titre, titre_en, r["offer_id"]),
        )
        remis += 1
    conn.commit()
    return remis
