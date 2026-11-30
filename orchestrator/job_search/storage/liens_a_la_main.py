"""Liens donnés à la main à une offre sans adresse (EXE-235).

Table `liens_a_la_main`, à part de `offers` et de l'URL employeur (`expirations`) :
le lien donné est une donnée d'interaction, il ne réécrit jamais l'adresse de
l'offre. Ce fichier lit et écrit la table, et efface ce que la vérification avait
tiré d'un lien qui change : le parcours lu et l'état d'expiration qui en vient.
"""

from __future__ import annotations

import sqlite3


def lien(conn: sqlite3.Connection, offer_id: int) -> str | None:
    row = conn.execute(
        "SELECT url FROM liens_a_la_main WHERE offer_id = ?", (offer_id,)
    ).fetchone()
    return row[0] if row else None


def liens(conn: sqlite3.Connection, ids: list[int] | None = None) -> dict[int, str]:
    """Le lien donné de chaque offre qui en a un, parmi `ids` s'ils sont donnés."""
    if ids is None:
        rows = conn.execute("SELECT offer_id, url FROM liens_a_la_main").fetchall()
    elif not ids:
        return {}
    else:
        marques = ",".join("?" for _ in ids)
        rows = conn.execute(
            "SELECT offer_id, url FROM liens_a_la_main "
            f"WHERE offer_id IN ({marques})",
            list(ids),
        ).fetchall()
    return {r[0]: r[1] for r in rows}


def remplacer(
    conn: sqlite3.Connection, offer_id: int, url: str | None, donne_le: str
) -> None:
    """Pose le lien, ou le retire quand `url` est vide, et efface la lecture faite
    depuis l'ancien : le parcours de l'offre et son état d'expiration. Une URL
    employeur saisie reste. Écrit en une seule transaction."""
    if url:
        conn.execute(
            "INSERT INTO liens_a_la_main (offer_id, url, donne_le) VALUES (?, ?, ?) "
            "ON CONFLICT(offer_id) DO UPDATE SET url = excluded.url, "
            "donne_le = excluded.donne_le",
            (offer_id, url, donne_le),
        )
    else:
        conn.execute("DELETE FROM liens_a_la_main WHERE offer_id = ?", (offer_id,))
    conn.execute("DELETE FROM parcours WHERE offer_id = ?", (offer_id,))
    conn.execute(
        "DELETE FROM expirations WHERE offer_id = ? "
        "AND (employer_url IS NULL OR employer_url = '')",
        (offer_id,),
    )
    conn.execute(
        "UPDATE expirations SET expired = 0, last_checked_at = NULL, "
        "checks_json = NULL WHERE offer_id = ?",
        (offer_id,),
    )
    conn.commit()
