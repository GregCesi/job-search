"""Lecture d'un parcours de candidature (EXE-217, H4) — de l'annonce au bout.

Départ : pour eures, le détail EURES ; pour actiris, la page de l'annonce ; pour
toute autre source, l'adresse de l'offre. Un lien vers une annonce EDITx se
poursuit par l'API d'EDITx. Toute autre adresse se demande par GET, redirections
suivies ; chaque adresse traversée fait un maillon, 8 au plus.

Aucun appel de modèle : seulement des lectures de pages, par le seul point d'appel
réseau (`reseau`). Une page suivie après la source que le site refuse au programme
se relit au navigateur (`essais`, EXE-227) ; EURES, l'API d'EDITx et la page
d'annonce d'Actiris ne se lisent qu'au programme. Ce qui n'est pas lu reste vide.

La lecture dit aussi si l'offre est encore ouverte (EXE-218) : ce que la source a
répondu et la page de fin sont jugés par `ouverture`. Un lien qui porte un
paramètre de suivi et renvoie vers une page sans le numéro de l'offre se relit
une fois sans ses paramètres, et c'est cette relecture qui est jugée (EXE-231).

Une page d'annonce ictjob se poursuit par son bouton (EXE-234) : la page
apply-external qu'il désigne, puis l'adresse écrite dans son script de renvoi.
Aucun autre site n'a son bouton suivi. Dans le doute, l'annonce reste la fin.

Une offre « non vérifiable » garde sa cause (EXE-232) : ce que la machine a reçu
pour cette offre à son dernier essai, jamais ce qu'une autre offre a reçu.
"""

from __future__ import annotations

import html
import json
import re
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from urllib.parse import urljoin, urlsplit

import requests

from orchestrator.job_search.parcours import essais, reseau
from orchestrator.job_search.parcours import ouverture as ouv
from orchestrator.job_search.parcours.adresses import (
    Suivi,
    est_accueil,
    nettoyer,
    porte_suivi,
    site,
)

INJOIGNABLE = "injoignable"

PAGE = "page"
MAIL = "mail"
FORMULAIRE = "formulaire"
ACCUEIL = "accueil"
INCONNUE = "inconnue"

MAX_MAILLONS = 8
PAUSE_SECONDES = 0.5

EURES_DETAIL = "https://europa.eu/eures/api/jv-searchengine/public/jv/id/{id}?lang=fr"
EDITX_API = "https://api.editx.eu/en/api/editx/job/{num}"
_EDITX_ANNONCE = re.compile(
    r"^https?://(?:www\.)?editx\.eu/[a-z]{2}/job/(\d+)(?:[/?#]|$)", re.IGNORECASE
)
_HREF = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_BLOC_ACTIRIS = "bloc-emploi__apply"
# EDITx répond 403 pour une annonce retirée, 404 pour un numéro inconnu (EXE-218, H3).
_EDITX_FERME = frozenset({403, 404, 410})
# Le bouton « Postuler » d'Actiris mène à son espace citoyen, jamais à l'employeur (H2).
_BOUTON_ACTIRIS = "my.actiris.brussels"
# Le bouton « Apply » d'ictjob (EXE-234, H1) : une page qui renvoie par script.
_ICTJOB = "ictjob.be"
_APPLY_EXTERNAL = "/apply-external"
_REMPLACE = re.compile(r'window\.location\.replace\(\s*"((?:[^"\\]|\\.)*)"\s*\)')

# Causes d'un « non vérifiable » (EXE-232, H3), dans l'ordre où elles priment.
CAUSE_MAIL = "candidature par mail"
CAUSE_INTROUVABLE = "lien de candidature introuvable"
CAUSE_EDITX = "EDITx ne le dit pas"
CAUSE_A_LA_MAIN = "site laissé à la main : {site}"
CAUSE_IMPOSSIBLE = "navigateur impossible à lancer"
CAUSE_CONTROLE = "contrôle anti-robot"
CAUSE_REFUS = "refusée par le site"
CAUSE_SANS_REPONSE = "pas de réponse du site"
CAUSE_TROP = "trop de demandes"
CAUSE_ERREUR = "erreur du site"


@dataclass(frozen=True)
class Depart:
    source: str
    source_id: str
    url: str | None


def depart_possible(depart: Depart) -> bool:
    if depart.source == "eures":
        return bool(depart.source_id)
    return bool(depart.url)


def depart_avec_lien(depart: Depart, lien: str | None) -> Depart:
    """Le lien donné à la main devient le point de départ d'une offre qui n'en a
    pas (EXE-235) ; il ne remplace jamais l'adresse d'une offre qui en a une."""
    if lien and not depart_possible(depart):
        return replace(depart, url=lien)
    return depart


@dataclass
class Parcours:
    maillons: list[dict]
    fin_forme: str
    fin_adresse: str | None = None
    cle: str | None = None
    lieu_reel: str | None = None
    code_postal: str | None = None
    provinces: list[str] = field(default_factory=list)
    en_ligne_depuis: str | None = None
    # L'entreprise que nomme l'annonce EDITx (`company.label`, EXE-238) : elle ne
    # sert qu'au nom des fichiers des pièces, jamais à l'offre.
    entreprise_editx: str | None = None
    panne: bool = False
    ouverture: str | None = None
    fermeture: dict | None = None
    cause: str | None = None


class Lecteur:
    """Une vérification : la politesse (une demi-seconde entre deux requêtes vers
    le même site), la liste des paramètres de suivi, les phrases de fermeture, les
    listes de sites du navigateur et ses navigateurs (EXE-227), à fermer à la fin."""

    def __init__(
        self,
        suivi: Suivi,
        phrases: tuple[str, ...] = (),
        listes: essais.Listes | None = None,
    ) -> None:
        self.suivi = suivi
        self.phrases = phrases
        self.listes = listes if listes is not None else essais.Listes()
        self.navigateurs = essais.Navigateurs(self.listes.attente_secondes)
        self._derniere: dict[str, float] = {}

    def _poli(self, adresse: str, lecture):
        cle = site(adresse)
        derniere = self._derniere.get(cle)
        if derniere is not None:
            reste = PAUSE_SECONDES - (time.monotonic() - derniere)
            if reste > 0:
                reseau.attendre(reste)
        try:
            return lecture()
        finally:
            self._derniere[cle] = time.monotonic()

    def demander(self, adresse: str) -> reseau.Reponse:
        return self._poli(adresse, lambda: reseau.lire(adresse))

    def demander_page(self, adresse: str) -> essais.Essai:
        """Les essais d'une page suivie après la source : le programme, puis les
        navigateurs tant que le site refuse. Rend le dernier essai fait, avec le
        site « à la main » qui a retenu les navigateurs et la marque d'un
        navigateur impossible à lancer (EXE-232)."""
        try:
            essai = essais.Essai(self.demander(adresse))
        except requests.exceptions.RequestException:
            essai = essais.Essai(None)
        if not essai.refus:
            return essai
        a_la_main = essais.nom_du_site(site(adresse), self.listes.a_la_main)
        impossible = False
        for moyen in essais.moyens(site(adresse), self.listes):
            lu = self._poli(adresse, lambda m=moyen: self.navigateurs.lire(m, adresse))
            if lu is None:
                impossible = True
                continue
            essai = lu
            if not essai.refus:
                break
        return replace(essai, a_la_main=a_la_main, impossible=impossible)

    def cause_page(self, essai: essais.Essai) -> str | None:
        """La cause que dit le dernier essai d'une page (EXE-232, H3), ou None."""
        rep = essai.reponse
        if not essai.refus:
            code = rep.chaine[-1][1]
            if code == 429:
                return CAUSE_TROP
            return CAUSE_ERREUR if code >= 500 else None
        if essai.a_la_main is not None:
            return CAUSE_A_LA_MAIN.format(site=essai.a_la_main)
        if essai.impossible:
            return CAUSE_IMPOSSIBLE
        if rep is None:
            return CAUSE_SANS_REPONSE
        if ouv.phrase_trouvee(rep.texte, self.listes.phrases_controle) is not None:
            return CAUSE_CONTROLE
        return CAUSE_REFUS

    def fermer(self) -> None:
        self.navigateurs.fermer()


def _json(texte: str) -> object:
    try:
        return json.loads(texte)
    except (TypeError, ValueError):
        return None


def _texte(valeur: object) -> str | None:
    if isinstance(valeur, str) and valeur.strip():
        return valeur.strip()
    return None


def lien_eures(texte: str) -> str | None:
    """Premier href en http des consignes de candidature du détail EURES (H2a)."""
    data = _json(texte)
    profils = data.get("jvProfiles") if isinstance(data, dict) else None
    if not isinstance(profils, dict):
        return None
    for profil in profils.values():
        consignes = (
            profil.get("applicationInstructions") if isinstance(profil, dict) else None
        )
        for consigne in consignes or []:
            for href in _HREF.findall(str(consigne)):
                lien = html.unescape(href).strip()
                if lien.lower().startswith(("http://", "https://")):
                    return lien
    return None


def lien_actiris(page: str) -> str | None:
    """Lien du tableau « Comment postuler ? » d'Actiris (H2b), bouton exclu."""
    debut = page.find(_BLOC_ACTIRIS)
    if debut < 0:
        return None
    bloc = page[debut:]
    table = bloc.find("<table")
    fin = bloc.find("</table>")
    if table < 0 or fin < table:
        return None
    for href in _HREF.findall(bloc[table:fin]):
        lien = html.unescape(href).strip()
        if _BOUTON_ACTIRIS in lien.lower():
            continue
        if lien.lower().startswith(("http://", "https://", "mailto:")):
            return lien
    return None


def est_ictjob(nom_site: str) -> bool:
    return nom_site == _ICTJOB or nom_site.endswith("." + _ICTJOB)


def bouton_ictjob(page: str, base: str) -> str | None:
    """Premier lien de la page dont le chemin finit par /apply-external (H3)."""
    for href in _HREF.findall(page):
        lien = urljoin(base, html.unescape(href).strip())
        if urlsplit(lien).path.rstrip("/").endswith(_APPLY_EXTERNAL):
            return lien
    return None


def renvoi_ictjob(page: str) -> str | None:
    """L'adresse de window.location.replace, barres déséchappées (H1), en http."""
    trouve = _REMPLACE.search(page)
    if trouve is None:
        return None
    try:
        adresse = json.loads(f'"{trouve.group(1)}"')
    except ValueError:
        adresse = trouve.group(1).replace("\\/", "/")
    adresse = adresse.strip()
    return adresse if adresse.lower().startswith(("http://", "https://")) else None


def _date_editx(valeur: object) -> str | None:
    """onlineDate.value, « AAAA-MM-JJ HH:MM:SS » en UTC (H2c) → « AAAA-MM-JJ »."""
    if not isinstance(valeur, str):
        return None
    try:
        return datetime.strptime(valeur.strip(), "%Y-%m-%d %H:%M:%S").date().isoformat()
    except ValueError:
        return None


class Course:
    """Le parcours d'une offre, maillon par maillon."""

    def __init__(self, depart: Depart, lecteur: Lecteur) -> None:
        self.depart = depart
        self.lecteur = lecteur
        self.maillons: list[dict] = []
        self.editx: str | None = None
        self.entreprise_editx: str | None = None
        self.panne = False
        self.lieux: dict = {}
        self.source_fermee: dict | None = None
        self.page: ouv.PageLue | None = None
        # EDITx répond « candidature ouverte » (openToApply vrai) : EXE-226, H3.
        self.editx_ouverte = False
        # Pour la cause d'un « non vérifiable » (EXE-232) : le dernier essai d'une
        # page suivie, et un départ lu sans lien de candidature.
        self.essai_page: essais.Essai | None = None
        self.introuvable = False

    def lire(self) -> Parcours:
        p = self._juger(self._lire())
        if p.ouverture == ouv.NON_VERIFIABLE:
            p.cause = self._cause(p)
        return p

    def _cause(self, p: Parcours) -> str | None:
        """Ordre des causes (EXE-232, H3) : mail, lien introuvable, EDITx muet,
        puis ce que dit le dernier essai de la page ; une API sans réponse n'a
        pas répondu."""
        if p.fin_forme == MAIL:
            return CAUSE_MAIL
        if self.introuvable:
            return CAUSE_INTROUVABLE
        if p.fin_forme == FORMULAIRE:
            return CAUSE_EDITX
        if self.essai_page is not None:
            return self.lecteur.cause_page(self.essai_page)
        return CAUSE_SANS_REPONSE if self.panne else None

    def _juger(self, p: Parcours) -> Parcours:
        """Ordre des signes (H4) : la source, puis la page de fin (code, phrase,
        renvoi). Le formulaire d'EDITx est ouvert quand EDITx le dit (EXE-226) ;
        un mail, un autre formulaire ou une page non lue ne se vérifient pas."""
        if self.source_fermee is not None:
            p.ouverture, p.fermeture = ouv.FERMEE, self.source_fermee
        elif self.editx_ouverte and p.fin_forme == FORMULAIRE:
            p.ouverture = ouv.OUVERTE
        elif self.page is None or p.fin_forme in (MAIL, FORMULAIRE):
            p.ouverture = ouv.NON_VERIFIABLE
        else:
            p.ouverture, p.fermeture = ouv.juger_page(
                self.page, self.lecteur.phrases, self.lecteur.suivi
            )
            if p.fermeture is not None and p.fermeture["signe"] == ouv.RENVOI:
                p.fin_forme = PAGE
                p.fin_adresse = p.cle = self.page.demandee
        return p

    def _fermer_source(
        self, signe: str, nom_site: str, rep: reseau.Reponse, phrase: str | None = None
    ) -> None:
        if self.source_fermee is None:
            code = rep.chaine[-1][1]
            self.source_fermee = ouv.fermeture(signe, nom_site, code, phrase)

    def _source(self, rep: reseau.Reponse | None, nom_site: str, phrases: bool) -> None:
        """La source ne rend plus l'offre : code 404 ou 410, ou, pour une page
        d'annonce (Actiris), une phrase de fermeture."""
        if rep is None:
            return
        phrase = (
            ouv.phrase_trouvee(rep.texte, self.lecteur.phrases) if phrases else None
        )
        if rep.chaine[-1][1] in ouv.CODES_FERMES or phrase is not None:
            self._fermer_source(ouv.SOURCE, nom_site, rep, phrase)

    def _lire(self) -> Parcours:
        if self.depart.source == "eures":
            adresse = EURES_DETAIL.format(id=self.depart.source_id)
            rep = self._get(adresse)
            self._source(rep, site(adresse), phrases=False)
            lien = lien_eures(rep.texte) if rep is not None else None
        elif self.depart.source == "actiris":
            rep = self._get(self.depart.url or "")
            self._source(rep, site(self.depart.url or ""), phrases=True)
            lien = lien_actiris(rep.texte) if rep is not None else None
        else:
            return self._suivre(self.depart.url or "")
        if lien is None:
            return self._sans_lien(rep)
        return self._suivre(lien)

    def _get(
        self, adresse: str, nom_site: str | None = None, page: bool = False
    ) -> reseau.Reponse | None:
        """Une requête ; ses maillons, ou un maillon « injoignable ». Une API (EURES,
        EDITx) fait un seul maillon, à l'adresse demandée, sous le nom du site. Une
        page suivie (`page`) passe par les essais ; ses maillons sont ceux du
        dernier essai, avec le moyen quand un navigateur l'a fait (EXE-227)."""
        if page:
            essai = self.essai_page = self.lecteur.demander_page(adresse)
        else:
            try:
                essai = essais.Essai(self.lecteur.demander(adresse))
            except requests.exceptions.RequestException:
                essai = essais.Essai(None)
        rep = essai.reponse
        if rep is None:
            self.panne = True
            maillons = [(nom_site or site(adresse), adresse, INJOIGNABLE)]
        elif nom_site is not None:
            maillons = [(nom_site, adresse, rep.chaine[-1][1])]
        else:
            maillons = [(site(url), url, code) for url, code in rep.chaine]
        for nom, url, reponse in maillons:
            maillon = {"site": nom, "adresse": url, "reponse": reponse}
            if essai.moyen is not None:
                maillon["moyen"] = essai.moyen
            self.maillons.append(maillon)
        return rep

    def _suivre(self, lien: str) -> Parcours:
        if len(self.maillons) >= MAX_MAILLONS:
            return self._introuvable()
        if lien.lower().startswith("mailto:"):
            return self._fin(MAIL, lien[len("mailto:") :].split("?")[0].strip())
        annonce = _EDITX_ANNONCE.match(lien)
        if annonce:
            return self._editx(lien, annonce.group(1))
        if not lien.lower().startswith(("http://", "https://")):
            return self._introuvable()
        rep = self._get(lien, page=True)
        if rep is None or len(self.maillons) > MAX_MAILLONS:
            return self._fin(INCONNUE)
        arrivee, code = rep.chaine[-1]
        self.page = ouv.PageLue(self._propre(lien), arrivee, code, rep.texte)
        if porte_suivi(lien, self.lecteur.suivi) and self._renvoye():
            return self._relire(self.page.demandee)
        cible = self._bouton(arrivee, code, rep.texte)
        if cible is not None:
            self.page = None
            return self._suivre(cible)
        return self._fin(self._forme(lien, arrivee), self._propre(arrivee))

    def _forme(self, demandee: str, arrivee: str) -> str:
        suivi = self.lecteur.suivi
        accueil = est_accueil(demandee, suivi) or est_accueil(arrivee, suivi)
        return ACCUEIL if accueil else PAGE

    def _bouton(self, arrivee: str, code: int, texte: str) -> str | None:
        """Une page d'annonce ictjob lue : l'adresse où mène son bouton, lue dans
        la page apply-external, une seule demande au programme (EXE-234, H3).
        Sans lien, sans réponse 200 ou sans adresse de renvoi : None."""
        if not est_ictjob(site(arrivee)) or not 200 <= code < 300:
            return None
        bouton = bouton_ictjob(texte, arrivee)
        if bouton is None or len(self.maillons) >= MAX_MAILLONS:
            return None
        rep = self._get(bouton)
        if rep is None or rep.chaine[-1][1] != 200:
            return None
        return renvoi_ictjob(rep.texte)

    def _renvoye(self) -> bool:
        _, signe = ouv.juger_page(self.page, self.lecteur.phrases, self.lecteur.suivi)
        return signe is not None and signe["signe"] == ouv.RENVOI

    def _relire(self, propre: str) -> Parcours:
        """Le lien portait un paramètre de suivi et sa page renvoie ailleurs : une
        seule relecture de l'adresse sans ces paramètres, par les mêmes essais,
        et c'est elle qui est jugée (EXE-231, H3). Sans réponse, l'offre ne se
        vérifie pas ; elle n'est jamais fermée par ce défaut."""
        rep = self._get(propre, page=True)
        if rep is None:
            self.page = None
            return self._fin(PAGE, propre)
        arrivee, code = rep.chaine[-1]
        self.page = ouv.PageLue(propre, arrivee, code, rep.texte)
        return self._fin(self._forme(propre, arrivee), self._propre(arrivee))

    def _editx(self, lien: str, numero: str) -> Parcours:
        self.editx = numero
        rep = self._get(EDITX_API.format(num=numero), nom_site=site(lien))
        if rep is not None and rep.chaine[-1][1] in _EDITX_FERME:
            self._fermer_source(ouv.SOURCE, site(lien), rep)
        data = _json(rep.texte) if rep is not None else None
        if not isinstance(data, dict):
            return self._sans_lien(rep)
        if data.get("openToApply") is False:
            self._fermer_source(ouv.EDITX_FERMEE, site(lien), rep)
        self.editx_ouverte = data.get("openToApply") is True
        company = data.get("company")
        if isinstance(company, dict):
            self.entreprise_editx = _texte(company.get("label"))
        areas = data.get("areas") if isinstance(data.get("areas"), list) else []
        self.lieux = {
            "lieu_reel": _texte(data.get("locality")),
            "code_postal": _texte(data.get("postalCode")),
            "provinces": [
                a["label"]
                for a in areas
                if isinstance(a, dict) and _texte(a.get("label"))
            ],
            "en_ligne_depuis": _date_editx((data.get("onlineDate") or {}).get("value")),
        }
        genre = data.get("applicationType")
        action = _texte(data.get("applicationAction"))
        # Sur EDITx on postule par son formulaire, jamais par le mail qu'il
        # rend : c'est l'adresse où EDITx transmet la candidature (EXE-226).
        if genre in ("email", "editx"):
            return self._fin(FORMULAIRE, self._propre(lien))
        if genre == "url" and action:
            return self._suivre(action)
        return self._introuvable()

    def _introuvable(self) -> Parcours:
        self.introuvable = True
        return self._fin(INCONNUE)

    def _sans_lien(self, rep: reseau.Reponse | None) -> Parcours:
        """Une source ou une API sans lien de candidature : lue (2xx), le lien est
        introuvable ; sinon sa réponse dit la cause, comme celle d'une page."""
        if rep is not None and 200 <= rep.chaine[-1][1] < 300:
            return self._introuvable()
        self.essai_page = essais.Essai(rep)
        return self._fin(INCONNUE)

    def _propre(self, adresse: str) -> str:
        return nettoyer(adresse, self.lecteur.suivi)

    def _fin(self, forme: str, adresse: str | None = None) -> Parcours:
        if forme == PAGE:
            cle = adresse
        elif forme == INCONNUE:
            cle = None
        elif self.editx is not None:
            cle = f"editx:{self.editx}"
        else:
            cle = f"{self.depart.source}:{self.depart.source_id}"
        return Parcours(
            maillons=self.maillons,
            fin_forme=forme,
            fin_adresse=adresse,
            cle=cle,
            entreprise_editx=self.entreprise_editx,
            panne=self.panne,
            **self.lieux,
        )
