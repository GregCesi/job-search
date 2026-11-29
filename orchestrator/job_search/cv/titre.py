"""Titre du CV tiré de l'intitulé de l'offre (EXE-230) — calcul Python pur.

Le nettoyage ne retire que le bruit certain : ce qui suit un « | » et le suffixe
H/F (`clean_title`, inchangé), puis toute parenthèse, les marques de genre, et les
morceaux de l'intitulé qui sont le lieu, le nom de l'entreprise ou une date. Une
spécialité, un secteur ou un mot inconnu restent : les retirer est le travail du
modèle de titre (cv/titre_modele.py), qui ne part que du rejeu lancé à la main.

Seule correction d'orthographe : « full stack » s'écrit « Full-Stack ».
"""

from __future__ import annotations

import html as html_lib
import re
import unicodedata
from collections.abc import Iterable

from orchestrator.job_search.cv.skills import clean_title
from orchestrator.job_search.matching.profile import Profile

_PARENTHESE = re.compile(r"\([^()]*\)")
_GENRE = re.compile(r"(?<![\w/])(?:M/F/X|M/V/X|H/F|F/H|M/F)(?![\w/])", re.IGNORECASE)
_EUSE = re.compile(r"/euse\b", re.IGNORECASE)
# Séparateurs de morceaux : tiret (trait d'union, demi-cadratin, cadratin) entouré
# d'espaces, ou virgule suivie d'une espace. Un tiret en fin d'intitulé, laissé par
# une marque retirée, sépare aussi. Une barre oblique ne coupe jamais.
_SEPARATEUR = re.compile(r"(\s+[-–—](?:\s+|$)|,\s+)")
_FULL_STACK = re.compile(r"\b(full)(?:\s+|-)?stack\b", re.IGNORECASE)
_ESPACES = re.compile(r"\s+")
_ROLE = re.compile(r'<div class="role">(.*?)</div>', re.DOTALL)

_MOIS = frozenset(
    {
        "janvier",
        "fevrier",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "aout",
        "septembre",
        "octobre",
        "novembre",
        "decembre",
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    }
)
_ANNEE = re.compile(r"^\d{4}$")


def _norme(texte: str) -> str:
    """Casse et accents ignorés, espaces réduites."""
    decompose = unicodedata.normalize("NFKD", texte)
    sans_accent = "".join(c for c in decompose if not unicodedata.combining(c))
    return _ESPACES.sub(" ", sans_accent.casefold()).strip()


def mots_lieu(profile: Profile) -> list[str]:
    """Les mots de lieu du profil : ceux de toutes ses zones."""
    return [kw for zone in profile.zones.values() for kw in zone.keywords]


def _est_date(morceau: str) -> bool:
    mots = morceau.split()
    return bool(mots) and all(m in _MOIS or _ANNEE.match(m) for m in mots)


def _morceau_tombe(
    morceau: str, entreprise: str, lieu: str, lieux_profil: set[str]
) -> bool:
    m = _norme(morceau)
    if not m:
        return True
    if entreprise and m == entreprise:
        return True
    if len(m) >= 3 and m in lieu:
        return True
    return m in lieux_profil or _est_date(m)


def _recoller(texte: str, entreprise: str, lieu: str, lieux_profil: set[str]) -> str:
    parties = _SEPARATEUR.split(texte)
    morceaux = [("", parties[0])] + [
        (parties[i], parties[i + 1]) for i in range(1, len(parties) - 1, 2)
    ]
    gardes = [
        (sep, morceau)
        for sep, morceau in morceaux
        if not _morceau_tombe(morceau, entreprise, lieu, lieux_profil)
    ]
    sortie = ""
    for rang, (sep, morceau) in enumerate(gardes):
        if rang:
            tiret = sep.strip()
            sortie += ", " if tiret == "," else f" {tiret} "
        sortie += morceau.strip()
    return sortie


def _full_stack(m: re.Match) -> str:
    return "Full-Stack" if m.group(1)[0].isupper() else "full-stack"


def _capitales(texte: str) -> str:
    if any(c.islower() for c in texte):
        return texte
    return " ".join(mot[:1].upper() + mot[1:].lower() for mot in texte.split(" "))


def nettoyer_titre(
    intitule: str,
    entreprise: str | None,
    lieu: str | None,
    lieux_profil: Iterable[str],
) -> str:
    """Titre du CV tiré de l'intitulé, règles (a) à (h) de la fiche EXE-230, H3."""
    texte = clean_title(intitule or "")
    texte = _PARENTHESE.sub("", texte)
    texte = _GENRE.sub("", texte)
    texte = _EUSE.sub("", texte)
    texte = _ESPACES.sub(" ", texte).strip()
    texte = _recoller(
        texte,
        _norme(entreprise or ""),
        _norme(lieu or ""),
        {_norme(mot) for mot in lieux_profil if mot.strip()},
    )
    texte = _FULL_STACK.sub(_full_stack, texte)
    texte = _capitales(texte)
    texte = _ESPACES.sub(" ", texte).strip()
    return texte or (intitule or "").strip()


def titre_affiche(cv_html: str | None) -> str | None:
    """Titre que le CV affiche (élément de classe « role »), texte déséchappé."""
    if not cv_html:
        return None
    m = _ROLE.search(cv_html)
    return html_lib.unescape(m.group(1)).strip() if m else None
