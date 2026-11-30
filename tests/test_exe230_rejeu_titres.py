"""Tests EXE-230, critères 13 à 37 : la commande de rejeu des titres du CV.

`python -m orchestrator.job_search.cv.rejeu_titres --depuis AAAA-MM-JJ`, lancée ici
par sa fonction `main`, sur une base de test sous tmp_path. Aucun test n'appelle un
modèle : `query` du SDK est remplacé dans le module du modèle de titre par une
fausse réponse (ou, par tests/conftest.py, par un appel impossible). La page, le
fichier JSON et le suivi MLflow vont dans tmp_path.
"""

import asyncio
import hashlib
import json
import sqlite3

import pytest
from claude_agent_sdk import ResultMessage
from mlflow.tracking import MlflowClient

import orchestrator.job_search.cv.rejeu_titres as rejeu
import orchestrator.job_search.cv.titre_modele as titre_modele
import orchestrator.job_search.paths as paths
import orchestrator.job_search.storage.db as storage_db
from orchestrator.job_search.storage.db import init_db

DEPUIS = "2026-11-16"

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

PROFILE_YAML = """
profile_id: test
role_ceiling: ic
skills:
  python: {level: 6, desire: 8}
zones:
  belgique_area:
    insee: []
    dept: []
    keywords: ["bruxelles", "brussels"]
search_criteria:
  keywords: [python]
  domains: [backend]
  locations: [remote]
  contract_types: [cdi]
"""


def _cv_html(titre: str, lead: str) -> str:
    return (
        '<html><body><div class="role">'
        f"{titre}"
        '</div><p class="lead">'
        f"{lead}"
        "</p></body></html>"
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "base_test.sqlite"
    monkeypatch.setattr(paths, "DB_PATH", db)
    monkeypatch.setattr(storage_db, "DB_PATH", db)
    conn = sqlite3.connect(db)
    init_db(conn)
    conn.close()
    profile = tmp_path / "profile.yaml"
    profile.write_text(PROFILE_YAML, encoding="utf-8")
    monkeypatch.setattr(rejeu, "PROFILE_PATH", profile)
    rejeux = tmp_path / "rejeux"
    monkeypatch.setattr(rejeu, "REJEUX_DIR", rejeux)
    return {"db": db, "rejeux": rejeux}


def _ajouter(
    db,
    offer_id: int,
    *,
    cv_at: str,
    intitule: str | None = None,
    entreprise: str | None = None,
    lieu: str = "Bruxelles, Belgique",
    titre_fr: str | None = None,
    titre_en: str | None = "absent-par-defaut",
    titre_enregistre: str | None = None,
    envoi: str = "envoyee",
    domain: str = "ia_generative",
    techs: list[dict] | None = None,
    lead: str | None = None,
) -> None:
    """Une offre et son CV. `envoi` : « envoyee », « annulee » ou « retenue »."""
    intitule = intitule or f"Intitulé {offer_id}"
    entreprise = entreprise or f"Entreprise{offer_id}"
    titre_fr = titre_fr or f"TitreFR-{offer_id}"
    if titre_en == "absent-par-defaut":
        titre_en = f"TitleEN-{offer_id}"
    lead = lead or f"Paragraphe de profil {offer_id}."
    techs = techs if techs is not None else [{"name": "Python", "importance": "core"}]
    faits = {"seniority_required": "junior", "techs_required": techs, "domain": domain}
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "INSERT INTO offers (id, source, source_id, fingerprint, title, company, "
            "location, extracted_facts_json) VALUES (?, 'test', ?, 'fp', ?, ?, ?, ?)",
            (offer_id, str(offer_id), intitule, entreprise, lieu, json.dumps(faits)),
        )
        conn.execute(
            "INSERT INTO cvs (offer_id, statut, html, titre, en_html, created_at, "
            "profil) VALUES (?, 'done', ?, ?, ?, ?, 'base')",
            (
                offer_id,
                _cv_html(titre_fr, lead),
                titre_enregistre or titre_fr,
                _cv_html(titre_en, "Profile.") if titre_en else None,
                cv_at,
            ),
        )
        etat = "retenue" if envoi == "retenue" else "envoyee"
        conn.execute(
            "INSERT INTO etats_offre (offer_id, etat) VALUES (?, ?)",
            (offer_id, "retenue" if envoi == "annulee" else etat),
        )
        conn.execute(
            "INSERT INTO historique_gestes (offer_id, geste, etat_depart, etat_arrivee, "
            "effet_at, enregistre_at, annule_at) VALUES (?, 'retenir', 'a_trier', "
            "'retenue', ?, ?, NULL)",
            (offer_id, cv_at, cv_at),
        )
        if envoi in ("envoyee", "annulee"):
            conn.execute(
                "INSERT INTO historique_gestes (offer_id, geste, etat_depart, "
                "etat_arrivee, effet_at, enregistre_at, annule_at) VALUES "
                "(?, 'marquer_envoyee', 'retenue', 'envoyee', ?, ?, ?)",
                (
                    offer_id,
                    cv_at[:10],
                    cv_at,
                    "2026-11-28T10:00:00+00:00" if envoi == "annulee" else None,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _result(structured_output=None, *, is_error=False, result=None, cost=0.002):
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


def _entreprise_de(prompt: str) -> str:
    for ligne in prompt.splitlines():
        if ligne.startswith("Entreprise : "):
            return ligne.removeprefix("Entreprise : ").strip()
    raise AssertionError("demande sans entreprise")


class FauxModele:
    """Remplace `query` : rend, pour chaque demande, la réponse choisie par
    `reponse(entreprise)` ; `None` rend une réponse valide par défaut."""

    def __init__(self, reponse=None):
        self.demandes: list[str] = []
        self.options: list = []
        self._reponse = reponse or (lambda _e: None)

    async def query(self, *, prompt, options):
        self.demandes.append(prompt)
        self.options.append(options)
        entreprise = _entreprise_de(prompt)
        rep = self._reponse(entreprise)
        if isinstance(rep, Exception):
            raise rep
        if rep == "lent":
            await asyncio.sleep(5)
        if isinstance(rep, ResultMessage):
            yield rep
            return
        if rep is None:
            numero = entreprise.removeprefix("Entreprise")
            rep = {
                "titre_fr": f"Modèle FR n{numero}",
                "titre_en": f"Model EN n{numero}",
                "base": "offre",
            }
        yield _result(rep)


@pytest.fixture
def faux(monkeypatch):
    modele = FauxModele()
    monkeypatch.setattr(titre_modele, "query", modele.query)
    return modele


def _lancer(capsys, argv=None) -> tuple[int, str]:
    code = rejeu.main(argv if argv is not None else ["--depuis", DEPUIS])
    return code, capsys.readouterr().out


def _rapport(env) -> dict:
    fichiers = list(env["rejeux"].glob("*.json"))
    assert len(fichiers) == 1, fichiers
    return json.loads(fichiers[0].read_text(encoding="utf-8"))


def _lignes(env) -> dict[int, dict]:
    return {ligne["offre_id"]: ligne for ligne in _rapport(env)["lignes"]}


def _demande_de(faux: FauxModele, entreprise: str) -> str:
    trouvees = [d for d in faux.demandes if _entreprise_de(d) == entreprise]
    assert len(trouvees) == 1
    return trouvees[0]


def _base_six(db):
    """6 candidatures envoyées : 2 avant --depuis, 4 depuis, générées dans un
    ordre qui n'est pas celui de leur numéro."""
    _ajouter(db, 1, cv_at="2026-11-10T09:00:00+00:00")
    _ajouter(db, 2, cv_at="2026-11-15T23:59:00+00:00")
    _ajouter(db, 6, cv_at="2026-11-16T08:00:00+00:00")
    _ajouter(db, 4, cv_at="2026-11-18T08:00:00+00:00")
    _ajouter(db, 3, cv_at="2026-11-17T08:00:00+00:00")
    _ajouter(db, 5, cv_at="2026-11-20T08:00:00+00:00")


class TestCritere13QuellesCandidatures:
    def test_quatre_appels_dans_l_ordre_de_generation(self, env, faux, capsys):
        _base_six(env["db"])
        code, _ = _lancer(capsys)
        assert code == 0
        ordre = [_entreprise_de(d) for d in faux.demandes]
        assert ordre == ["Entreprise6", "Entreprise3", "Entreprise4", "Entreprise5"]
        assert [ligne["offre_id"] for ligne in _rapport(env)["lignes"]] == [6, 3, 4, 5]


class TestCritere14RetenueNonEnvoyee:
    def test_ni_rejouee_ni_exemple(self, env, faux, capsys):
        _ajouter(env["db"], 1, cv_at="2026-11-10T09:00:00+00:00", envoi="retenue")
        _ajouter(env["db"], 2, cv_at="2026-11-17T09:00:00+00:00", envoi="retenue")
        _ajouter(env["db"], 3, cv_at="2026-11-18T09:00:00+00:00")
        _lancer(capsys)
        assert [_entreprise_de(d) for d in faux.demandes] == ["Entreprise3"]
        assert "TitreFR-1" not in faux.demandes[0]
        assert "TitleEN-1" not in faux.demandes[0]


class TestCritere15EnvoiAnnule:
    def test_ni_rejouee_ni_exemple(self, env, faux, capsys):
        _ajouter(env["db"], 1, cv_at="2026-11-10T09:00:00+00:00", envoi="annulee")
        _ajouter(env["db"], 2, cv_at="2026-11-17T09:00:00+00:00", envoi="annulee")
        _ajouter(env["db"], 3, cv_at="2026-11-18T09:00:00+00:00")
        _lancer(capsys)
        assert [_entreprise_de(d) for d in faux.demandes] == ["Entreprise3"]
        assert "TitreFR-1" not in faux.demandes[0]
        assert "TitleEN-1" not in faux.demandes[0]


class TestCritere16CeQueLeModeleRecoit:
    def test_demande_porte_les_elements_de_l_offre(self, env, faux, capsys):
        _ajouter(
            env["db"],
            7,
            cv_at="2026-11-18T09:00:00+00:00",
            intitule="Generative AI Engineer (VIE) - Brussels",
            entreprise="Proximus",
            lieu="Bruxelles, Belgique",
            domain="ia_generative",
            techs=[
                {"name": "LangGraph", "importance": "core"},
                {"name": "Kubernetes", "importance": "nice_to_have"},
            ],
            lead="Ingénieur IA qui livre des agents en production.",
        )
        _lancer(capsys)
        demande = _demande_de(faux, "Proximus")
        assert "Generative AI Engineer" in demande
        assert "Generative AI Engineer (VIE) - Brussels" not in demande
        assert "Bruxelles, Belgique" in demande
        assert "ia_generative" in demande
        assert "LangGraph" in demande
        assert "Kubernetes" not in demande
        assert "Ingénieur IA qui livre des agents en production." in demande


class TestCritere17Consigne:
    def test_consigne_mot_pour_mot(self, env, faux, capsys):
        _ajouter(env["db"], 1, cv_at="2026-11-18T09:00:00+00:00")
        _lancer(capsys)
        assert len(faux.demandes) == 1
        assert CONSIGNE_H4 in faux.demandes[0]


class TestCritere18Exemples:
    def test_exemples_plus_anciens_avec_leurs_titres(self, env, faux, capsys):
        _ajouter(
            env["db"],
            1,
            cv_at="2026-11-10T09:00:00+00:00",
            intitule="Forward Deployed Engineer",
            titre_fr="Ingénieur IA générative",
            titre_en="Generative AI Engineer",
        )
        _ajouter(
            env["db"],
            2,
            cv_at="2026-11-12T09:00:00+00:00",
            intitule="Développeur Python H/F",
            titre_fr="Développeur Python",
            titre_en=None,
        )
        _ajouter(env["db"], 3, cv_at="2026-11-18T09:00:00+00:00")
        _lancer(capsys)
        demande = _demande_de(faux, "Entreprise3")
        for attendu in (
            "Forward Deployed Engineer",
            "Ingénieur IA générative",
            "Generative AI Engineer",
            "Développeur Python H/F",
            "Développeur Python",
        ):
            assert attendu in demande

    def test_premiere_candidature_rejouee_recoit_les_plus_anciennes(
        self, env, faux, capsys
    ):
        _ajouter(env["db"], 1, cv_at="2026-11-10T09:00:00+00:00")
        _ajouter(env["db"], 2, cv_at="2026-11-17T09:00:00+00:00")
        _ajouter(env["db"], 3, cv_at="2026-11-18T09:00:00+00:00")
        _lancer(capsys)
        assert "TitreFR-1" in _demande_de(faux, "Entreprise2")
        demande3 = _demande_de(faux, "Entreprise3")
        assert "TitreFR-1" in demande3 and "TitreFR-2" in demande3


class TestCritere19NiLaSienneNiLesPlusRecentes:
    def test_titres_absents(self, env, faux, capsys):
        _base_six(env["db"])
        _lancer(capsys)
        ordre_cv = [1, 2, 6, 3, 4, 5]
        for rang, offer_id in enumerate(ordre_cv):
            if offer_id in (1, 2):
                continue
            demande = _demande_de(faux, f"Entreprise{offer_id}")
            for plus_recent in ordre_cv[rang:]:
                assert f"TitreFR-{plus_recent}" not in demande
                assert f"TitleEN-{plus_recent}" not in demande
            for plus_ancien in ordre_cv[:rang]:
                assert f"TitreFR-{plus_ancien}" in demande


class TestCritere20VingtExemplesAuPlus:
    def test_les_20_plus_recentes(self, env, faux, capsys):
        for i in range(1, 26):
            _ajouter(
                env["db"],
                i,
                cv_at=f"2026-10-{i:02d}T09:00:00+00:00",
                intitule=f"Intitule-{i:02d}-fin",
                titre_fr=f"Titre-{i:02d}-fin",
                titre_en=f"Title-{i:02d}-end",
            )
        _ajouter(env["db"], 99, cv_at="2026-11-18T09:00:00+00:00")
        _lancer(capsys)
        demande = _demande_de(faux, "Entreprise99")
        for i in range(6, 26):
            assert f"Titre-{i:02d}-fin" in demande
            assert f"Title-{i:02d}-end" in demande
        for i in range(1, 6):
            assert f"Titre-{i:02d}-fin" not in demande
            assert f"Title-{i:02d}-end" not in demande
            assert f"Intitule-{i:02d}-fin" not in demande


class TestCritere21TitreDeReferenceFrancais:
    def test_titre_lu_dans_le_cv_enregistre(self, env, faux, capsys):
        _ajouter(
            env["db"],
            1,
            cv_at="2026-11-18T09:00:00+00:00",
            titre_fr="Développeur back-end Java",
            titre_enregistre="JUNIOR BACK END DEV",
        )
        _lancer(capsys)
        assert _lignes(env)[1]["reference_fr"] == "Développeur back-end Java"


class TestCritere22TitreDeReferenceAnglais:
    def test_cv_anglais_ou_tiret(self, env, faux, capsys):
        _ajouter(
            env["db"], 1, cv_at="2026-11-18T09:00:00+00:00", titre_en="Java Developer"
        )
        _ajouter(env["db"], 2, cv_at="2026-11-19T09:00:00+00:00", titre_en=None)
        _lancer(capsys)
        lignes = _lignes(env)
        assert lignes[1]["reference_en"] == "Java Developer"
        assert lignes[2]["reference_en"] == "-"


def _une_reponse(env, monkeypatch, capsys, reponse, **offre):
    modele = FauxModele(lambda _e: reponse)
    monkeypatch.setattr(titre_modele, "query", modele.query)
    _ajouter(env["db"], 1, cv_at="2026-11-18T09:00:00+00:00", **offre)
    _lancer(capsys)
    return _lignes(env)[1]


def _plancher(ligne, motif, nettoye):
    assert ligne["titre_nettoye"] == nettoye
    assert ligne["titre_modele_fr"] == nettoye
    assert ligne["titre_modele_en"] == nettoye
    assert ligne["base"] == "plancher"
    assert ligne["motif"] == motif


class TestCritere23ReponseValide:
    @pytest.mark.parametrize("base", ["offre", "profil"])
    def test_trois_valeurs(self, env, monkeypatch, capsys, base):
        ligne = _une_reponse(
            env,
            monkeypatch,
            capsys,
            {"titre_fr": "Ingénieur IA", "titre_en": "AI Engineer", "base": base},
        )
        assert ligne["titre_modele_fr"] == "Ingénieur IA"
        assert ligne["titre_modele_en"] == "AI Engineer"
        assert ligne["base"] == base


class TestCritere24TitreVide:
    @pytest.mark.parametrize(
        "reponse",
        [
            {"titre_fr": "", "titre_en": "AI Engineer", "base": "offre"},
            {"titre_fr": "Ingénieur IA", "titre_en": "  ", "base": "offre"},
        ],
    )
    def test_plancher(self, env, monkeypatch, capsys, reponse):
        ligne = _une_reponse(
            env, monkeypatch, capsys, reponse, intitule="Data Engineer (VIE)"
        )
        _plancher(ligne, "titre vide", "Data Engineer")


class TestCritere25TitreTropLong:
    def test_plancher(self, env, monkeypatch, capsys):
        reponse = {"titre_fr": "x" * 71, "titre_en": "AI Engineer", "base": "offre"}
        ligne = _une_reponse(
            env, monkeypatch, capsys, reponse, intitule="Data Engineer (VIE)"
        )
        _plancher(ligne, "titre trop long", "Data Engineer")

    def test_70_caracteres_passent(self, env, monkeypatch, capsys):
        reponse = {"titre_fr": "x" * 70, "titre_en": "AI Engineer", "base": "offre"}
        ligne = _une_reponse(env, monkeypatch, capsys, reponse)
        assert ligne["base"] == "offre"


class TestCritere26PlusieursLignes:
    def test_plancher(self, env, monkeypatch, capsys):
        reponse = {"titre_fr": "Ingénieur\nIA", "titre_en": "AI", "base": "offre"}
        ligne = _une_reponse(
            env, monkeypatch, capsys, reponse, intitule="Data Engineer (VIE)"
        )
        _plancher(ligne, "titre sur plusieurs lignes", "Data Engineer")


class TestCritere27NomDeLEntreprise:
    def test_plancher_casse_ignoree(self, env, monkeypatch, capsys):
        reponse = {
            "titre_fr": "Ingénieur IA",
            "titre_en": "AI Engineer at PROXIMUS",
            "base": "offre",
        }
        ligne = _une_reponse(
            env,
            monkeypatch,
            capsys,
            reponse,
            intitule="Data Engineer (VIE)",
            entreprise="Proximus",
        )
        _plancher(ligne, "nom de l'entreprise dans le titre", "Data Engineer")


class TestCritere28ReponseIllisible:
    @pytest.mark.parametrize(
        "reponse",
        [
            {"titre_fr": "Ingénieur IA", "titre_en": "AI Engineer", "base": "autre"},
            {"titre_fr": "Ingénieur IA"},
            _result(None, result="pas du json"),
        ],
    )
    def test_plancher(self, env, monkeypatch, capsys, reponse):
        ligne = _une_reponse(
            env, monkeypatch, capsys, reponse, intitule="Data Engineer (VIE)"
        )
        _plancher(ligne, "réponse illisible", "Data Engineer")


class TestCritere29AppelEnEchec:
    @pytest.mark.parametrize("panne", ["exception", "sdk_en_erreur", "delai"], ids=str)
    def test_plancher_et_va_au_bout(self, env, monkeypatch, capsys, panne):
        monkeypatch.setattr(titre_modele, "TIMEOUT_S", 0.05)
        reponses = {
            "exception": RuntimeError("panne"),
            "sdk_en_erreur": _result(None, is_error=True),
            "delai": "lent",
        }

        def reponse(entreprise):
            return reponses[panne] if entreprise == "Entreprise1" else None

        modele = FauxModele(reponse)
        monkeypatch.setattr(titre_modele, "query", modele.query)
        _ajouter(
            env["db"],
            1,
            cv_at="2026-11-18T09:00:00+00:00",
            intitule="Data Engineer (VIE)",
        )
        _ajouter(env["db"], 2, cv_at="2026-11-19T09:00:00+00:00")
        code, _ = _lancer(capsys)
        assert code == 0
        lignes = _lignes(env)
        _plancher(lignes[1], "appel en échec", "Data Engineer")
        assert lignes[2]["base"] == "offre"


class TestCritere30PasDeRelance:
    def test_quatre_appels(self, env, monkeypatch, capsys):
        modele = FauxModele(
            lambda e: RuntimeError("panne") if e == "Entreprise4" else None
        )
        monkeypatch.setattr(titre_modele, "query", modele.query)
        _base_six(env["db"])
        _lancer(capsys)
        assert len(modele.demandes) == 4


class TestModeleSansOutil:
    def test_haiku_sans_outil(self, env, faux, capsys):
        _ajouter(env["db"], 1, cv_at="2026-11-18T09:00:00+00:00")
        _lancer(capsys)
        assert len(faux.options) == 1
        options = faux.options[0]
        assert options.model == "haiku"
        assert options.tools == []
        assert options.allowed_tools == []
        assert options.disallowed_tools


CHAMPS_LIGNE = [
    "offre_id",
    "entreprise",
    "intitule",
    "titre_nettoye",
    "titre_modele_fr",
    "titre_modele_en",
    "base",
    "motif",
    "reference_fr",
    "reference_en",
    "duree_s",
    "cause",
]


class TestCritere31CeQuIlRend:
    def test_page_et_json_memes_lignes(self, env, faux, capsys):
        _base_six(env["db"])
        _, sortie = _lancer(capsys)
        pages = list(env["rejeux"].glob("*.html"))
        jsons = list(env["rejeux"].glob("*.json"))
        assert len(pages) == 1 and len(jsons) == 1
        assert str(pages[0]) in sortie
        assert str(jsons[0]) in sortie
        lignes = _rapport(env)["lignes"]
        assert len(lignes) == 4
        page = pages[0].read_text(encoding="utf-8")
        for ligne in lignes:
            assert sorted(ligne) == sorted(CHAMPS_LIGNE)
            for champ in CHAMPS_LIGNE:
                valeur = ligne[champ]
                if valeur:
                    assert str(valeur) in page, (champ, valeur)


class TestCritere32EnTete:
    def test_comptes_cout_et_duree(self, env, monkeypatch, capsys):
        def reponse(entreprise):
            return {
                "Entreprise6": {
                    "titre_fr": "TitreFR-6",
                    "titre_en": "titleen-6 ",
                    "base": "offre",
                },
                "Entreprise3": {
                    "titre_fr": " titrefr-3",
                    "titre_en": "Autre",
                    "base": "profil",
                },
                "Entreprise4": RuntimeError("panne"),
            }.get(entreprise)

        modele = FauxModele(reponse)
        monkeypatch.setattr(titre_modele, "query", modele.query)
        _base_six(env["db"])
        _lancer(capsys)
        entete = _rapport(env)["entete"]
        assert entete["modele"] == "haiku"
        assert entete["depuis"] == DEPUIS
        assert entete["nb_rejouees"] == 4
        assert entete["nb_plancher"] == 1
        assert entete["identiques_fr"] == 2
        assert entete["identiques_en"] == 1
        assert entete["cout_usd"] == pytest.approx(0.006)
        assert entete["duree_s"] >= 0
        page = next(env["rejeux"].glob("*.html")).read_text(encoding="utf-8")
        for libelle in (
            "Modèle",
            "haiku",
            DEPUIS,
            "Candidatures rejouées",
            "plancher",
            "Identiques en français",
            "Identiques en anglais",
            "Coût total",
            "Durée totale",
        ):
            assert libelle in page


class TestCritere33MLflow:
    def test_run_enregistre(self, env, faux, capsys):
        _base_six(env["db"])
        _lancer(capsys)
        client = MlflowClient()
        experience = client.get_experiment_by_name("cv-titre-rejeu")
        assert experience is not None
        runs = client.search_runs([experience.experiment_id])
        assert len(runs) == 1
        run = runs[0]
        assert run.data.params["modele"] == "haiku"
        assert run.data.params["depuis"] == DEPUIS
        assert run.data.params["max_exemples"] == "20"
        for mesure in (
            "nb_rejouees",
            "nb_plancher",
            "identiques_fr",
            "identiques_en",
            "cout_usd",
            "duree_s",
        ):
            assert mesure in run.data.metrics
        assert run.data.metrics["nb_rejouees"] == 4
        artefacts = [a.path for a in client.list_artifacts(run.info.run_id)]
        assert any(a.endswith(".html") for a in artefacts)


class TestCritere34RienDansLaBase:
    def test_base_identique_octet_pour_octet(self, env, faux, capsys):
        _base_six(env["db"])
        avant = hashlib.sha256(env["db"].read_bytes()).hexdigest()
        _lancer(capsys)
        apres = hashlib.sha256(env["db"].read_bytes()).hexdigest()
        assert avant == apres
        assert len(faux.demandes) == 4


class TestCritere35DepuisInvalide:
    @pytest.mark.parametrize(
        "argv", [[], ["--depuis", "16/11/2026"], ["--depuis", "2026-13-45"]], ids=str
    )
    def test_message_et_aucun_appel(self, env, faux, capsys, argv):
        _base_six(env["db"])
        code, sortie = _lancer(capsys, argv)
        assert code != 0
        assert "AAAA-MM-JJ" in sortie
        assert faux.demandes == []


class TestCritere36AucuneCandidature:
    def test_message_et_rend_zero(self, env, faux, capsys):
        _ajouter(env["db"], 1, cv_at="2026-11-10T09:00:00+00:00")
        code, sortie = _lancer(capsys)
        assert code == 0
        assert f"aucune candidature envoyée depuis {DEPUIS}" in sortie
        assert faux.demandes == []


class TestCritere37GardeFou:
    def test_sans_simulation_tout_au_plancher(self, env, capsys):
        _base_six(env["db"])
        code, _ = _lancer(capsys)
        assert code == 0
        lignes = _rapport(env)["lignes"]
        assert len(lignes) == 4
        for ligne in lignes:
            assert ligne["base"] == "plancher"
            assert ligne["motif"] == "appel en échec"
