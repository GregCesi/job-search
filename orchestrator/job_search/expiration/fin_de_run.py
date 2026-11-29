"""Vérification à la fin d'un run (EXE-217, H3, H7), sur le périmètre de
« vérifier tout » (EXE-223, H3).

La fin du run lance la même vérification que POST /offers/check-expirations avec
le corps {"tout": true} (`run_expiration_check`), sur les lignes des files
« À postuler » et « À étudier », leurs jumelles et les candidatures en cours.
Elle ne fait jamais échouer le run : une erreur s'écrit sur sa sortie et le run
se termine.
"""

from __future__ import annotations

import sqlite3

import orchestrator.job_search.paths as paths
from orchestrator.job_search.a_postuler import calcul, sorties
from orchestrator.job_search.a_postuler.regles import charger_regles
from orchestrator.job_search.expiration.service import run_expiration_check
from orchestrator.job_search.matching.profile import Profile
from orchestrator.job_search.parcours import stockage as parcours_stockage
from orchestrator.job_search.scoring.aliases import AliasTable
from orchestrator.job_search.storage import a_postuler as stockage
from orchestrator.job_search.suivi import storage as suivi_storage


def perimetre(
    conn: sqlite3.Connection, classement: calcul.Classement
) -> tuple[list[int], dict]:
    """Le périmètre de « vérifier tout » (H3) : les lignes des deux files, toutes
    familles et tous groupes, leurs jumelles, puis les candidatures en cours ; et
    le compte de chaque origine, une offre comptée à sa première place (EXE-225).
    Une offre sans aucun lien n'y entre pas (EXE-233)."""
    origines: dict[int, str] = {}
    for file, lignes in (
        ("a_postuler", classement.principale),
        ("a_etudier", classement.a_etudier),
    ):
        for li in lignes:
            origines.setdefault(li.id, file)
            for j in li.jumelles:
                origines.setdefault(j["id"], "jumelles")
    for oid in suivi_storage.offer_ids_en_cours(conn):
        origines.setdefault(oid, "candidatures")
    origines = {
        oid: origines[oid] for oid in parcours_stockage.avec_lien(conn, list(origines))
    }
    composition = {
        nom: sum(1 for o in origines.values() if o == nom)
        for nom in ("a_postuler", "a_etudier", "jumelles", "candidatures")
    }
    return list(origines), composition


def ids_a_verifier(
    conn: sqlite3.Connection, classement: calcul.Classement
) -> list[int]:
    return perimetre(conn, classement)[0]


def verifier_en_fin_de_run(
    conn: sqlite3.Connection, profil: Profile, alias: AliasTable
) -> None:
    try:
        classement = sorties.classer(
            stockage.entrees(conn), charger_regles(paths.A_POSTULER_PATH), profil, alias
        )
        ids = ids_a_verifier(conn, classement)
        run_expiration_check(conn, offer_ids=ids)
    except Exception as exc:  # la vérification ne fait jamais échouer le run
        print(f"[run] vérification : échec ({exc})")
        return
    print(f"[run] vérification : {len(ids)} offres vérifiées")
