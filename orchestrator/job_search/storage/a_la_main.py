"""Mes verdicts à la main, en base (EXE-228).

Table `verdicts_a_la_main`, à part du parcours, des expirations et du module
d'états : un verdict par offre, avec sa date ; un second verdict remplace le
premier. Il ne naît que de POST /offers/{id}/verification-a-la-main.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

import orchestrator.job_search.paths as paths
from orchestrator.job_search.parcours import a_la_main


def poser(conn: sqlite3.Connection, offer_id: int, verdict: str, pose_le: str) -> None:
    conn.execute(
        "INSERT INTO verdicts_a_la_main (offer_id, verdict, pose_le) VALUES (?, ?, ?) "
        "ON CONFLICT(offer_id) DO UPDATE SET verdict = excluded.verdict, "
        "pose_le = excluded.pose_le",
        (offer_id, verdict, pose_le),
    )
    conn.commit()


def en_vigueur(
    conn: sqlite3.Connection, jours: int, maintenant: datetime
) -> dict[int, a_la_main.Verdict]:
    """Mes verdicts qui tiennent encore, au vu de la dernière lecture de chaque
    offre et de ses remises."""
    rows = conn.execute(
        "SELECT v.offer_id, v.verdict, v.pose_le, p.ouverture, p.verifiee_le, "
        "r.remise_le FROM verdicts_a_la_main v "
        "LEFT JOIN parcours p ON p.offer_id = v.offer_id "
        "LEFT JOIN remises r ON r.offer_id = v.offer_id"
    ).fetchall()
    tenus = {}
    for oid, verdict, pose_le, ouverture, verifiee_le, remise_le in rows:
        v = a_la_main.Verdict(verdict=verdict, pose_le=pose_le)
        if a_la_main.en_vigueur(
            v, ouverture, verifiee_le, remise_le, jours, maintenant
        ):
            tenus[oid] = v
    return tenus


def en_vigueur_maintenant(conn: sqlite3.Connection) -> dict[int, a_la_main.Verdict]:
    """Mes verdicts qui tiennent à l'heure de l'horloge, au nombre de jours de
    `profiles/a_postuler.yaml`."""
    return en_vigueur(
        conn, a_la_main.charger_jours(paths.A_POSTULER_PATH), a_la_main.horloge()
    )


def titres(conn: sqlite3.Connection, ids: list[int]) -> dict[int, tuple[str, str]]:
    """Le titre et l'entreprise de chaque offre."""
    if not ids:
        return {}
    marques = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT id, title, company FROM offers WHERE id IN ({marques})", list(ids)
    ).fetchall()
    return {r[0]: (r[1] or "", r[2] or "") for r in rows}
