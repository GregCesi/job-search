"""Route de l'avancement de la vérification des offres (EXE-225).

GET /verification rend où en est la vérification lancée par
POST /offers/check-expirations : son état, le total, les offres faites, l'offre
en cours, les offres déjà vérifiées et leur résultat, la composition du lot, le
temps restant estimé, la durée, les nouvelles sorties et les navigateurs qui n'ont
pas pu être lancés (`navigateurs_impossibles`, EXE-231). Elle ne lance rien et
n'ouvre pas la base : l'avancement vit dans la mémoire du processus de l'API.
"""

from __future__ import annotations

from fastapi import APIRouter

from orchestrator.job_search.expiration.avancement import Avancement

router = APIRouter()

# L'avancement de la dernière vérification, jusqu'à la suivante ou au redémarrage.
AVANCEMENT = Avancement()


@router.get("/verification")
def get_verification() -> dict:
    return AVANCEMENT.rendu()
