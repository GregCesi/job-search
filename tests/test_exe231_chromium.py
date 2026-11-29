"""Tests EXE-231, critères 1 et 2 — le vrai Chromium de Playwright, sur des pages
servies par la machine (127.0.0.1). Aucun site n'est appelé, aucune fenêtre ne
s'ouvre : le navigateur « à fenêtre » est lancé sans fenêtre pour ces tests, ce
qui se prouve étant que les deux navigateurs vivent ensemble.

Le garde-fou de conftest.py (`_parcours_sans_navigateur`) est levé ici seulement.
La vérification tourne dans un fil à elle, comme dans l'API : aucun pilote
Playwright d'un autre test n'y est ouvert.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from orchestrator.job_search.parcours import essais, reseau

PAGES = {
    "/sans": "<html><title>Page sans fenêtre</title><body>Lue sans fenêtre</body></html>",
    "/visible": "<html><title>Page visible</title><body>Lue à fenêtre</body></html>",
}


class _Page(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 — nom imposé par http.server
        corps = PAGES.get(self.path)
        if corps is None:
            self.send_response(404)
            self.end_headers()
            return
        donnees = corps.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(donnees)))
        self.end_headers()
        self.wfile.write(donnees)

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def serveur():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    fil = threading.Thread(target=srv.serve_forever, daemon=True)
    fil.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def chromium(monkeypatch):
    """Le vrai lancement, toujours sans fenêtre."""
    monkeypatch.setattr(reseau, "lancer", lambda visible: reseau.lancer_chromium(False))


def _dans_un_fil(travail) -> dict:
    sortie: dict = {}

    def _faire() -> None:
        try:
            sortie["resultat"] = travail()
        except BaseException as exc:  # rendu au test, qui l'affiche
            sortie["erreur"] = exc

    fil = threading.Thread(target=_faire)
    fil.start()
    fil.join(120)
    assert not fil.is_alive(), "la vérification n'a pas fini en 120 s"
    assert "erreur" not in sortie, sortie.get("erreur")
    return sortie["resultat"]


def _verification(adresses: list[tuple[str, str]]):
    navs = essais.Navigateurs()
    try:
        return [navs.lire(moyen, adresse) for moyen, adresse in adresses]
    finally:
        navs.fermer()


def _code_et_texte(essai) -> tuple[int, str]:
    assert essai is not None, "le navigateur n'a pas été lancé"
    assert essai.reponse is not None, "le navigateur n'a rendu aucune page"
    return essai.reponse.chaine[-1][1], essai.reponse.texte


def test_critere_1_deux_navigateurs_dans_une_verification(serveur, chromium):
    lus = _dans_un_fil(
        lambda: _verification(
            [
                (essais.NAVIGATEUR, f"{serveur}/sans"),
                (essais.NAVIGATEUR_VISIBLE, f"{serveur}/visible"),
            ]
        )
    )
    code, texte = _code_et_texte(lus[0])
    assert code == 200
    assert "Lue sans fenêtre" in texte
    code, texte = _code_et_texte(lus[1])
    assert code == 200
    assert "Lue à fenêtre" in texte


def test_critere_2_deux_verifications_de_suite(serveur, chromium):
    def _deux():
        premiere = _verification([(essais.NAVIGATEUR, f"{serveur}/sans")])
        seconde = _verification([(essais.NAVIGATEUR, f"{serveur}/visible")])
        return premiere, seconde

    lus1, lus2 = _dans_un_fil(_deux)
    code, texte = _code_et_texte(lus1[0])
    assert code == 200
    assert "Lue sans fenêtre" in texte
    assert lus2[0] is not None, (
        "la seconde vérification trouve un navigateur impossible"
    )
    code, texte = _code_et_texte(lus2[0])
    assert code == 200
    assert "Lue à fenêtre" in texte
