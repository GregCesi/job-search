"""Tests EXE-232, critères 1 et 2 — le vrai Chromium de Playwright, sans fenêtre,
sur des pages servies par la machine (127.0.0.1). Aucun site n'est appelé.

Une page répond d'abord 403 avec le titre « Un instant… ». Le lecteur de la
vérification est celui de `ouvrir_lecteur`, sur une copie du fichier de règles
dont le délai laissé à une page refusée est posé par le test. Le programme est
simulé, refusé (403) ; le garde-fou du navigateur de tests/conftest.py est levé
ici seulement. La vérification tourne dans un fil à elle, comme dans l'API.
"""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from orchestrator.job_search.parcours import reseau, service
from tests import test_exe227_navigateur_lecture as t227

CONTROLE = (
    "<html><head><title>Un instant…</title>"
    "{script}</head><body>Vérification en cours</body></html>"
)
RECHARGER = "<script>setTimeout(function () { location.reload(); }, 1000);</script>"
ANNONCE = "<html><head><title>Développeur Python</title></head><body>Postulez ici</body></html>"


class _Page(BaseHTTPRequestHandler):
    demandes: dict[str, int] = {}

    def do_GET(self) -> None:  # noqa: N802 — nom imposé par http.server
        n = self.demandes.get(self.path, 0) + 1
        self.demandes[self.path] = n
        if self.path == "/bascule" and n > 1:
            code, corps = 200, ANNONCE
        elif self.path == "/bascule":
            code, corps = 403, CONTROLE.format(script=RECHARGER)
        elif self.path == "/bloquee":
            code, corps = 403, CONTROLE.format(script="")
        else:
            code, corps = 404, ""
        donnees = corps.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(donnees)))
        self.end_headers()
        self.wfile.write(donnees)

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def serveur():
    _Page.demandes = {}
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    fil = threading.Thread(target=srv.serve_forever, daemon=True)
    fil.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def chromium(monkeypatch):
    """Le vrai lancement, toujours sans fenêtre ; le programme est refusé (403)."""
    monkeypatch.setattr(reseau, "lancer", lambda visible: reseau.lancer_chromium(False))
    monkeypatch.setattr(
        reseau, "lire", lambda adresse: reseau.Reponse([(adresse, 403)], "")
    )
    monkeypatch.setattr(reseau, "attendre", lambda secondes: None)


def _lire(adresse: str) -> tuple[object, float]:
    """Les essais de la page par le lecteur d'une vérification, dans un fil à eux ;
    rend le dernier essai et la durée de la lecture au navigateur."""
    sortie: dict = {}

    def _faire() -> None:
        lecteur = service.ouvrir_lecteur()
        try:
            debut = time.monotonic()
            sortie["essai"] = lecteur.demander_page(adresse)
            sortie["duree"] = time.monotonic() - debut
        except BaseException as exc:  # rendu au test, qui l'affiche
            sortie["erreur"] = exc
        finally:
            lecteur.fermer()

    fil = threading.Thread(target=_faire)
    fil.start()
    fil.join(120)
    assert not fil.is_alive(), "la lecture n'a pas fini en 120 s"
    assert "erreur" not in sortie, sortie.get("erreur")
    return sortie["essai"], sortie["duree"]


def _code_et_texte(essai) -> tuple[int, str]:
    assert essai.moyen == "navigateur", essai
    assert essai.reponse is not None, "le navigateur n'a rendu aucune page"
    return essai.reponse.chaine[-1][1], essai.reponse.texte


def test_critere_1_page_qui_laisse_passer(serveur, chromium, tmp_path, monkeypatch):
    t227.poser_listes(
        tmp_path,
        monkeypatch,
        fenetre_visible=[],
        a_la_main=[],
        attente_controle_secondes=5,
    )
    essai, _ = _lire(f"{serveur}/bascule")
    code, texte = _code_et_texte(essai)
    assert code == 200
    assert "Postulez ici" in texte


def test_critere_2_page_qui_ne_change_pas(serveur, chromium, tmp_path, monkeypatch):
    t227.poser_listes(
        tmp_path,
        monkeypatch,
        fenetre_visible=[],
        a_la_main=[],
        attente_controle_secondes=2,
    )
    essai, duree = _lire(f"{serveur}/bloquee")
    code, texte = _code_et_texte(essai)
    assert code == 403
    assert "Un instant" in texte
    assert duree >= 2.0, f"lue en {duree:.2f} s, sans attendre son délai"
    assert duree < 10.0, f"lue en {duree:.2f} s, bien au-delà de son délai"
