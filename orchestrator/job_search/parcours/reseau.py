"""Le seul point d'appel réseau du parcours de candidature (EXE-217, H9).

Deux façons de lire une page, et rien d'autre ne part vers un site : ni
formulaire, ni compte, ni clic, ni saisie.

- Le programme (`lire`) : GET, redirections suivies, délai de 15 secondes, avec
  les en-têtes d'un navigateur ordinaire (EXE-227, H3). Une panne réseau lève une
  `requests.exceptions.RequestException`, que le parcours note « injoignable ».
- Le navigateur (`lancer`, EXE-227) : Chromium de Playwright, sans fenêtre ou avec
  une fenêtre visible. Il ouvre l'adresse, attend le chargement du document,
  30 secondes au plus, et rend le code de la réponse principale, l'adresse
  d'arrivée et le texte de la page. Aucun déguisement : pas de greffon furtif, pas
  d'empreinte modifiée, pas de proxy, pas de cookie posé.

La suite de tests remplace `lire` par un refus et `lancer` par un navigateur
impossible à lancer (tests/conftest.py) : un test qui ne simule pas ses réponses
échoue au lieu d'appeler un site.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import requests

DELAI_SECONDES = 15
DELAI_NAVIGATEUR_MS = 30_000

ENTETES = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "fr-BE,fr;q=0.9,en;q=0.8",
}


@dataclass(frozen=True)
class Reponse:
    """Les adresses traversées (redirections comprises) avec leur code, et le
    texte de la dernière."""

    chaine: list[tuple[str, int]]
    texte: str


def envoyer_get(adresse: str) -> Reponse:
    resp = requests.get(
        adresse, headers=ENTETES, allow_redirects=True, timeout=DELAI_SECONDES
    )
    chaine = [(h.url, h.status_code) for h in resp.history]
    chaine.append((resp.url, resp.status_code))
    return Reponse(chaine=chaine, texte=resp.text)


class Chromium:
    """Un Chromium de Playwright ouvert pour une vérification. Chaque page s'ouvre
    dans un contexte neuf, sans cookie, et se ferme après lecture."""

    def __init__(self, visible: bool) -> None:
        from playwright.sync_api import sync_playwright

        self._pilote = sync_playwright().start()
        try:
            self._nav = self._pilote.chromium.launch(headless=not visible)
        except Exception:
            self._pilote.stop()
            raise

    def lire(self, adresse: str) -> Reponse:
        page = self._nav.new_page()
        try:
            rep = page.goto(adresse, wait_until="load", timeout=DELAI_NAVIGATEUR_MS)
            if rep is None:
                raise RuntimeError(f"aucune réponse principale : {adresse}")
            return Reponse(chaine=[(page.url, rep.status)], texte=page.content())
        finally:
            page.close()

    def fermer(self) -> None:
        try:
            self._nav.close()
        finally:
            self._pilote.stop()


def lancer_chromium(visible: bool) -> Chromium:
    return Chromium(visible)


lire = envoyer_get
lancer = lancer_chromium
attendre = time.sleep
