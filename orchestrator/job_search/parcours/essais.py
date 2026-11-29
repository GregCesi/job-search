"""Les trois essais de lecture d'une page suivie après la source (EXE-227, H3).

Premier essai : le programme. Un refus (401, 403 ou pas de réponse) lance le
deuxième : le navigateur sans fenêtre. Un refus encore, et pour un site de la liste
`fenetre_visible` seulement, lance le troisième : le navigateur à fenêtre visible ;
l'entrée « * » de cette liste désigne tout site (EXE-232). Une page d'un site de la
liste `a_la_main` ne se lit qu'au programme. Toute autre réponse (429, 500…)
arrête les essais : ce n'est pas un refus. Chaque offre passe par ses propres
essais : un refus sur une offre ne fait sauter aucun essai d'une autre.

Un navigateur laisse à une page refusée le délai `attente_controle_secondes` pour
rendre d'elle-même une autre réponse (`reseau.Chromium`, EXE-232).

Chaque essai lit la page une fois. Un navigateur n'est lancé qu'au premier besoin,
une fois par vérification et par mode, et fermé à la fin (`Navigateurs.fermer`).
Un navigateur qui ne se lance pas, ou une page qui ne lui répond pas, n'arrête pas
la vérification : l'essai compte comme un refus. Un navigateur qui ne se lance pas
est rendu par `Navigateurs.impossibles`, que GET /verification montre (EXE-231).

Les deux listes, le délai et les phrases d'un contrôle anti-robot vivent dans
profiles/a_postuler.yaml (section `parcours`) : aucun nom de site ni aucune phrase
n'est écrit ici.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from orchestrator.job_search.parcours import reseau

NAVIGATEUR = "navigateur"
NAVIGATEUR_VISIBLE = "navigateur visible"

CODES_REFUS = reseau.CODES_REFUS
TOUT_SITE = "*"


@dataclass(frozen=True)
class Listes:
    """Les sites lus avec une fenêtre visible, ceux laissés à la main, le délai
    laissé à une page refusée et les phrases d'un contrôle anti-robot (EXE-232).
    Les noms gardent leur écriture du fichier ; ils se comparent sans casse."""

    fenetre_visible: tuple[str, ...] = ()
    a_la_main: tuple[str, ...] = ()
    attente_secondes: float = 0
    phrases_controle: tuple[str, ...] = ()


def _noms(valeur: object) -> tuple[str, ...]:
    if not isinstance(valeur, list):
        return ()
    return tuple(str(n).strip() for n in valeur if str(n).strip())


def _secondes(valeur: object) -> float:
    try:
        return max(float(valeur), 0.0)
    except (TypeError, ValueError):
        return 0.0


def charger_listes(chemin: str | Path) -> Listes:
    """Lève OSError si le fichier est illisible, yaml.YAMLError s'il est mal formé."""
    data = yaml.safe_load(Path(chemin).read_text(encoding="utf-8")) or {}
    parcours = data.get("parcours") or {}
    return Listes(
        fenetre_visible=_noms(parcours.get("fenetre_visible")),
        a_la_main=_noms(parcours.get("a_la_main")),
        attente_secondes=_secondes(parcours.get("attente_controle_secondes")),
        phrases_controle=_noms(parcours.get("phrases_controle")),
    )


def nom_du_site(hote: str, noms: tuple[str, ...]) -> str | None:
    """Le nom de la liste dont est l'hôte, tel qu'il y est écrit : l'hôte est ce
    nom, ou finit par un point suivi de ce nom ; « * » vaut pour tout hôte."""
    hote = hote.casefold()
    for nom in noms:
        n = nom.casefold()
        if n == TOUT_SITE or hote == n or hote.endswith("." + n):
            return nom
    return None


def du_site(hote: str, noms: tuple[str, ...]) -> bool:
    return nom_du_site(hote, noms) is not None


@dataclass(frozen=True)
class Essai:
    """Ce qu'un essai a rendu : la réponse, ou None sans réponse, et le moyen de
    lecture quand c'est un navigateur. Pour les essais d'une page (EXE-232) : le
    nom de la liste « à la main » qui a retenu les navigateurs, et si l'un d'eux
    n'a pas pu être lancé."""

    reponse: reseau.Reponse | None
    moyen: str | None = None
    a_la_main: str | None = None
    impossible: bool = False

    @property
    def refus(self) -> bool:
        return self.reponse is None or self.reponse.chaine[-1][1] in CODES_REFUS


class Navigateurs:
    """Les navigateurs d'une vérification, un par mode, lancés au premier besoin."""

    def __init__(self, attente_secondes: float = 0) -> None:
        self.attente_secondes = attente_secondes
        self._ouverts: dict[str, object] = {}
        self._impossibles: set[str] = set()

    def _ouvrir(self, moyen: str):
        if moyen in self._ouverts:
            return self._ouverts[moyen]
        if moyen in self._impossibles:
            return None
        try:
            nav = reseau.lancer(moyen == NAVIGATEUR_VISIBLE)
        except Exception as exc:  # Chromium absent ou cassé : la vérification continue
            print(f"[parcours] {moyen} : lancement impossible ({exc})")
            self._impossibles.add(moyen)
            return None
        if isinstance(nav, reseau.Chromium):
            nav.attente_secondes = self.attente_secondes
        self._ouverts[moyen] = nav
        return nav

    def lire(self, moyen: str, adresse: str) -> Essai | None:
        """L'essai du navigateur, ou None s'il n'a pas pu être lancé."""
        nav = self._ouvrir(moyen)
        if nav is None:
            return None
        try:
            return Essai(nav.lire(adresse), moyen)
        except Exception as exc:  # délai dépassé ou page plantée : pas de réponse
            print(f"[parcours] {moyen} : {adresse} sans réponse ({exc})")
            return Essai(None, moyen)

    def impossibles(self) -> list[str]:
        """Les modes qui n'ont pas pu être lancés, sans fenêtre d'abord."""
        return [m for m in (NAVIGATEUR, NAVIGATEUR_VISIBLE) if m in self._impossibles]

    def fermer(self) -> None:
        """Ferme les navigateurs, puis le pilote qu'ils partagent (EXE-231)."""
        for moyen, nav in self._ouverts.items():
            try:
                nav.fermer()
            except Exception as exc:  # un navigateur mal fermé n'arrête rien
                print(f"[parcours] {moyen} : fermeture en échec ({exc})")
        self._ouverts.clear()
        try:
            reseau.arreter_pilote()
        except Exception as exc:  # un pilote mal arrêté n'arrête rien
            print(f"[parcours] pilote du navigateur : arrêt en échec ({exc})")


def moyens(hote: str, listes: Listes) -> tuple[str, ...]:
    """Les navigateurs à essayer après un refus du programme, dans l'ordre."""
    if du_site(hote, listes.a_la_main):
        return ()
    if du_site(hote, listes.fenetre_visible):
        return (NAVIGATEUR, NAVIGATEUR_VISIBLE)
    return (NAVIGATEUR,)
