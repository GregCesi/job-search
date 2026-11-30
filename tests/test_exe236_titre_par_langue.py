"""Tests EXE-236, critères 1 à 31 : à la génération, le titre du CV est écrit par le
modèle de titre en français et en anglais, les deux titres vivent séparément, et le
CV dit d'où vient son titre.

Les critères se constatent par l'API : la génération par la route
(POST /offers/{id}/cv, tâche de fond attendue), la lecture par GET /offers/{id}/cv,
les autres gestes par un client HTTP sur l'application. Aucun test n'appelle un
modèle : `query` du modèle de titre est remplacé par une fausse réponse (ou, par
tests/conftest.py, par un appel impossible), et le placement des compétences n'est
jamais demandé (l'offre ne nomme qu'une techno déjà au CV de référence). Aucun test
ne lit ni n'écrit sous data/ : base, CV de référence et profil sont sous tmp_path.
"""

import asyncio
import json
import re
import sqlite3

import pytest
from claude_agent_sdk import ResultMessage
from fastapi import Response
from fastapi.testclient import TestClient

import api.cv as api_cv
import api.db as api_db
import orchestrator.job_search.cv.service as cv_service
import orchestrator.job_search.cv.titre_modele as titre_modele
import orchestrator.job_search.storage.db as storage_db
from orchestrator.job_search.storage.db import init_db
from orchestrator.job_search.suivi import etats as suivi_etats
from orchestrator.job_search.suivi import storage as suivi_storage

LEAD_FR = "Ingénieur logiciel, cinq ans de Python et de systèmes agentiques."

REF_CV_HTML_FR = f"""<!doctype html>
<html><body>
  <div class="page">
    <div class="role">Ancien titre</div>
    <p class="lead">{LEAD_FR}</p>
    <div class="contact">
      <div class="row"><b>email@example.com</b></div>
      <div class="row"><b>+33 6 00 00 00 00</b></div>
      <div class="row"><b>Strasbourg, France</b></div>
    </div>

    <h2>Compétences</h2>
  <div class="grp">
    <div class="grp-label">Langages</div>
    <div class="grp-list">Python · SQL</div>
  </div>
  <div class="grp-notions">Notions en : GraphQL</div>

  <h2>Formation</h2>
    <div class="edu">Diplôme fictif</div>
  </div>
</body></html>
"""

REF_CV_HTML_EN = """<!doctype html>
<html><body>
  <div class="page">
    <div class="role">Old title</div>
    <p class="lead">Software engineer.</p>
    <div class="contact">
      <div class="row"><b>email@example.com</b></div>
      <div class="row"><b>+33 6 00 00 00 00</b></div>
      <div class="row"><b>Brussels, Belgium</b></div>
    </div>

    <h2>Skills</h2>
  <div class="grp">
    <div class="grp-label">Languages</div>
    <div class="grp-list">Python · SQL</div>
  </div>

  <h2>Education</h2>
    <div class="edu">Fake degree</div>
  </div>
</body></html>
"""

PROFILE_YAML = """
profile_id: test
role_ceiling: ic
skills:
  python: {level: 6, desire: 8}
  docker: {level: 7, desire: 8}
zones:
  strasbourg_area:
    insee: []
    dept: []
    keywords: ["strasbourg"]
search_criteria:
  keywords: [python]
  domains: [backend]
  locations: [remote]
  contract_types: [cdi]
"""

# Consigne de la fiche EXE-230 (H4), recopiée mot pour mot (critère 17).
CONSIGNE_H4 = (
    "Tu écris le titre du CV d'un candidat pour une offre d'emploi, une fois en "
    "français et une fois en anglais. Pose-toi cette question : si ce candidat "
    "occupait ce poste, quel titre mettrait-il sur son CV, au vu de son profil ? "
    "Pars de l'intitulé du poste. Quand il décrit un métier que le candidat exerce, "
    "garde-le en entier, spécialité comprise : 'Ingénieur QA – Automatisation des "
    "tests' reste tel quel. Retire seulement ce qui ne décrit pas le métier : ville, "
    "région, secteur d'activité, nom d'entreprise, de cabinet ou d'équipe, niveau "
    "d'études, date, slogan, marque de genre, type de contrat. Garde 'Junior' quand "
    "l'intitulé le porte. Corrige un mot mal orthographié. Quand l'intitulé nomme un "
    "métier que le candidat n'exerce pas, par exemple data scientist, analyste ou "
    "chef de projet, ou qu'il n'en nomme aucun, écris à la place le titre du "
    "candidat le plus proche du poste et garde le sujet du poste s'il en a un : "
    "'Data Scientist - GenAI' devient un titre d'ingénieur en IA générative. Une "
    "techno n'entre dans le titre que si elle est dans l'intitulé ou dans les "
    "technos principales de l'offre. Les exemples sont les titres que le candidat a "
    "réellement envoyés : suis leur façon d'écrire. Un nom de métier anglais "
    "d'usage courant peut rester en anglais dans le titre français. base vaut "
    "'offre' si tu as gardé le métier de l'intitulé, 'profil' si tu l'as remplacé."
)

INTITULE = "Développeur Python H/F - Acme"
NETTOYE = "Développeur Python"
ENTREPRISE = "Acme"
LIEU = "Strasbourg, France"

PHRASES = {
    "offre": "Titre repris de l'intitulé de l'offre.",
    "profil": "Titre réécrit d'après ton profil.",
    "défaut": "Titre par défaut.",
    "manuel": "Titre modifié à la main.",
}

_ROLE = re.compile(r'<div class="role">(.*?)</div>', re.DOTALL)


def _role(html: str | None) -> str | None:
    if not html:
        return None
    m = _ROLE.search(html)
    return m.group(1) if m else None


def _result(structured_output=None, *, is_error=False, result=None, cost=0.0123):
    return ResultMessage(
        subtype="error_during_execution" if is_error else "success",
        duration_ms=1,
        duration_api_ms=1,
        is_error=is_error,
        num_turns=1,
        session_id="faux",
        total_cost_usd=cost,
        result=result,
        structured_output=structured_output,
    )


REPONSE_PROFIL = {
    "titre_fr": "Développeur back-end Java",
    "titre_en": "Backend Engineer",
    "base": "profil",
}


class FauxTitre:
    """Remplace `query` du modèle de titre : compte les demandes et rend la réponse
    choisie (dict, ResultMessage, exception, ou « lent »)."""

    def __init__(self, reponse=None):
        self.demandes: list[str] = []
        self.options: list = []
        self.reponse = REPONSE_PROFIL if reponse is None else reponse

    async def query(self, *, prompt, options):
        self.demandes.append(prompt)
        self.options.append(options)
        rep = self.reponse
        if isinstance(rep, Exception):
            raise rep
        if rep == "lent":
            await asyncio.sleep(5)
            rep = REPONSE_PROFIL
        if isinstance(rep, ResultMessage):
            yield rep
            return
        yield _result(rep)


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "job_search.sqlite"
    monkeypatch.setattr(storage_db, "DB_PATH", path)
    monkeypatch.setattr(api_db, "DB_PATH", path)
    conn = sqlite3.connect(path)
    init_db(conn)
    conn.close()
    return path


@pytest.fixture(autouse=True)
def cv_env(tmp_path, monkeypatch, db_path):
    ref = tmp_path / "cv_reference.html"
    ref.write_text(REF_CV_HTML_FR, encoding="utf-8")
    ref_en = tmp_path / "cv_reference_en.html"
    ref_en.write_text(REF_CV_HTML_EN, encoding="utf-8")
    profile = tmp_path / "profile.yaml"
    profile.write_text(PROFILE_YAML, encoding="utf-8")
    monkeypatch.setattr(cv_service, "CV_REFERENCE_PATH", ref)
    monkeypatch.setattr(cv_service, "CV_REFERENCE_EN_PATH", ref_en)
    monkeypatch.setattr(cv_service, "PROFILE_PATH", profile)
    monkeypatch.delenv("CV_TITRE_DELAI_S", raising=False)

    async def _placement_interdit(*, prompt, options):
        raise RuntimeError("le placement ne doit pas être appelé")
        yield  # pragma: no cover

    monkeypatch.setattr(cv_service, "query", _placement_interdit)


@pytest.fixture
def faux(monkeypatch):
    modele = FauxTitre()
    monkeypatch.setattr(titre_modele, "query", modele.query)
    return modele


@pytest.fixture
def client(db_path):
    # Import tardif : le module de l'application ouvre la base à l'import, qui
    # doit donc déjà pointer sous tmp_path.
    import api.main as api_main

    return TestClient(api_main.app)


_compteur = iter(range(5000, 100000))


def _connexion(db_path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _offre(
    db_path,
    *,
    intitule=INTITULE,
    entreprise=ENTREPRISE,
    lieu=LIEU,
    ad_language="fr",
    domain="backend",
    offer_id=None,
) -> int:
    offer_id = offer_id if offer_id is not None else next(_compteur)
    faits = {
        "techs_required": [{"name": "Python", "importance": "core"}],
        "domain": domain,
    }
    conn = _connexion(db_path)
    try:
        conn.execute(
            "INSERT INTO offers (id, source, source_id, fingerprint, title, company, "
            "location, extracted_facts_json, ad_language) "
            "VALUES (?, 'test', ?, 'fp', ?, ?, ?, ?, ?)",
            (
                offer_id,
                str(offer_id),
                intitule,
                entreprise,
                lieu,
                json.dumps(faits),
                ad_language,
            ),
        )
        conn.commit()
        suivi_storage.appliquer_geste(
            conn, offer_id, suivi_etats.RETENIR, effet_at="2026-11-20"
        )
    finally:
        conn.close()
    return offer_id


async def _generer_async(offer_id: int) -> None:
    await api_cv.create_cv(offer_id, Response())
    await asyncio.gather(*list(api_cv._tasks))


def _generer(offer_id: int) -> dict:
    asyncio.run(_generer_async(offer_id))
    cv = api_cv.get_cv(offer_id)
    assert cv["statut"] == "done", cv["error_message"]
    return cv


def _cv(offer_id: int) -> dict:
    return api_cv.get_cv(offer_id)


def _cv_en(db_path, offer_id: int) -> int:
    """Une offre à l'annonce anglaise, son CV généré avec les deux langues."""
    _generer(offer_id)
    cv = _cv(offer_id)
    assert cv["en_html"], cv["en_error_message"]
    return offer_id


# --- Deux titres ------------------------------------------------------------------


class TestCritere1DeuxTitresRendus:
    def test_titre_et_titre_en(self, db_path, faux):
        offer_id = _offre(db_path, ad_language="en")
        cv = _generer(offer_id)
        assert cv.get("titre") == "Développeur back-end Java"
        assert cv.get("titre_en") == "Backend Engineer"

    def test_titre_en_null_sans_titre_anglais(self, db_path):
        offer_id = _offre(db_path)
        conn = _connexion(db_path)
        try:
            conn.execute(
                "INSERT INTO cvs (offer_id, statut, html, titre, localisation, "
                "groupes_json, notions_json, created_at, profil) VALUES "
                "(?, 'done', ?, 'Titre', 'Strasbourg', '[]', '[]', '2026-11-01', 'base')",
                (offer_id, REF_CV_HTML_FR),
            )
            conn.commit()
        finally:
            conn.close()
        cv = _cv(offer_id)
        assert "titre_en" in cv
        assert cv["titre_en"] is None


class TestCritere2PutFrNeTouchePasLAnglais:
    def test_fr_seul(self, db_path, faux, client):
        offer_id = _cv_en(db_path, _offre(db_path, ad_language="en"))
        avant = _cv(offer_id)
        r = client.put(
            f"/offers/{offer_id}/cv/titre",
            json={"titre": "Développeur full-stack", "lang": "fr"},
        )
        assert r.status_code == 200, r.text
        apres = _cv(offer_id)
        assert _role(apres["html"]) == "Développeur full-stack"
        assert apres["titre"] == "Développeur full-stack"
        assert apres["en_html"] == avant["en_html"]
        assert apres.get("titre_en") == avant.get("titre_en") == "Backend Engineer"


class TestCritere3PutEnNeTouchePasLeFrancais:
    def test_en_seul(self, db_path, faux, client):
        offer_id = _cv_en(db_path, _offre(db_path, ad_language="en"))
        avant = _cv(offer_id)
        r = client.put(
            f"/offers/{offer_id}/cv/titre",
            json={"titre": "Full-Stack Developer", "lang": "en"},
        )
        assert r.status_code == 200, r.text
        apres = _cv(offer_id)
        assert _role(apres["en_html"]) == "Full-Stack Developer"
        assert apres.get("titre_en") == "Full-Stack Developer"
        assert apres["html"] == avant["html"]
        assert apres["titre"] == avant["titre"] == "Développeur back-end Java"


class TestCritere4PutEnSansVersionAnglaise:
    def test_titre_en_enregistre_puis_utilise(self, db_path, faux, client):
        offer_id = _offre(db_path, ad_language="fr")
        avant = _generer(offer_id)
        assert avant["en_html"] is None
        r = client.put(
            f"/offers/{offer_id}/cv/titre",
            json={"titre": "Platform Engineer", "lang": "en"},
        )
        assert r.status_code == 200, r.text
        apres = _cv(offer_id)
        assert apres.get("titre_en") == "Platform Engineer"
        assert apres["html"] == avant["html"]
        assert apres["en_html"] is None
        r = client.post(f"/offers/{offer_id}/cv/en")
        assert r.status_code == 200, r.text
        assert _role(_cv(offer_id)["en_html"]) == "Platform Engineer"


class TestCritere5PutSansLang:
    def test_les_deux_langues(self, db_path, faux, client):
        offer_id = _cv_en(db_path, _offre(db_path, ad_language="en"))
        r = client.put(f"/offers/{offer_id}/cv/titre", json={"titre": "Ingénieur IA"})
        assert r.status_code == 200, r.text
        cv = _cv(offer_id)
        assert _role(cv["html"]) == "Ingénieur IA"
        assert _role(cv["en_html"]) == "Ingénieur IA"
        assert cv["titre"] == "Ingénieur IA"


class TestCritere6LangInconnue:
    def test_refus_422(self, db_path, faux, client):
        offer_id = _cv_en(db_path, _offre(db_path, ad_language="en"))
        avant = _cv(offer_id)
        r = client.put(
            f"/offers/{offer_id}/cv/titre", json={"titre": "Autre", "lang": "de"}
        )
        assert r.status_code == 422
        assert _cv(offer_id) == avant


def _put_en_puis(client, db_path, geste) -> dict:
    offer_id = _cv_en(db_path, _offre(db_path, ad_language="en"))
    r = client.put(
        f"/offers/{offer_id}/cv/titre",
        json={"titre": "Full-Stack Developer", "lang": "en"},
    )
    assert r.status_code == 200, r.text
    r = geste(offer_id)
    assert r.status_code == 200, r.text
    return _cv(offer_id)


class TestCritere7CorrectionGardeLesDeuxTitres:
    def test_correction(self, db_path, faux, client):
        cv = _put_en_puis(
            client,
            db_path,
            lambda oid: client.post(
                f"/offers/{oid}/cv/skills",
                json={
                    "action": "ajout",
                    "competence": "Docker",
                    "maitrisee": True,
                    "groupe": "Langages",
                },
            ),
        )
        assert "Docker" in cv["html"]
        assert _role(cv["en_html"]) == "Full-Stack Developer"
        assert _role(cv["html"]) == "Développeur back-end Java"


class TestCritere8ProfilGardeLesDeuxTitres:
    def test_profil(self, db_path, faux, client):
        cv = _put_en_puis(
            client,
            db_path,
            lambda oid: client.put(f"/offers/{oid}/cv/profil", json={"profil": "base"}),
        )
        assert _role(cv["en_html"]) == "Full-Stack Developer"
        assert _role(cv["html"]) == "Développeur back-end Java"


class TestCritere9CvEnSansTitreAnglais:
    def test_titre_francais(self, db_path, client):
        offer_id = _offre(db_path)
        html = cv_service.generate_cv_html(
            REF_CV_HTML_FR,
            "Titre d'avant",
            "Strasbourg",
            [cv_service.SkillGroup(label="Langages", items=["Python", "SQL"])],
            ["GraphQL"],
        )
        conn = _connexion(db_path)
        try:
            conn.execute(
                "INSERT INTO cvs (offer_id, statut, html, titre, localisation, "
                "groupes_json, notions_json, created_at, profil) VALUES "
                "(?, 'done', ?, 'Titre d''avant', 'Strasbourg', ?, ?, "
                "'2026-11-01', 'base')",
                (
                    offer_id,
                    html,
                    json.dumps([{"label": "Langages", "items": ["Python", "SQL"]}]),
                    json.dumps(["GraphQL"]),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        r = client.post(f"/offers/{offer_id}/cv/en")
        assert r.status_code == 200, r.text
        assert _role(_cv(offer_id)["en_html"]) == "Titre d&#x27;avant"


# --- Les CV déjà en base ------------------------------------------------------------


def _demarrer_api() -> None:
    import api.main as api_main

    async def _cycle():
        async with api_main.lifespan(api_main.app):
            pass

    asyncio.run(_cycle())


def _afficher(db_path, offer_id, *, fr, en=None, titre_enregistre):
    """Fait d'un CV généré un CV « corrigé hors de l'app » : le HTML affiche `fr`
    (et `en`), le titre enregistré dit `titre_enregistre`."""
    conn = _connexion(db_path)
    try:
        row = conn.execute(
            "SELECT html, en_html FROM cvs WHERE offer_id = ?", (offer_id,)
        ).fetchone()
        html = _ROLE.sub(f'<div class="role">{fr}</div>', row["html"], count=1)
        en_html = row["en_html"]
        if en is not None:
            en_html = _ROLE.sub(f'<div class="role">{en}</div>', en_html, count=1)
        conn.execute(
            "UPDATE cvs SET html = ?, en_html = ?, titre = ? WHERE offer_id = ?",
            (html, en_html, titre_enregistre, offer_id),
        )
        conn.commit()
    finally:
        conn.close()


def _deux_cv_desaccordes(db_path) -> tuple[int, int]:
    a = _offre(db_path, ad_language="fr")
    _generer(a)
    _afficher(
        db_path,
        a,
        fr="Développeur back-end Java",
        titre_enregistre="JUNIOR BACK END DEV",
    )
    b = _cv_en(db_path, _offre(db_path, ad_language="en"))
    _afficher(
        db_path,
        b,
        fr="Ingénieur logiciel &amp; IA",
        en="Software &amp; AI Engineer",
        titre_enregistre="Titre enregistré en retard",
    )
    return a, b


def _html_des_cv(db_path) -> dict:
    conn = _connexion(db_path)
    try:
        return {
            r["offer_id"]: (r["html"], r["en_html"])
            for r in conn.execute("SELECT offer_id, html, en_html FROM cvs")
        }
    finally:
        conn.close()


def _toute_la_table(db_path) -> list[tuple]:
    conn = _connexion(db_path)
    try:
        return [tuple(r) for r in conn.execute("SELECT * FROM cvs ORDER BY offer_id")]
    finally:
        conn.close()


class TestCritere10TitreFrancaisRemisDAccord:
    def test_titre_affiche(self, db_path):
        a, _b = _deux_cv_desaccordes(db_path)
        _demarrer_api()
        assert _cv(a)["titre"] == "Développeur back-end Java"


class TestCritere11DeuxLanguesRemisesDAccord:
    def test_titre_et_titre_en(self, db_path):
        _a, b = _deux_cv_desaccordes(db_path)
        _demarrer_api()
        cv = _cv(b)
        assert cv["titre"] == "Ingénieur logiciel & IA"
        assert cv.get("titre_en") == "Software & AI Engineer"


class TestCritere12CorrectionApresRemiseDAccord:
    def test_titres_affiches_gardes(self, db_path, client):
        a, b = _deux_cv_desaccordes(db_path)
        _demarrer_api()
        for offer_id in (a, b):
            r = client.post(
                f"/offers/{offer_id}/cv/skills",
                json={
                    "action": "ajout",
                    "competence": "Docker",
                    "maitrisee": True,
                    "groupe": "Langages",
                },
            )
            assert r.status_code == 200, r.text
        assert _role(_cv(a)["html"]) == "Développeur back-end Java"
        assert _role(_cv(b)["html"]) == "Ingénieur logiciel &amp; IA"
        assert _role(_cv(b)["en_html"]) == "Software &amp; AI Engineer"


class TestCritere13AucunHtmlChange:
    def test_octet_pour_octet(self, db_path):
        _deux_cv_desaccordes(db_path)
        avant = _html_des_cv(db_path)
        _demarrer_api()
        assert _html_des_cv(db_path) == avant


class TestCritere14AuDemarrageEtIdempotente:
    def test_demarrage_puis_rien(self, db_path):
        a, b = _deux_cv_desaccordes(db_path)
        _demarrer_api()
        assert _cv(a)["titre"] == "Développeur back-end Java"
        assert _cv(b).get("titre_en") == "Software & AI Engineer"
        apres_un = _toute_la_table(db_path)
        _demarrer_api()
        assert _toute_la_table(db_path) == apres_un


# --- Le titre du modèle, à la génération -----------------------------------------


class TestCritere15TitreDuModele:
    def test_fr_et_en(self, db_path, faux):
        offer_id = _offre(db_path, ad_language="fr")
        cv = _generer(offer_id)
        assert _role(cv["html"]) == "Développeur back-end Java"
        assert cv["titre"] == "Développeur back-end Java"
        assert cv.get("titre_en") == "Backend Engineer"


class TestCritere16AnnonceAnglaise:
    def test_cv_anglais(self, db_path, faux):
        offer_id = _offre(db_path, ad_language="en")
        cv = _generer(offer_id)
        assert _role(cv["en_html"]) == "Backend Engineer"


class TestCritere17Demande:
    def test_contenu(self, db_path, faux):
        offer_id = _offre(db_path, domain="backend")
        _generer(offer_id)
        assert len(faux.demandes) == 1
        demande = faux.demandes[0]
        assert CONSIGNE_H4 in demande
        lignes = demande.splitlines()
        assert f"Intitulé du poste : {NETTOYE}" in lignes
        assert f"Entreprise : {ENTREPRISE}" in lignes
        assert f"Lieu de l'offre : {LIEU}" in lignes
        assert "Famille de poste : backend" in lignes
        assert "Technos principales : Python" in lignes
        assert LEAD_FR in lignes
        options = faux.options[0]
        assert options.tools == []
        assert options.model == titre_modele.MODELE


def _envoyee(db_path, offer_id, *, cv_at, intitule, titre_fr, titre_en):
    conn = _connexion(db_path)
    try:
        conn.execute(
            "INSERT INTO offers (id, source, source_id, fingerprint, title, company, "
            "location, extracted_facts_json) VALUES (?, 'test', ?, 'fp', ?, ?, ?, '{}')",
            (offer_id, str(offer_id), intitule, f"Ent{offer_id}", LIEU),
        )
        conn.execute(
            "INSERT INTO cvs (offer_id, statut, html, titre, en_html, created_at, "
            "profil) VALUES (?, 'done', ?, ?, ?, ?, 'base')",
            (
                offer_id,
                f'<div class="role">{titre_fr}</div>',
                titre_fr,
                f'<div class="role">{titre_en}</div>',
                cv_at,
            ),
        )
        conn.execute(
            "INSERT INTO etats_offre (offer_id, etat) VALUES (?, 'envoyee')",
            (offer_id,),
        )
        conn.execute(
            "INSERT INTO historique_gestes (offer_id, geste, etat_depart, "
            "etat_arrivee, effet_at, enregistre_at, annule_at) VALUES "
            "(?, 'marquer_envoyee', 'retenue', 'envoyee', ?, ?, NULL)",
            (offer_id, cv_at[:10], cv_at),
        )
        conn.commit()
    finally:
        conn.close()


class TestCritere18Exemples:
    def test_vingt_plus_recentes_jamais_l_offre(self, db_path, faux):
        # 25 candidatures envoyées, CV générés dans un ordre qui n'est pas celui
        # de leur numéro.
        ordre = list(range(25))
        ordre = ordre[12:] + ordre[:12]
        for rang, n in enumerate(ordre):
            _envoyee(
                db_path,
                100 + n,
                cv_at=f"2026-11-{rang + 1:02d}T08:00:00+00:00",
                intitule=f"Intitulé envoyé {n}",
                titre_fr=f"Titre envoyé {n}",
                titre_en=f"Sent title {n}",
            )
        offer_id = _offre(db_path, intitule="Offre à titrer H/F")
        _generer(offer_id)
        assert len(faux.demandes) == 1
        demande = faux.demandes[0]
        attendus = [f"Titre envoyé {n}" for n in ordre[5:]]
        vus = [
            ligne.removeprefix("  Titre du CV français : ")
            for ligne in demande.splitlines()
            if ligne.startswith("  Titre du CV français : ")
        ]
        assert vus == attendus
        intitules = [
            ligne.removeprefix("- Intitulé de l'offre : ")
            for ligne in demande.splitlines()
            if ligne.startswith("- Intitulé de l'offre : ")
        ]
        assert "Offre à titrer H/F" not in intitules
        assert len(intitules) == 20


class TestCritere19Origine:
    @pytest.mark.parametrize("base", ["offre", "profil"])
    def test_base_du_modele(self, db_path, monkeypatch, base):
        modele = FauxTitre({**REPONSE_PROFIL, "base": base})
        monkeypatch.setattr(titre_modele, "query", modele.query)
        cv = _generer(_offre(db_path))
        assert cv.get("titre_origine") == base


REFUS = {
    "titre vide": {"titre_fr": "  ", "titre_en": "Backend", "base": "offre"},
    "titre trop long": {"titre_fr": "x" * 71, "titre_en": "Backend", "base": "offre"},
    "titre sur plusieurs lignes": {
        "titre_fr": "Développeur\nPython",
        "titre_en": "Backend",
        "base": "offre",
    },
    "nom de l'entreprise dans le titre": {
        "titre_fr": "Développeur Acme",
        "titre_en": "Backend",
        "base": "offre",
    },
    "réponse illisible": _result(None, result="pas du json"),
}


class TestCritere20ReponseRefusee:
    def test_cinq_motifs(self, db_path, monkeypatch):
        for motif, reponse in REFUS.items():
            modele = FauxTitre(reponse)
            monkeypatch.setattr(titre_modele, "query", modele.query)
            cv = _generer(_offre(db_path, ad_language="en"))
            assert _role(cv["html"]) == NETTOYE, motif
            assert _role(cv["en_html"]) == NETTOYE, motif
            assert cv.get("titre_origine") == "plancher", motif
            assert cv.get("titre_motif") == motif


class TestCritere21DelaiDepasse:
    def test_plancher_et_cv_termine(self, db_path, monkeypatch):
        monkeypatch.setattr(titre_modele, "TIMEOUT_S", 0.05)
        modele = FauxTitre("lent")
        monkeypatch.setattr(titre_modele, "query", modele.query)
        offer_id = _offre(db_path, ad_language="en")
        asyncio.run(_generer_async(offer_id))
        cv = _cv(offer_id)
        assert cv["statut"] == "done"
        assert _role(cv["html"]) == NETTOYE
        assert _role(cv["en_html"]) == NETTOYE
        assert cv.get("titre_origine") == "plancher"
        assert cv.get("titre_motif") == "appel en échec"
        assert cv.get("titre_cause") == "délai dépassé"


class TestCritere22AppelEnErreur:
    @pytest.mark.parametrize(
        "reponse, message",
        [
            (RuntimeError("panne réseau 503"), "panne réseau 503"),
            (_result(None, is_error=True, result="quota épuisé"), "quota épuisé"),
        ],
        ids=["exception", "sdk_en_erreur"],
    )
    def test_plancher_et_cause(self, db_path, monkeypatch, reponse, message):
        modele = FauxTitre(reponse)
        monkeypatch.setattr(titre_modele, "query", modele.query)
        offer_id = _offre(db_path, ad_language="en")
        asyncio.run(_generer_async(offer_id))
        cv = _cv(offer_id)
        assert cv["statut"] == "done"
        assert _role(cv["html"]) == NETTOYE
        assert _role(cv["en_html"]) == NETTOYE
        assert cv.get("titre_origine") == "plancher"
        assert cv.get("titre_motif") == "appel en échec"
        cause = cv.get("titre_cause") or ""
        assert cause.startswith("erreur")
        assert message in cause


class TestCritere23PasDeRelance:
    def test_un_seul_appel(self, db_path, monkeypatch):
        modele = FauxTitre(RuntimeError("panne"))
        monkeypatch.setattr(titre_modele, "query", modele.query)
        asyncio.run(_generer_async(_offre(db_path)))
        assert len(modele.demandes) == 1


class TestCritere24TitreParDefaut:
    def test_aucun_appel(self, db_path, faux, client):
        r = client.put("/cv/titre-defaut", json={"titre_defaut": "Ingénieur IA"})
        assert r.status_code == 200
        cv = _generer(_offre(db_path, ad_language="en"))
        assert faux.demandes == []
        assert _role(cv["html"]) == "Ingénieur IA"
        assert _role(cv["en_html"]) == "Ingénieur IA"
        assert cv.get("titre_origine") == "défaut"


class TestCritere25Duree:
    def test_duree_succes_echec_et_null(self, db_path, monkeypatch, client):
        modele = FauxTitre()
        monkeypatch.setattr(titre_modele, "query", modele.query)
        ok = _generer(_offre(db_path))
        assert isinstance(ok.get("titre_duree_s"), float)
        assert ok["titre_duree_s"] >= 0

        modele.reponse = RuntimeError("panne")
        ko = _generer(_offre(db_path))
        assert isinstance(ko.get("titre_duree_s"), float)

        client.put("/cv/titre-defaut", json={"titre_defaut": "Ingénieur IA"})
        sans = _generer(_offre(db_path))
        assert "titre_duree_s" in sans
        assert sans["titre_duree_s"] is None


class TestCritere26Cout:
    def test_cout_du_titre_a_part(self, db_path, faux):
        cv = _generer(_offre(db_path))
        assert cv.get("titre_cout_usd") == pytest.approx(0.0123)
        assert cv["cost_usd"] == 0


class TestCritere27Manuel:
    @pytest.mark.parametrize("lang", [None, "fr", "en"], ids=str)
    def test_origine_manuel(self, db_path, faux, client, lang):
        offer_id = _cv_en(db_path, _offre(db_path, ad_language="en"))
        corps = {"titre": "Titre à la main"}
        if lang:
            corps["lang"] = lang
        r = client.put(f"/offers/{offer_id}/cv/titre", json=corps)
        assert r.status_code == 200, r.text
        assert _cv(offer_id).get("titre_origine") == "manuel"


class TestCritere28AppeleSeulementALaGeneration:
    def test_zero_appel_pour_les_cinq_gestes(self, db_path, faux, client):
        offer_id = _offre(db_path, ad_language="fr")
        _generer(offer_id)
        assert len(faux.demandes) == 1
        faux.demandes.clear()

        r = client.put(f"/offers/{offer_id}/cv/titre", json={"titre": "Mon titre"})
        assert r.status_code == 200, r.text
        r = client.post(
            f"/offers/{offer_id}/cv/skills",
            json={
                "action": "ajout",
                "competence": "Docker",
                "maitrisee": True,
                "groupe": "Langages",
            },
        )
        assert r.status_code == 200, r.text
        r = client.put(f"/offers/{offer_id}/cv/profil", json={"profil": "base"})
        assert r.status_code == 200, r.text
        r = client.post(f"/offers/{offer_id}/cv/en")
        assert r.status_code == 200, r.text
        rendu = Response()
        asyncio.run(api_cv.create_cv(offer_id, rendu))
        assert rendu.status_code == 200

        assert faux.demandes == []
        cv = _cv(offer_id)
        assert cv["titre"] == "Mon titre"
        assert _role(cv["html"]) == "Mon titre"


class TestCritere29RelanceApresErreur:
    def test_un_appel_et_deux_titres(self, db_path, monkeypatch):
        offer_id = _offre(db_path, ad_language="en")
        conn = _connexion(db_path)
        try:
            conn.execute(
                "INSERT INTO cvs (offer_id, statut, titre, error_message, created_at) "
                "VALUES (?, 'error', 'Vieux titre', 'panne', '2026-11-01')",
                (offer_id,),
            )
            conn.commit()
        finally:
            conn.close()
        modele = FauxTitre()
        monkeypatch.setattr(titre_modele, "query", modele.query)
        cv = _generer(offer_id)
        assert len(modele.demandes) == 1
        assert cv["titre"] == "Développeur back-end Java"
        assert cv.get("titre_en") == "Backend Engineer"
        assert _role(cv["en_html"]) == "Backend Engineer"


class TestCritere30Delai:
    def test_120_par_defaut(self):
        assert titre_modele.TIMEOUT_S == 120

    def test_variable_lue_a_chaque_appel(self, db_path, monkeypatch):
        monkeypatch.setenv("CV_TITRE_DELAI_S", "0.05")
        modele = FauxTitre("lent")
        monkeypatch.setattr(titre_modele, "query", modele.query)
        offer_id = _offre(db_path)
        asyncio.run(_generer_async(offer_id))
        cv = _cv(offer_id)
        assert cv["statut"] == "done"
        assert cv.get("titre_cause") == "délai dépassé"


class TestCritere31Phrase:
    def test_six_phrases(self, db_path, monkeypatch, client):
        modele = FauxTitre({**REPONSE_PROFIL, "base": "offre"})
        monkeypatch.setattr(titre_modele, "query", modele.query)
        assert _generer(_offre(db_path)).get("titre_phrase") == PHRASES["offre"]

        modele.reponse = REPONSE_PROFIL
        profil = _offre(db_path)
        assert _generer(profil).get("titre_phrase") == PHRASES["profil"]

        modele.reponse = RuntimeError("panne")
        cv = _generer(_offre(db_path))
        assert cv.get("titre_phrase") == (
            "Titre nettoyé de l'intitulé : le modèle n'a pas répondu (erreur : panne)."
        )

        modele.reponse = {"titre_fr": "", "titre_en": "", "base": "offre"}
        cv = _generer(_offre(db_path))
        assert cv.get("titre_phrase") == (
            "Titre nettoyé de l'intitulé : la réponse du modèle a été refusée "
            "(titre vide)."
        )

        r = client.put(f"/offers/{profil}/cv/titre", json={"titre": "À la main"})
        assert r.status_code == 200, r.text
        assert _cv(profil).get("titre_phrase") == PHRASES["manuel"]

        client.put("/cv/titre-defaut", json={"titre_defaut": "Ingénieur IA"})
        assert _generer(_offre(db_path)).get("titre_phrase") == PHRASES["défaut"]

    def test_null_avant_cette_fiche(self, db_path):
        offer_id = _offre(db_path)
        conn = _connexion(db_path)
        try:
            conn.execute(
                "INSERT INTO cvs (offer_id, statut, html, titre, created_at) "
                "VALUES (?, 'done', ?, 'Titre', '2026-11-01')",
                (offer_id, REF_CV_HTML_FR),
            )
            conn.commit()
        finally:
            conn.close()
        cv = _cv(offer_id)
        assert "titre_phrase" in cv
        assert cv["titre_phrase"] is None
