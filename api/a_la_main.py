"""Routes des offres à vérifier à la main (EXE-228).

GET /verification/a-la-main rend, sur le périmètre de « vérifier tout », les
offres dont la dernière lecture est « non vérifiable », qui ont une adresse à
ouvrir et qu'aucun de mes verdicts en vigueur ne couvre : leur identifiant, leur
titre, leur entreprise, l'endroit où elles se trouvent, l'adresse à ouvrir et la
cause de leur « non vérifiable » (EXE-232), vide quand elle n'est pas connue.

POST /offers/{id}/verification-a-la-main garde mon verdict, « ouverte » ou
« fermée », avec sa date, pour une offre dont la dernière lecture est « non
vérifiable ». Il n'appelle aucun site, ne touche ni le tri ni l'étape, et
n'écrit ni dans le parcours ni dans les expirations.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from orchestrator.job_search.a_postuler import calcul
from orchestrator.job_search.expiration.fin_de_run import perimetre
from orchestrator.job_search.parcours import a_la_main
from orchestrator.job_search.parcours import stockage as parcours_stockage
from orchestrator.job_search.parcours.ouverture import NON_VERIFIABLE
from orchestrator.job_search.storage import a_la_main as stockage

from .a_postuler import classement_des_files
from .db import get_conn

router = APIRouter()


class VerdictIn(BaseModel):
    verdict: Literal["ouverte", "fermée"]


def _endroits(classement: calcul.Classement, ids: list[int]) -> dict[int, str]:
    """L'endroit de chaque offre du périmètre : la file de sa ligne (une jumelle,
    celle de la ligne qui la porte), sinon une candidature."""
    endroits: dict[int, str] = {}
    for nom, lignes in (
        (a_la_main.A_POSTULER, classement.principale),
        (a_la_main.A_ETUDIER, classement.a_etudier),
    ):
        for li in lignes:
            endroits.setdefault(li.id, nom)
            for j in li.jumelles:
                endroits.setdefault(j["id"], nom)
    return {oid: endroits.get(oid, a_la_main.CANDIDATURE) for oid in ids}


@router.get("/verification/a-la-main")
def get_a_la_main() -> dict:
    classement, _ = classement_des_files()
    conn = get_conn()
    try:
        ids, _ = perimetre(conn, classement)
        verdicts = stockage.en_vigueur_maintenant(conn)
        adresses = {}
        causes = {}
        for oid in ids:
            lu = parcours_stockage.lire(conn, oid)
            if lu is None or lu.parcours.ouverture != NON_VERIFIABLE:
                continue
            p = lu.parcours
            adresse = a_la_main.adresse_a_ouvrir(p.fin_forme, p.fin_adresse, p.maillons)
            if adresse and oid not in verdicts:
                adresses[oid] = adresse
                causes[oid] = p.cause
        titres = stockage.titres(conn, list(adresses))
    finally:
        conn.close()
    endroits = _endroits(classement, list(adresses))
    offres = [
        {
            "id": oid,
            "titre": titres.get(oid, ("", ""))[0],
            "entreprise": titres.get(oid, ("", ""))[1],
            "endroit": endroits[oid],
            "adresse": adresse,
            "cause": causes[oid],
        }
        for oid, adresse in adresses.items()
    ]
    return {"nombre": len(offres), "offres": offres}


@router.post("/offers/{offer_id}/verification-a-la-main", status_code=204)
def poser_verdict(offer_id: int, body: VerdictIn) -> None:
    conn = get_conn()
    try:
        if parcours_stockage.lire_depart(conn, offer_id) is None:
            raise HTTPException(status_code=404, detail="Offre introuvable")
        lu = parcours_stockage.lire(conn, offer_id)
        if lu is None or lu.parcours.ouverture != NON_VERIFIABLE:
            raise HTTPException(
                status_code=409,
                detail="Seule une offre que la machine n'a pas pu lire se vérifie "
                "à la main",
            )
        stockage.poser(conn, offer_id, body.verdict, a_la_main.horloge().isoformat())
    finally:
        conn.close()
