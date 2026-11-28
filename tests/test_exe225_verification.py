"""Tests EXE-225 — l'avancement d'une vérification, rendu par GET /verification.

Aucun site n'est appelé et rien n'attend pour de vrai : le point d'appel réseau du
parcours (`parcours.reseau.lire`) et `check_url` sont simulés, comme dans
tests/test_exe223_verifier_tout.py, dont ce fichier reprend la base. L'horloge de
la vérification est simulée. Pour observer une vérification en cours, le test la
lance dans un fil à part et retient la lecture d'une offre jusqu'à ce qu'il ait
fini d'observer.

Base des critères 2 à 13 : « vérifier tout » sur 4 offres, dans cet ordre : une
ligne de « À postuler » dont l'annonce est fermée, une ligne de « À étudier »
ouverte, une candidature envoyée ouverte, une candidature envoyée non vérifiable.
"""

from __future__ import annotations

import importlib
import threading
from datetime import datetime, timezone

import pytest

import api.cascade as cascade
from orchestrator.job_search.expiration import service as expiration_service
from tests import test_exe223_verifier_tout as t223

_profil = t223._profil
_codes_url = t223._codes_url
client = t223.client

ATTENTE_MAX = 30


# --- Le réseau, avec des lectures retenues ---------------------------------


class Toile(t223.Toile):
    """La toile d'EXE-223 ; une adresse retenue bloque sa lecture jusqu'à ce que
    le test la relâche."""

    def __init__(self) -> None:
        super().__init__()
        self.portes: dict[str, tuple[threading.Event, threading.Event]] = {}

    def retenir(self, adresse: str) -> None:
        self.portes[adresse] = (threading.Event(), threading.Event())

    def atteinte(self, adresse: str) -> None:
        assert self.portes[adresse][0].wait(ATTENTE_MAX), adresse

    def relacher(self, adresse: str) -> None:
        self.portes[adresse][1].set()

    def tout_relacher(self) -> None:
        for _, relache in self.portes.values():
            relache.set()

    def __call__(self, adresse: str):
        porte = self.portes.get(adresse)
        if porte is not None:
            porte[0].set()
            porte[1].wait(ATTENTE_MAX)
        return super().__call__(adresse)


@pytest.fixture
def toile(monkeypatch):
    t = Toile()
    reseau = importlib.import_module("orchestrator.job_search.parcours.reseau")
    monkeypatch.setattr(reseau, "lire", t)
    monkeypatch.setattr(reseau, "attendre", lambda secondes: None)
    yield t
    t.tout_relacher()


class Horloge:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def horloge(monkeypatch):
    """L'horloge simulée, et un avancement neuf pour chaque test."""
    h = Horloge()
    try:
        avancement = importlib.import_module(
            "orchestrator.job_search.expiration.avancement"
        )
        verification = importlib.import_module("api.verification")
    except ModuleNotFoundError:  # code d'avant le ticket : rien à remplacer
        return h
    monkeypatch.setattr(avancement, "horloge", h)
    monkeypatch.setattr(verification, "AVANCEMENT", avancement.Avancement())
    return h


@pytest.fixture(autouse=True)
def _sans_pieces(monkeypatch):
    """Retenir (critère 10) ne lance aucune pièce : rien n'appelle de modèle."""

    async def _noop(offer_id):
        return None

    monkeypatch.setattr(cascade, "launch_pieces", _noop)


# --- Lancer et lire ---------------------------------------------------------


class Lancement:
    """Une demande de vérification, dans un fil à part."""

    def __init__(self, client, corps: dict) -> None:
        self.reponse = None
        self.erreur: BaseException | None = None
        self._fil = threading.Thread(target=self._lancer, args=(client, corps))
        self._fil.start()

    def _lancer(self, client, corps: dict) -> None:
        try:
            self.reponse = client.post("/offers/check-expirations", json=corps)
        except BaseException as exc:  # l'erreur est relue par le test
            self.erreur = exc

    def fin(self) -> None:
        self._fil.join(ATTENTE_MAX)
        assert not self._fil.is_alive()


def _verification(client) -> dict:
    r = client.get("/verification")
    assert r.status_code == 200, r.text
    return r.json()


def _url(oid: int) -> str:
    return f"https://exemple.be/offre/{_compteur_url[oid]}"


_compteur_url: dict[int, int] = {}


def _offre(**autres) -> int:
    oid = t223._offre(**autres)
    _compteur_url[oid] = t223._compteur["n"]
    return oid


class Base:
    def __init__(self, toile: Toile, premiere_ouverte: bool = False) -> None:
        self.postuler = _offre(titre="Développeur Laravel", entreprise="Sander")
        self.etudier = _offre(
            titre="Data scientist", entreprise="Datacorp", domaine="data_science"
        )
        self.envoyee = _offre(titre="Développeur Go", entreprise="Gopher")
        t223._etat(self.envoyee, "candidature_envoyee")
        self.muette = _offre(titre="Développeur Rust", entreprise="Ferris")
        t223._etat(self.muette, "candidature_envoyee")
        if not premiere_ouverte:
            toile.pages[_url(self.postuler)] = t223._rep(_url(self.postuler), "", 404)
        toile.pages[_url(self.muette)] = t223._rep(_url(self.muette), "", 500)
        self.ordre = [self.postuler, self.etudier, self.envoyee, self.muette]

    def url(self, rang: int) -> str:
        return _url(self.ordre[rang])


def _tout(client) -> None:
    r = client.post("/offers/check-expirations", json={"tout": True})
    assert r.status_code == 204, r.text


@pytest.fixture
def base(toile):
    return Base(toile)


@pytest.fixture
def en_cours(client, toile, base, horloge):
    """La vérification lancée, la lecture de la troisième offre retenue."""
    toile.retenir(base.url(2))
    lancement = Lancement(client, {"tout": True})
    toile.atteinte(base.url(2))
    yield lancement
    toile.tout_relacher()
    lancement.fin()


@pytest.fixture
def finie(client, toile, base, horloge):
    horloge.t = 0.0
    toile.retenir(base.url(3))
    lancement = Lancement(client, {"tout": True})
    toile.atteinte(base.url(3))
    horloge.t = 12.0
    toile.relacher(base.url(3))
    lancement.fin()
    assert lancement.reponse is not None and lancement.reponse.status_code == 204
    return _verification(client)


# --- L'avancement, côté API --------------------------------------------------


class TestPendant:
    def test_critere_01_aucune(self, client, horloge):
        assert _verification(client)["etat"] == "aucune"

    def test_critere_02_en_cours(self, client, en_cours):
        v = _verification(client)
        assert (v["etat"], v["total"], v["faites"]) == ("en cours", 4, 2)

    def test_critere_03_offre_en_cours(self, client, base, en_cours):
        assert _verification(client)["en_cours"] == {
            "id": base.envoyee,
            "titre": "Développeur Go",
            "entreprise": "Gopher",
        }

    def test_critere_04_composition(self, client, en_cours):
        v = _verification(client)
        assert v["composition"] == {
            "a_postuler": 1,
            "a_etudier": 1,
            "jumelles": 0,
            "candidatures": 2,
            "deja_traitees": 0,
        }
        assert sum(v["composition"].values()) == v["total"]

    def test_critere_05_jumelle_et_deja_traitee(self, client, toile, base, horloge):
        _offre(titre="Développeur Laravel", entreprise="Sander", jours=5)
        ecartee = _offre(titre="Développeur PHP", entreprise="Elephant")
        t223._etat(ecartee, "ecartee")
        toile.retenir(base.url(2))
        lancement = Lancement(client, {"tout": True})
        toile.atteinte(base.url(2))
        try:
            v = _verification(client)
            assert v["total"] == 6
            assert v["composition"]["jumelles"] == 1
            assert v["composition"]["deja_traitees"] == 1
            assert sum(v["composition"].values()) == 6
        finally:
            toile.tout_relacher()
            lancement.fin()

    def test_critere_06_deja_verifiees(self, client, base, en_cours):
        assert _verification(client)["verifiees"] == [
            {
                "id": base.etudier,
                "titre": "Data scientist",
                "entreprise": "Datacorp",
                "resultat": "ouverte",
            },
            {
                "id": base.postuler,
                "titre": "Développeur Laravel",
                "entreprise": "Sander",
                "resultat": "fermée",
            },
        ]

    def test_critere_07_temps_restant_vide(self, client, horloge, en_cours):
        horloge.t = 6.0
        v = _verification(client)
        assert v["faites"] == 2
        assert v["secondes_restantes"] is None

    def test_critere_08_temps_restant(self, client, toile, base, horloge):
        horloge.t = 0.0
        toile.retenir(base.url(3))
        lancement = Lancement(client, {"tout": True})
        toile.atteinte(base.url(3))
        try:
            horloge.t = 6.0
            v = _verification(client)
            assert v["faites"] == 3
            assert v["secondes_restantes"] == 2
        finally:
            toile.tout_relacher()
            lancement.fin()

    def test_critere_09_premiere_deja_lue(self, client, base, en_cours):
        r = client.get(f"/offers/{base.postuler}/parcours")
        assert r.json()["etat"] == "lu"

    def test_critere_10_retenir_pendant(self, client, en_cours):
        autre = _offre(titre="Développeur Elixir", entreprise="Beam")
        r = client.post(f"/offers/{autre}/geste", json={"geste": "retenir"})
        assert r.status_code == 200, r.text


class TestFin:
    def test_critere_11_terminee(self, client, finie):
        assert (finie["etat"], finie["faites"], finie["total"]) == ("terminée", 4, 4)
        assert finie["duree_secondes"] == 12

    def test_critere_12_quatre_resultats(self, client, base, finie):
        assert [(o["id"], o["resultat"]) for o in finie["verifiees"]] == [
            (base.muette, "non vérifiable"),
            (base.envoyee, "ouverte"),
            (base.etudier, "ouverte"),
            (base.postuler, "fermée"),
        ]

    def test_critere_13_nouvelles_sorties(self, client, finie):
        assert finie["nouvelles_sorties"] == 1

    def test_critere_13_aucune_sortie(self, client, toile, horloge):
        Base(toile, premiere_ouverte=True)
        _tout(client)
        assert _verification(client)["nouvelles_sorties"] == 0

    def test_critere_14_par_identifiants(self, client, toile, horloge):
        a = _offre(titre="Développeur Java", entreprise="Duke")
        b = _offre(titre="Développeur Kotlin", entreprise="Jet")
        r = client.post("/offers/check-expirations", json={"offer_ids": [a, b]})
        assert r.status_code == 204, r.text
        v = _verification(client)
        assert v["total"] == 2
        assert v["composition"] is None
        assert [o["id"] for o in v["verifiees"]] == [b, a]

    def test_critere_15_seconde_demande_409(self, client, toile, base, en_cours):
        r = client.post("/offers/check-expirations", json={"tout": True})
        assert r.status_code == 409
        toile.tout_relacher()
        en_cours.fin()
        assert en_cours.reponse is not None and en_cours.reponse.status_code == 204
        v = _verification(client)
        assert (v["etat"], v["faites"]) == ("terminée", 4)

    def test_critere_16_interrompue(self, client, toile, base, horloge, monkeypatch):
        panne = {"une_fois": True}

        def _check(url):
            if url == base.url(2) and panne["une_fois"]:
                panne["une_fois"] = False
                raise RuntimeError("panne du lecteur")
            return 200, datetime.now(timezone.utc).isoformat()

        monkeypatch.setattr(expiration_service, "check_url", _check)
        lancement = Lancement(client, {"tout": True})
        lancement.fin()
        v = _verification(client)
        assert v["etat"] == "interrompue"
        assert "panne du lecteur" in (v["erreur"] or "")
        assert [o["id"] for o in v["verifiees"]] == [base.etudier, base.postuler]
        _tout(client)
        assert _verification(client)["etat"] == "terminée"
