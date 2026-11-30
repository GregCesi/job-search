"""Endpoints CV adapté (EXE-58).

POST déclenche la génération (action explicite, offre retenue seulement — critère 2).
Si un CV est déjà `done`, POST le rend tel quel sans rappeler le modèle (critère 1).

Retenir une offre lance aussi le CV, en parallèle de la fiche (TCK-281, EXE-127) :
`launch_cv` est le point d'entrée idempotent partagé entre la route et la cascade
de `api/cascade.py`. Le CV est indépendant de la fiche entreprise, rien n'attend.
"""

import asyncio
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from orchestrator.job_search.cv.corrections import (
    SkillAlreadyPresentError,
    SkillNotFoundError,
    UnknownGroupError,
)
from orchestrator.job_search.cv.profil import MOTIF_LABELS, compute_profil_affichage
from orchestrator.job_search.cv.service import (
    CvNotReadyError,
    ProfilFichierManquantError,
    apply_correction,
    clear_titre_defaut,
    generate_cv_en,
    get_titre_defaut,
    reset_pending,
    run_cv,
    set_profile_manual,
    set_titre,
    set_titre_defaut,
)
from orchestrator.job_search.cv.titre_generation import phrase as titre_phrase
from orchestrator.job_search.pdf.coordonnees import (
    CoordonneesManquantesError,
    load_coordonnees,
)
from orchestrator.job_search.pdf.filename import resolve_piece_filename
from orchestrator.job_search.pdf.render import html_to_pdf
from orchestrator.job_search.pieces_state import mark_changed
from orchestrator.job_search.suivi import storage as suivi_storage

from .db import get_conn

router = APIRouter(prefix="/offers")
# Titre par défaut (EXE-130) : réglage global, pas une ressource d'offre — pas de
# préfixe /offers/{offer_id}, à la différence du reste de ce module.
titre_defaut_router = APIRouter()

# Références fortes sur les tâches de fond (l'event loop ne garde que des références faibles).
_tasks: set[asyncio.Task] = set()
_running: set[int] = set()


def is_running(offer_id: int) -> bool:
    return offer_id in _running


def running_offer_ids() -> set[int]:
    return set(_running)


class SkillCorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["ajout", "retrait"]
    competence: str
    maitrisee: bool | None = None
    groupe: str | None = None


class CvTitreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    titre: str
    par_defaut: bool = False
    # EXE-236 : « fr » ou « en » ne change que cette langue ; absent, les deux.
    lang: Literal["fr", "en"] | None = None


class TitreDefautIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    titre_defaut: str


class CvProfilIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profil: Literal["base", "claude", "dev"]


def _row_to_cv(row) -> dict:
    profil_affiche, profil_phrase = compute_profil_affichage(
        row["html"], row["en_html"], row["profil"], row["profil_motif"]
    )
    return {
        "statut": row["statut"],
        "html": row["html"],
        "titre": row["titre"],
        "titre_en": row["titre_en"],
        "titre_origine": row["titre_origine"],
        "titre_motif": row["titre_motif"],
        "titre_cause": row["titre_cause"],
        "titre_duree_s": row["titre_duree_s"],
        "titre_cout_usd": row["titre_cout_usd"],
        "titre_phrase": titre_phrase(
            row["titre_origine"], row["titre_motif"], row["titre_cause"]
        ),
        "localisation": row["localisation"],
        "au_cv": json.loads(row["au_cv_json"] or "[]"),
        "groupes": json.loads(row["groupes_json"] or "[]"),
        "notions": json.loads(row["notions_json"] or "[]"),
        "demande_sans_y_etre": json.loads(row["demande_sans_y_etre_json"] or "[]"),
        "ajouts_permis": json.loads(row["ajouts_permis_json"] or "[]"),
        "seuil_utilise": row["seuil_utilise"],
        "cost_usd": row["cost_usd"],
        "error_message": row["error_message"],
        "created_at": row["created_at"],
        "en_html": row["en_html"],
        "en_error_message": row["en_error_message"],
        "profil": row["profil"],
        "profil_motif_libelle": MOTIF_LABELS.get(
            row["profil_motif"], row["profil_motif"]
        ),
        "profil_affiche": profil_affiche,
        "profil_phrase": profil_phrase,
    }


async def _generate(offer_id: int) -> None:
    try:
        await run_cv(offer_id)
    finally:
        _running.discard(offer_id)
    mark_changed(offer_id)


async def launch_cv(offer_id: int) -> asyncio.Task | None:
    """Lance la génération si elle n'est pas déjà en cours ni déjà terminée —
    idempotent (critères 1, 11, 12 du ticket EXE-127). Rend la tâche créée, ou
    `None` si rien n'a été lancé."""
    if offer_id in _running:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT statut FROM cvs WHERE offer_id = ?", (offer_id,)
        ).fetchone()
        if row is not None and row["statut"] == "done":
            return None
        reset_pending(conn, offer_id)
    _running.add(offer_id)
    task = asyncio.create_task(_generate(offer_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


@router.post("/{offer_id}/cv")
async def create_cv(offer_id: int, response: Response) -> dict:
    with get_conn() as conn:
        if not suivi_storage.est_retenue(conn, offer_id):
            raise HTTPException(
                status_code=409,
                detail="Le CV n'est généré que pour une offre retenue",
            )
        row = conn.execute(
            "SELECT * FROM cvs WHERE offer_id = ?", (offer_id,)
        ).fetchone()
        if row is not None and row["statut"] == "done":
            response.status_code = 200
            return _row_to_cv(row)
    await launch_cv(offer_id)
    response.status_code = 202
    return {"statut": "pending"}


@router.get("/{offer_id}/cv")
def get_cv(offer_id: int) -> dict:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM cvs WHERE offer_id = ?", (offer_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Pas de CV pour cette offre")
    cv = _row_to_cv(row)
    if cv["statut"] == "pending" and offer_id not in _running:
        # Génération orpheline (API redémarrée en cours de route) : l'exposer comme relançable.
        cv["statut"] = "error"
        cv["error_message"] = "Génération interrompue (API redémarrée). Relancer le CV."
    return cv


@router.post("/{offer_id}/cv/skills")
def correct_cv_skill(offer_id: int, body: SkillCorrectionIn) -> dict:
    with get_conn() as conn:
        try:
            apply_correction(
                conn,
                offer_id,
                body.action,
                body.competence,
                body.maitrisee,
                body.groupe,
            )
        except CvNotReadyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except SkillAlreadyPresentError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except SkillNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (UnknownGroupError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        row = conn.execute(
            "SELECT * FROM cvs WHERE offer_id = ?", (offer_id,)
        ).fetchone()
    return _row_to_cv(row)


@router.put("/{offer_id}/cv/titre")
def put_cv_titre(offer_id: int, body: CvTitreIn) -> dict:
    with get_conn() as conn:
        try:
            titre = set_titre(conn, offer_id, body.titre, body.lang)
        except CvNotReadyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if body.par_defaut:
            set_titre_defaut(conn, titre)
        row = conn.execute(
            "SELECT * FROM cvs WHERE offer_id = ?", (offer_id,)
        ).fetchone()
    return _row_to_cv(row)


@router.put("/{offer_id}/cv/profil")
def put_cv_profil(offer_id: int, body: CvProfilIn) -> dict:
    """Change le profil du CV à la main (EXE-184, critères 10-13)."""
    with get_conn() as conn:
        try:
            set_profile_manual(conn, offer_id, body.profil)
        except CvNotReadyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ProfilFichierManquantError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        row = conn.execute(
            "SELECT * FROM cvs WHERE offer_id = ?", (offer_id,)
        ).fetchone()
    mark_changed(offer_id)
    return _row_to_cv(row)


@router.post("/{offer_id}/cv/en")
def create_cv_en(offer_id: int) -> dict:
    """Produit la version anglaise d'un CV français déjà terminé (critère 3,
    EXE-183) : bouton « Générer la version anglaise », action explicite sur une
    offre dont le CV n'a pas encore cette version."""
    with get_conn() as conn:
        try:
            generate_cv_en(conn, offer_id)
        except CvNotReadyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        row = conn.execute(
            "SELECT * FROM cvs WHERE offer_id = ?", (offer_id,)
        ).fetchone()
    mark_changed(offer_id)
    return _row_to_cv(row)


@titre_defaut_router.get("/cv/titre-defaut")
def get_cv_titre_defaut() -> dict:
    with get_conn() as conn:
        return {"titre_defaut": get_titre_defaut(conn)}


@titre_defaut_router.put("/cv/titre-defaut")
def put_cv_titre_defaut(body: TitreDefautIn) -> dict:
    with get_conn() as conn:
        try:
            titre = set_titre_defaut(conn, body.titre_defaut)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"titre_defaut": titre}


@titre_defaut_router.delete("/cv/titre-defaut")
def delete_cv_titre_defaut() -> dict:
    with get_conn() as conn:
        clear_titre_defaut(conn)
    return {"titre_defaut": None}


@router.get("/{offer_id}/cv/pdf")
def get_cv_pdf(offer_id: int, lang: Literal["fr", "en"] = "fr") -> Response:
    """PDF téléchargeable du CV d'une offre retenue (EXE-102) — le CV généré tel
    quel, jamais recorrigé ; aucun appel modèle (critère 17).

    `lang=en` rend le PDF de la version anglaise (EXE-183, critère 11) : même
    nom de fichier que le français, avec `_EN` juste avant `.pdf`.
    """
    with get_conn() as conn:
        if not suivi_storage.est_retenue(conn, offer_id):
            raise HTTPException(
                status_code=409,
                detail="Le PDF n'est produit que pour une offre retenue",
            )
        if lang == "en":
            row = conn.execute(
                "SELECT en_html AS pdf_html FROM cvs WHERE offer_id = ? AND statut = 'done'",
                (offer_id,),
            ).fetchone()
            missing_detail = "Le CV anglais n'est pas généré pour cette offre"
        else:
            row = conn.execute(
                "SELECT html AS pdf_html FROM cvs WHERE offer_id = ? AND statut = 'done'",
                (offer_id,),
            ).fetchone()
            missing_detail = "Le CV n'est pas généré pour cette offre"
        if row is None or row["pdf_html"] is None:
            raise HTTPException(status_code=409, detail=missing_detail)
        try:
            coordonnees = load_coordonnees()
        except CoordonneesManquantesError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        filename = resolve_piece_filename(conn, offer_id, "CV", coordonnees)
        if lang == "en":
            filename = filename[:-4] + "_EN.pdf"
    pdf_bytes = html_to_pdf(row["pdf_html"])
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{offer_id}/cv/corrections")
def get_cv_corrections(offer_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT action, competence, maitrisee, groupe, created_at FROM cv_corrections "
            "WHERE offer_id = ? ORDER BY id ASC",
            (offer_id,),
        ).fetchall()
    return [
        {
            "action": r["action"],
            "competence": r["competence"],
            "maitrisee": bool(r["maitrisee"]),
            "groupe": r["groupe"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]
