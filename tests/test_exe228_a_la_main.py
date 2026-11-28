"""Tests EXE-228 — les offres que la machine n'a pas pu lire, à vérifier à la main.

GET /verification/a-la-main rend les offres du périmètre de « vérifier tout » dont
la dernière lecture est « non vérifiable », qui ont une adresse à ouvrir, et
qu'aucun de mes verdicts en vigueur ne couvre. POST
/offers/{id}/verification-a-la-main garde mon verdict, « ouverte » ou « fermée ».

Aucun site n'est appelé : le point d'appel réseau du parcours et `check_url` sont
simulés, comme dans tests/test_exe223_verifier_tout.py, dont ce fichier reprend la
base. L'horloge des verdicts à la main est simulée (critères 12 et 13).

Base des critères, après « vérifier tout » : P, une ligne de « À postuler » non
vérifiable dont la page de fin est connue ; E, une ligne de « À étudier » non
vérifiable dont la fin est inconnue ; C, une candidature envoyée non vérifiable,
page de fin connue ; M, une ligne de « À postuler » dont la fin est un mail ; O,
une ligne de « À postuler » ouverte.
"""

from __future__ import annotations

import importlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import requests

from tests import test_exe223_verifier_tout as t223

_profil = t223._profil
_codes_url = t223._codes_url
client = t223.client

CONSTATE = "constaté par moi"
NON_VERIFIABLE = "non vérifiable"


def _adresse(nom: str) -> str:
    return f"https://exemple.be/annonce/{nom}"


FIN_P = "https://carrieres.exemple.be/postuler/laravel"
FIN_C = "https://carrieres.exemple.be/postuler/go"


# --- Le réseau et l'horloge -------------------------------------------------


class Toile(t223.Toile):
    """La toile d'EXE-223 ; une adresse coupée ne répond pas (erreur réseau)."""

    def __init__(self) -> None:
        super().__init__()
        self.coupees: set[str] = set()

    def __call__(self, adresse: str):
        if adresse in self.coupees:
            self.demandes.append(adresse)
            raise requests.exceptions.ConnectionError(f"coupée : {adresse}")
        return super().__call__(adresse)


@pytest.fixture
def toile(monkeypatch) -> Toile:
    t = Toile()
    reseau = importlib.import_module("orchestrator.job_search.parcours.reseau")
    monkeypatch.setattr(reseau, "lire", t)
    monkeypatch.setattr(reseau, "attendre", lambda secondes: None)
    return t


class Horloge:
    def __init__(self) -> None:
        self.maintenant = datetime.now(timezone.utc)

    def __call__(self) -> datetime:
        return self.maintenant

    def avancer(self, jours: int) -> None:
        self.maintenant = self.maintenant + timedelta(days=jours)


@pytest.fixture
def horloge(monkeypatch) -> Horloge:
    """L'horloge des verdicts à la main ; sur le code d'avant, rien à remplacer."""
    h = Horloge()
    try:
        module = importlib.import_module("orchestrator.job_search.parcours.a_la_main")
    except ModuleNotFoundError:
        return h
    monkeypatch.setattr(module, "horloge", h)
    return h


# --- La base ------------------------------------------------------------------


@pytest.fixture
def base(client, toile, horloge):
    p = t223._offre(titre="Développeur Laravel", entreprise="Sander", url=_adresse("p"))
    e = t223._offre(
        titre="Data scientist",
        entreprise="Datacorp",
        domaine="data_science",
        url=_adresse("e"),
    )
    c = t223._offre(titre="Développeur Go", entreprise="Gopher", url=_adresse("c"))
    t223._etat(c, "candidature_envoyee")
    m = t223._offre(
        titre="Développeur Rust", entreprise="Ferris", url="mailto:jobs@ferris.be"
    )
    o = t223._offre(titre="Développeur PHP", entreprise="Elephant", url=_adresse("o"))
    toile.pages[_adresse("p")] = SimpleNamespace(
        chaine=[(_adresse("p"), 302), (FIN_P, 500)], texte=""
    )
    toile.pages[_adresse("c")] = SimpleNamespace(
        chaine=[(_adresse("c"), 302), (FIN_C, 500)], texte=""
    )
    toile.coupees.add(_adresse("e"))
    t223._tout(client)
    return SimpleNamespace(P=p, E=e, C=c, M=m, O=o, toile=toile, horloge=horloge)


# --- Lectures et gestes ---------------------------------------------------------


def _a_la_main(client) -> list[dict]:
    r = client.get("/verification/a-la-main")
    assert r.status_code == 200, r.text
    corps = r.json()
    assert corps["nombre"] == len(corps["offres"]), corps
    return corps["offres"]


def _ids_a_la_main(client) -> list[int]:
    return [o["id"] for o in _a_la_main(client)]


def _verdict(client, oid: int, verdict: str) -> None:
    r = client.post(f"/offers/{oid}/verification-a-la-main", json={"verdict": verdict})
    assert r.status_code == 204, r.text


def _date(valeur: str) -> datetime:
    return datetime.fromisoformat(valeur)


def _annonce(client, oid: int) -> dict:
    r = client.get("/suivi/annonces")
    assert r.status_code == 200, r.text
    trouvees = [a for a in r.json() if a["id"] == oid]
    assert len(trouvees) == 1, r.json()
    return trouvees[0]


# --- La liste --------------------------------------------------------------------


class TestListe:
    def test_critere_1_p_e_c(self, client, base):
        offres = {o["id"]: o for o in _a_la_main(client)}
        assert set(offres) == {base.P, base.E, base.C}
        attendu = {
            base.P: ("Développeur Laravel", "Sander", "À postuler"),
            base.E: ("Data scientist", "Datacorp", "À étudier"),
            base.C: ("Développeur Go", "Gopher", "candidature"),
        }
        for oid, (titre, entreprise, endroit) in attendu.items():
            o = offres[oid]
            assert (o["titre"], o["entreprise"], o["endroit"]) == (
                titre,
                entreprise,
                endroit,
            )

    def test_critere_2_adresses(self, client, base):
        offres = {o["id"]: o for o in _a_la_main(client)}
        assert offres[base.P]["adresse"] == FIN_P
        assert offres[base.E]["adresse"] == _adresse("e")

    def test_critere_3_mail_absent(self, client, base):
        assert t223._lu(client, base.M)["ouverture"] == NON_VERIFIABLE
        assert base.M not in _ids_a_la_main(client)

    def test_critere_4_ouverte_absente(self, client, base):
        assert t223._lu(client, base.O)["ouverture"] == "ouverte"
        assert base.O not in _ids_a_la_main(client)

    def test_critere_5_jamais_lue_et_ecartee(self, client, base):
        jamais = t223._offre(titre="Développeur Kotlin", entreprise="Jetbrains")
        assert jamais in t223._ids(client)
        ecartee = t223._offre(titre="Développeur Scala", entreprise="Typesafe")
        t223._etat(ecartee, "ecartee")
        t223._parcours(
            ecartee,
            ouverture=NON_VERIFIABLE,
            fin_adresse="https://exemple.be/fin/scala",
        )
        ids = _ids_a_la_main(client)
        assert jamais not in ids
        assert ecartee not in ids
        assert set(ids) == {base.P, base.E, base.C}


# --- Mon verdict -------------------------------------------------------------------


class TestFermee:
    def test_critere_6_p_sort_expiree(self, client, base):
        assert base.P in t223._ids(client)
        _verdict(client, base.P, "fermée")
        assert base.P not in t223._ids(client)
        r = client.get(f"/offers/{base.P}/a-postuler")
        assert r.json()["motif"] == "annonce expirée"

    def test_critere_7_sortie_constatee(self, client, base):
        _verdict(client, base.P, "fermée")
        s = t223._sortie(client, base.P)
        assert s["signe"] == CONSTATE
        assert _date(s["verifiee_le"]) == base.horloge.maintenant

    def test_critere_8_hors_liste(self, client, base):
        _verdict(client, base.P, "fermée")
        assert base.P not in _ids_a_la_main(client)

    def test_critere_9_candidature_fermee(self, client, base):
        etape_avant = client.get(f"/offers/{base.C}").json()["etape"]
        assert etape_avant is not None
        _verdict(client, base.C, "fermée")
        a = _annonce(client, base.C)
        assert a["ouverture"] == "fermée"
        assert a["signe"] == CONSTATE
        assert _date(a["verifiee_le"]) == base.horloge.maintenant
        assert t223._etat_stocke(base.C) == "candidature_envoyee"
        assert client.get(f"/offers/{base.C}").json()["etape"] == etape_avant


class TestOuverte:
    def test_critere_10_e_sans_marque(self, client, base):
        avant = t223._ligne(client, base.E, "a_etudier")
        assert NON_VERIFIABLE in avant["marques"]
        _verdict(client, base.E, "ouverte")
        ligne = t223._ligne(client, base.E, "a_etudier")
        assert NON_VERIFIABLE not in ligne["marques"]
        assert _date(ligne["verifiee_le"]) == base.horloge.maintenant

    def test_critere_11_hors_liste(self, client, base):
        _verdict(client, base.E, "ouverte")
        assert base.E not in _ids_a_la_main(client)

    def test_critere_12_trois_jours_apres(self, client, base):
        _verdict(client, base.E, "ouverte")
        base.horloge.avancer(3)
        t223._tout(client)
        assert t223._lu(client, base.E)["ouverture"] == NON_VERIFIABLE
        ligne = t223._ligne(client, base.E, "a_etudier")
        assert NON_VERIFIABLE not in ligne["marques"]
        assert base.E not in _ids_a_la_main(client)

    def test_critere_13_huit_jours_apres(self, client, base):
        _verdict(client, base.E, "ouverte")
        base.horloge.avancer(8)
        t223._tout(client)
        assert t223._lu(client, base.E)["ouverture"] == NON_VERIFIABLE
        ligne = t223._ligne(client, base.E, "a_etudier")
        assert NON_VERIFIABLE in ligne["marques"]
        assert base.E in _ids_a_la_main(client)

    def test_critere_14_machine_lit_fermee(self, client, base):
        _verdict(client, base.E, "ouverte")
        base.toile.coupees.discard(_adresse("e"))
        base.toile.pages[_adresse("e")] = t223._rep(_adresse("e"), "", 404)
        t223._tout(client)
        assert base.E not in t223._ids(client, file="a_etudier")
        assert t223._sortie(client, base.E)["signe"] == "page introuvable"


class TestApres:
    def test_critere_15_fermee_tient(self, client, base):
        _verdict(client, base.P, "fermée")
        r = client.post("/offers/check-expirations", json={"offer_ids": [base.P]})
        assert r.status_code == 204, r.text
        assert t223._lu(client, base.P)["ouverture"] == NON_VERIFIABLE
        assert base.P not in t223._ids(client)
        assert t223._sortie(client, base.P)["signe"] == CONSTATE

    def test_critere_16_remise(self, client, base):
        _verdict(client, base.P, "fermée")
        r = client.post(f"/offers/{base.P}/remise")
        assert r.status_code == 204, r.text
        assert base.P in t223._ids(client)
        assert "remise à la main" in t223._ligne(client, base.P)["marques"]

    def test_critere_17_ouverte_apres_fermee(self, client, base):
        _verdict(client, base.P, "fermée")
        assert base.P not in t223._ids(client)
        _verdict(client, base.P, "ouverte")
        assert base.P in t223._ids(client)
        assert NON_VERIFIABLE not in t223._ligne(client, base.P)["marques"]

    def test_critere_18_verdict_inconnu_et_offre_inconnue(self, client, base):
        r = client.post(
            f"/offers/{base.P}/verification-a-la-main", json={"verdict": "peut-être"}
        )
        assert r.status_code == 422, r.text
        r = client.post(
            "/offers/999999/verification-a-la-main", json={"verdict": "ouverte"}
        )
        assert r.status_code == 404, r.text

    def test_critere_19_offre_lue_par_la_machine(self, client, base):
        r = client.post(
            f"/offers/{base.O}/verification-a-la-main", json={"verdict": "fermée"}
        )
        assert r.status_code == 409, r.text
        assert base.O in t223._ids(client)
