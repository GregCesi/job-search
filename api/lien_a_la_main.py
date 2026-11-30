"""Routes du lien donné à la main à une offre sans adresse (EXE-235).

GET /offers/{id}/lien-a-la-main rend le lien donné et le droit de le donner
(`modifiable`), décidé ici et jamais par le front. PUT /offers/{id}/lien-a-la-main
le pose, le change ou le retire (adresse vide) : 409 pour une offre qui a son
adresse, 422 pour un lien qui ne commence pas par http:// ou https://. Aucune de
ces routes ne demande un site : la lecture n'a lieu qu'à la vérification.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from orchestrator.job_search.parcours import lien_a_la_main

from .db import get_conn

router = APIRouter(prefix="/offers")

INTROUVABLE = "Offre introuvable"


class LienIn(BaseModel):
    url: str


@router.get("/{offer_id}/lien-a-la-main")
def get_lien(offer_id: int) -> dict:
    conn = get_conn()
    try:
        return lien_a_la_main.etat(conn, offer_id)
    except lien_a_la_main.OffreInconnue:
        raise HTTPException(status_code=404, detail=INTROUVABLE)
    finally:
        conn.close()


@router.put("/{offer_id}/lien-a-la-main", status_code=204)
def put_lien(offer_id: int, body: LienIn) -> None:
    conn = get_conn()
    try:
        lien_a_la_main.donner(conn, offer_id, body.url)
    except lien_a_la_main.OffreInconnue:
        raise HTTPException(status_code=404, detail=INTROUVABLE)
    except lien_a_la_main.LienRefuse as refus:
        code = 409 if refus.conflit else 422
        raise HTTPException(status_code=code, detail=refus.message)
    finally:
        conn.close()
