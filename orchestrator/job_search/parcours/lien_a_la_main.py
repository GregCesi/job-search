"""Le lien donné à la main à une offre sans adresse (EXE-235).

Il ne vaut que pour une offre sans adresse, et devient alors son point de départ
partout où l'application en cherche un (`stockage.lire_depart`, `stockage.avec_lien`,
les marques des files). Le donner, le changer ou le retirer ne demande aucun site :
l'offre n'est lue qu'à la vérification suivante. Changer ou retirer le lien efface
la lecture faite depuis l'ancien et l'état d'expiration qui en vient ; redonner la
même adresse ne change rien. Le lien n'entre ni dans le score, ni dans la
catégorie, ni dans les faits, ni dans le tri ou l'étape de l'offre.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from orchestrator.job_search.parcours import stockage
from orchestrator.job_search.parcours.lecture import depart_possible
from orchestrator.job_search.storage import liens_a_la_main

REFUS_ADRESSE = (
    "Un lien ne se donne qu'à une offre sans adresse : cette offre a déjà la sienne"
)
REFUS_FORME = "Le lien doit commencer par http:// ou https://"


class OffreInconnue(Exception):
    pass


class LienRefuse(Exception):
    """Un lien que l'offre ne peut pas recevoir : `conflit` quand l'offre a déjà
    son adresse, sinon la forme du lien est refusée."""

    def __init__(self, message: str, conflit: bool) -> None:
        super().__init__(message)
        self.message = message
        self.conflit = conflit


def etat(conn: sqlite3.Connection, offer_id: int) -> dict:
    """Le lien donné et le droit de le donner ; OffreInconnue si l'offre n'existe pas."""
    adresse = stockage.lire_adresse(conn, offer_id)
    if adresse is None:
        raise OffreInconnue(offer_id)
    modifiable = not depart_possible(adresse)
    lien = liens_a_la_main.lien(conn, offer_id) if modifiable else None
    return {"url": lien, "modifiable": modifiable}


def donner(conn: sqlite3.Connection, offer_id: int, url: str) -> None:
    """Pose, change ou retire (adresse vide) le lien de l'offre."""
    actuel = etat(conn, offer_id)
    if not actuel["modifiable"]:
        raise LienRefuse(REFUS_ADRESSE, conflit=True)
    nouveau = url.strip()
    if nouveau and not nouveau.lower().startswith(("http://", "https://")):
        raise LienRefuse(REFUS_FORME, conflit=False)
    if nouveau == (actuel["url"] or ""):
        return
    maintenant = datetime.now(timezone.utc).isoformat()
    liens_a_la_main.remplacer(conn, offer_id, nouveau or None, maintenant)
