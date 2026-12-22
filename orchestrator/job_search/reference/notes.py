"""Note par offre du rejeu du jeu de référence (TCK-422).

Fonctions pures. Chaque champ que le prompt demande reçoit une note entre 0
et 1, calculée dans l'offre : une proportion pour les listes (technos,
importance, langues), 1 ou 0 pour les valeurs (séniorité, domaine, niveau de
rôle). Les moyennes du run se font ensuite sur les offres, chacune pesant 1,
quel que soit son nombre de technos (décision du 21 décembre 2026).

La note se calcule en Python contre l'annotation, jamais par un modèle juge
(architecture.md §3).
"""

from __future__ import annotations

from dataclasses import dataclass

ECART_ECHEC = "extraction échouée"
ECART_MAL_FORMEE = "sortie mal formée"
ECART_RIEN_TROUVE = "aucune techno trouvée"
ECART_TECHNO_MANQUEE = "techno manquée"
ECART_TECHNO_INVENTEE = "techno inventée"
ECART_IMPORTANCE = "importance fausse"
ECART_LANGUES = "langues fausses"
ECART_SENIORITE = "séniorité fausse"
ECART_DOMAINE = "domaine faux"
ECART_ROLE = "niveau de rôle faux"

SEUIL_REUSSITE = 7.0


# Version of the formula that turns the answers of the model into a score, this
# module, `metrics` and the spelling rule of `aliases` together (TCK-430). Add a
# line when the same answers would get another score; tests/test_tck430_* turns
# red when the scores move and the version does not. Shown in the report.
FORMULA_HISTORY = {
    1: (
        "Moyenne des six champs à poids égaux, technos au F1 par offre. Deux "
        "écritures d'une même techno pouvaient compter comme une erreur."
    ),
    2: (
        "Moyenne des six champs à poids égaux, technos au F1 par offre. Deux "
        "écritures d'une même techno comptent comme une seule (majuscules, "
        "espaces, tirets, underscores et points ignorés)."
    ),
}
FORMULA_VERSION = max(FORMULA_HISTORY)


def f1(trouvees: int, n_extrait: int, n_attendu: int) -> float:
    """Moyenne harmonique de la précision et du rappel d'une liste.

    Deux listes vides s'accordent (1). Une liste vide face à une liste pleine
    ne s'accorde en rien (0)."""
    if n_extrait == 0 and n_attendu == 0:
        return 1.0
    return 2 * trouvees / (n_extrait + n_attendu)


@dataclass(frozen=True)
class NotesOffre:
    """Notes d'une offre, chacune entre 0 et 1. `importance` vaut `None`
    quand aucune techno n'a été trouvée : elle est sans objet et ne compte
    pas dans les moyennes de l'offre."""

    technos: float
    importance: float | None
    langues: float
    seniorite: float
    domaine: float
    role: float

    def par_champ(self) -> dict[str, float | None]:
        return {
            "technos": self.technos,
            "importance": self.importance,
            "langues": self.langues,
            "seniorite": self.seniorite,
            "domaine": self.domaine,
            "role": self.role,
        }

    @property
    def note_technos(self) -> float:
        """Sur 10 : moyenne du F1 des technos et de l'importance."""
        return _sur_dix([self.technos, self.importance])

    @property
    def note_globale(self) -> float:
        """Sur 10 : moyenne des six champs, à poids égaux."""
        return _sur_dix(list(self.par_champ().values()))


NOTES_ECHEC = NotesOffre(
    technos=0.0, importance=0.0, langues=0.0, seniorite=0.0, domaine=0.0, role=0.0
)


def _sur_dix(valeurs: list[float | None]) -> float:
    presentes = [v for v in valeurs if v is not None]
    return 10 * sum(presentes) / len(presentes)


def part_importance_juste(n_trouvees: int, n_fausses: int) -> float | None:
    if n_trouvees == 0:
        return None
    return (n_trouvees - n_fausses) / n_trouvees
