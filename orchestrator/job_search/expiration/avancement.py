"""Avancement d'une vérification lancée par POST /offers/check-expirations (EXE-225).

Il vit dans la mémoire du processus de l'API, jamais en base : après un
redémarrage, l'état est « aucune ». Une seule vérification à la fois : réserver
pendant qu'une autre tourne lève `VerificationEnCours`. La vérification de la fin
du run n'a pas d'avancement.

Ce module ne lance rien et ne lit aucune offre : la vérification lui dit l'offre
qu'elle lit et le résultat de chaque offre lue, et GET /verification rend ce qu'il
garde, avec le temps restant estimé.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from orchestrator.job_search.parcours.ouverture import NON_VERIFIABLE

AUCUNE = "aucune"
EN_COURS = "en cours"
TERMINEE = "terminée"
INTERROMPUE = "interrompue"

# Le temps restant n'est estimé qu'à partir de ce nombre d'offres faites.
MINIMUM_POUR_ESTIMER = 3


def horloge() -> float:
    """L'horloge de la vérification, en secondes."""
    return time.monotonic()


class VerificationEnCours(Exception):
    """Une vérification tourne déjà."""


class Avancement:
    def __init__(self) -> None:
        self._verrou = threading.Lock()
        self._etat = AUCUNE
        self._vider(None)

    def _vider(self, composition: dict | None) -> None:
        self._total = 0
        self._faites = 0
        self._en_cours: dict | None = None
        self._verifiees: list[dict] = []
        self._composition = dict(composition) if composition is not None else None
        self._commencee_le: str | None = None
        self._debut = 0.0
        self._duree: int | None = None
        self._nouvelles_sorties: int | None = None
        self._erreur: str | None = None
        self._navigateurs_impossibles: list[str] = []

    def reserver(self, composition: dict | None) -> None:
        """Ouvre une vérification ; `composition` compte les origines du lot, ou
        None pour une vérification par identifiants."""
        with self._verrou:
            if self._etat == EN_COURS:
                raise VerificationEnCours
            self._vider(composition)
            self._etat = EN_COURS
            self._commencee_le = datetime.now(timezone.utc).isoformat()
            self._debut = horloge()

    def commencer(self, total: int, deja_traitees: int) -> None:
        with self._verrou:
            self._total = total
            if self._composition is not None:
                self._composition["deja_traitees"] = deja_traitees

    def lire(self, offre: dict) -> None:
        with self._verrou:
            self._en_cours = dict(offre)

    def faite(self, offre: dict, resultat: str, cause: str | None = None) -> None:
        """Une offre faite ; un résultat « non vérifiable » porte sa cause (EXE-233),
        vide si la lecture n'en a pas dit. Les autres résultats n'en ont pas."""
        fait = {**offre, "resultat": resultat}
        if resultat == NON_VERIFIABLE:
            fait["cause"] = cause
        with self._verrou:
            self._verifiees.insert(0, fait)
            self._faites += 1
            self._en_cours = None

    def navigateurs_impossibles(self, moyens: list[str]) -> None:
        """Les navigateurs que la vérification n'a pas pu lancer (EXE-231)."""
        with self._verrou:
            self._navigateurs_impossibles = list(moyens)

    def terminer(self, nouvelles_sorties: int | None) -> None:
        with self._verrou:
            self._etat = TERMINEE
            self._en_cours = None
            self._duree = round(horloge() - self._debut)
            self._nouvelles_sorties = nouvelles_sorties

    def interrompre(self, erreur: str) -> None:
        with self._verrou:
            self._etat = INTERROMPUE
            self._en_cours = None
            self._duree = round(horloge() - self._debut)
            self._erreur = erreur

    def _secondes_restantes(self) -> int | None:
        if self._etat != EN_COURS or self._faites < MINIMUM_POUR_ESTIMER:
            return None
        ecoulees = horloge() - self._debut
        return round(ecoulees / self._faites * (self._total - self._faites))

    def rendu(self) -> dict:
        """Ce que rend GET /verification (H3)."""
        with self._verrou:
            return {
                "etat": self._etat,
                "total": self._total,
                "faites": self._faites,
                "en_cours": dict(self._en_cours) if self._en_cours else None,
                "verifiees": [dict(o) for o in self._verifiees],
                "composition": dict(self._composition)
                if self._composition is not None
                else None,
                "commencee_le": self._commencee_le,
                "secondes_restantes": self._secondes_restantes(),
                "duree_secondes": self._duree,
                "nouvelles_sorties": self._nouvelles_sorties,
                "erreur": self._erreur,
                "navigateurs_impossibles": list(self._navigateurs_impossibles),
            }
