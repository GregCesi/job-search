"""Lectures et écritures en base du parcours de candidature (EXE-217).

Table `parcours`, à part de `offers` : ce que le parcours lit (lien, lieu réel,
date de mise en ligne, entreprise que nomme l'annonce EDITx) ne réécrit jamais
un champ de l'offre.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from orchestrator.job_search.parcours.lecture import (
    Depart,
    Parcours,
    depart_avec_lien,
    depart_possible,
)
from orchestrator.job_search.storage import liens_a_la_main


@dataclass(frozen=True)
class ParcoursLu:
    lu_le: str
    parcours: Parcours
    verifiee_le: str | None = None


def lire_adresse(conn: sqlite3.Connection, offer_id: int) -> Depart | None:
    """Le point de départ venu de l'offre seule, sans lien donné à la main."""
    row = conn.execute(
        "SELECT source, source_id, url FROM offers WHERE id = ?", (offer_id,)
    ).fetchone()
    if row is None:
        return None
    return Depart(source=row[0] or "", source_id=row[1] or "", url=row[2] or None)


def lire_depart(conn: sqlite3.Connection, offer_id: int) -> Depart | None:
    """Le point de départ de l'offre : son adresse, ou, pour une offre qui n'en a
    pas, le lien qui lui a été donné à la main (EXE-235)."""
    depart = lire_adresse(conn, offer_id)
    if depart is None:
        return None
    return depart_avec_lien(depart, liens_a_la_main.lien(conn, offer_id))


def lire(conn: sqlite3.Connection, offer_id: int) -> ParcoursLu | None:
    row = conn.execute(
        "SELECT lu_le, maillons_json, fin_forme, fin_adresse, cle, lieu_reel, "
        "code_postal, provinces_json, en_ligne_depuis, ouverture, verifiee_le, "
        "fermeture_json, cause, entreprise_editx FROM parcours WHERE offer_id = ?",
        (offer_id,),
    ).fetchone()
    if row is None:
        return None
    return ParcoursLu(
        lu_le=row[0],
        verifiee_le=row[10],
        parcours=Parcours(
            maillons=json.loads(row[1] or "[]"),
            fin_forme=row[2],
            fin_adresse=row[3],
            cle=row[4],
            lieu_reel=row[5],
            code_postal=row[6],
            provinces=json.loads(row[7] or "[]"),
            en_ligne_depuis=row[8],
            ouverture=row[9],
            fermeture=json.loads(row[11]) if row[11] else None,
            cause=row[12],
            entreprise_editx=row[13],
        ),
    )


def avec_lien(
    conn: sqlite3.Connection, ids: list[int], employeur: bool = True
) -> list[int]:
    """Les offres de `ids`, dans leur ordre, qui ont un point de départ, lien donné
    à la main compris (EXE-235), ou, avec `employeur`, une URL employeur saisie à
    la main (EXE-233). Une offre sans aucun lien n'a rien à lire."""
    if not ids:
        return []
    marques = ",".join("?" for _ in ids)
    donnes = liens_a_la_main.liens(conn, list(ids))
    gardees = {
        r[0]
        for r in conn.execute(
            f"SELECT id, source, source_id, url FROM offers WHERE id IN ({marques})",
            list(ids),
        ).fetchall()
        if depart_possible(
            depart_avec_lien(
                Depart(source=r[1] or "", source_id=r[2] or "", url=r[3]),
                donnes.get(r[0]),
            )
        )
    }
    if employeur:
        gardees |= {
            r[0]
            for r in conn.execute(
                "SELECT offer_id FROM expirations WHERE employer_url IS NOT NULL "
                f"AND employer_url != '' AND offer_id IN ({marques})",
                list(ids),
            ).fetchall()
        }
    return [oid for oid in ids if oid in gardees]


def offres_lues(conn: sqlite3.Connection) -> set[int]:
    """Les offres dont le parcours a déjà été lu au moins une fois (EXE-219)."""
    return {r[0] for r in conn.execute("SELECT offer_id FROM parcours").fetchall()}


def ecrire(
    conn: sqlite3.Connection,
    offer_id: int,
    lu_le: str,
    p: Parcours,
    verifiee_le: str | None = None,
) -> None:
    """Une seconde lecture remplace la première, cause comprise (EXE-232)."""
    conn.execute(
        """
        INSERT INTO parcours (offer_id, lu_le, maillons_json, fin_forme, fin_adresse,
                              cle, lieu_reel, code_postal, provinces_json, en_ligne_depuis,
                              ouverture, verifiee_le, fermeture_json, cause,
                              entreprise_editx)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(offer_id) DO UPDATE SET
            lu_le           = excluded.lu_le,
            maillons_json   = excluded.maillons_json,
            fin_forme       = excluded.fin_forme,
            fin_adresse     = excluded.fin_adresse,
            cle             = excluded.cle,
            lieu_reel       = excluded.lieu_reel,
            code_postal     = excluded.code_postal,
            provinces_json  = excluded.provinces_json,
            en_ligne_depuis = excluded.en_ligne_depuis,
            ouverture       = excluded.ouverture,
            verifiee_le     = excluded.verifiee_le,
            fermeture_json  = excluded.fermeture_json,
            cause           = excluded.cause,
            entreprise_editx = excluded.entreprise_editx
        """,
        (
            offer_id,
            lu_le,
            json.dumps(p.maillons, ensure_ascii=False),
            p.fin_forme,
            p.fin_adresse,
            p.cle,
            p.lieu_reel,
            p.code_postal,
            json.dumps(p.provinces, ensure_ascii=False),
            p.en_ligne_depuis,
            p.ouverture,
            verifiee_le,
            json.dumps(p.fermeture, ensure_ascii=False) if p.fermeture else None,
            p.cause,
            p.entreprise_editx,
        ),
    )


def entreprise_editx(conn: sqlite3.Connection, offer_id: int) -> str | None:
    """L'entreprise que nomme l'annonce EDITx à la dernière lecture du parcours
    (EXE-238), ou None : jamais lu, lu avant EXE-238, ou annonce muette."""
    row = conn.execute(
        "SELECT entreprise_editx FROM parcours WHERE offer_id = ?", (offer_id,)
    ).fetchone()
    return row[0] if row is not None else None
