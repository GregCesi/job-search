"""Lecture en base pour le rejeu des titres du CV (EXE-230) — lecture seule.

La base s'ouvre en mode lecture seule : le rejeu n'y écrit rien, et le fichier
reste identique octet pour octet. Le suivi des candidatures (envoyée ou non) se
lit par le module d'états, jamais ici.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path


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
