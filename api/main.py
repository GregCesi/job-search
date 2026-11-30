"""FastAPI — Zone A job-search."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from orchestrator.job_search.cv.stockage import remettre_titres_d_accord
from orchestrator.job_search.storage.db import init_db

from .a_la_main import router as a_la_main_router
from .a_postuler import router as a_postuler_router
from .ajouts import router as ajouts_router
from .avancement import router as avancement_router
from .cv import router as cv_router
from .cv import titre_defaut_router as cv_titre_defaut_router
from .db import get_conn
from .expiration import router as expiration_router
from .export import router as export_router
from .fiche import router as fiche_router
from .lettre import router as lettre_router
from .lettre_en import router as lettre_en_router
from .lettre_reprise import router as lettre_reprise_router
from .lien_a_la_main import router as lien_a_la_main_router
from .mail import router as mail_router
from .offers import router as offers_router
from .pieces import router as pieces_router
from .reference import router as reference_router
from .sorties import router as sorties_router
from .traces import router as traces_router
from .verification import router as verification_router


def _migrate_db() -> None:
    """Crée les tables manquantes et ajoute les colonnes manquantes (idempotent) —
    la même fonction que le pipeline, pour que l'API n'attende plus un run
    orchestrator avant de pouvoir servir `cvs` / `cv_corrections` (EXE-63 critères 7-8).
    Puis remet d'accord les titres enregistrés des CV avec ceux qu'ils affichent
    (EXE-236, critère 14), sans toucher un HTML.
    """
    conn = get_conn()
    try:
        init_db(conn)
        remettre_titres_d_accord(conn)
    finally:
        conn.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _migrate_db()
    yield


app = FastAPI(title="job-search-api", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


app.include_router(offers_router)
app.include_router(export_router)
app.include_router(traces_router)
app.include_router(fiche_router)
app.include_router(cv_router)
app.include_router(cv_titre_defaut_router)
app.include_router(lettre_router)
app.include_router(lettre_en_router)
app.include_router(lettre_reprise_router)
app.include_router(mail_router)
app.include_router(pieces_router)
app.include_router(expiration_router)
app.include_router(ajouts_router)
app.include_router(reference_router)
app.include_router(avancement_router)
app.include_router(a_postuler_router)
app.include_router(sorties_router)
app.include_router(verification_router)
app.include_router(a_la_main_router)
app.include_router(lien_a_la_main_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
