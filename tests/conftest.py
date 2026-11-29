"""Isolation MLflow commune à toute la suite (EXE-105).

Aucun test — ancien ou nouveau — n'écrit dans le `mlflow.db` du dépôt : chaque
test pointe son propre tracking SQLite temporaire, restauré après coup. Les
tests EXE-98/99/100 appellent `run.main()`, qui démarre désormais un run MLflow ;
sans cette fixture, ils écriraient dans le fichier réel.

`orchestrator.job_search.tracking.mlflow_tracking` pointe MLflow vers le
`mlflow.db` du dépôt dès son import (effet de bord qui n'a lieu qu'une fois,
Python mettant les modules en cache) — importé ici, avant qu'aucune fixture
ne tourne, pour que la redirection ci-dessous soit toujours la dernière à
s'appliquer, sur le premier test comme sur tous les suivants.
"""

import mlflow
import pytest

import api.db as api_db
import orchestrator.job_search.cv.profil as cv_profil
import orchestrator.job_search.cv.titre_modele as cv_titre_modele
import orchestrator.job_search.mail.candidature as mail_candidature
import orchestrator.job_search.parcours.reseau as parcours_reseau
import orchestrator.job_search.paths as paths
import orchestrator.job_search.storage.db as storage_db
import orchestrator.job_search.tracking.mlflow_tracking  # noqa: F401


@pytest.fixture(autouse=True)
def _isolate_mlflow_tracking(tmp_path):
    mlflow.set_tracking_uri(f"sqlite:///{tmp_path / 'mlflow.db'}")
    yield
    mlflow.set_tracking_uri(None)


@pytest.fixture(autouse=True)
def _isolate_db_path(tmp_path, monkeypatch):
    """EXE-200, critère 5 : `DB_PATH` pointe hors de `data/` du dépôt pour
    CHAQUE test, y compris celui qui ne prépare aucun chemin lui-même — un
    test qui veut son propre fichier le repose ensuite via son propre
    monkeypatch (dernier appel gagnant), sans rien changer ici (H1 : 113
    appels à `init_db` dans 15 fichiers écrasaient la vraie base sans cette
    fixture)."""
    isole = tmp_path / "isole.sqlite"
    monkeypatch.setattr(paths, "DB_PATH", isole)
    monkeypatch.setattr(storage_db, "DB_PATH", isole)
    monkeypatch.setattr(api_db, "DB_PATH", isole)


@pytest.fixture(autouse=True)
def _isolate_mail_gabarit_paths(tmp_path, monkeypatch):
    """EXE-196, critère 16 : les deux gabarits de mail (avec et sans lettre)
    pointent hors de `data/` du dépôt pour CHAQUE test, y compris celui qui ne
    prépare aucun chemin lui-même — même raison et même convention que
    `_isolate_db_path` (dernier appel gagnant pour un test qui repose son
    propre fichier)."""
    avec_lettre = tmp_path / "mail_candidature.md"
    sans_lettre = tmp_path / "mail_candidature_sans_lettre.md"
    monkeypatch.setattr(paths, "MAIL_CANDIDATURE_PATH", avec_lettre)
    monkeypatch.setattr(paths, "MAIL_CANDIDATURE_SANS_LETTRE_PATH", sans_lettre)
    monkeypatch.setattr(mail_candidature, "MAIL_CANDIDATURE_PATH", avec_lettre)
    monkeypatch.setattr(
        mail_candidature, "MAIL_CANDIDATURE_SANS_LETTRE_PATH", sans_lettre
    )


@pytest.fixture(autouse=True)
def _isolate_profil_dev_paths(tmp_path, monkeypatch):
    """EXE-208, critère 14 : les deux fichiers du profil développeur pointent
    hors de `data/` du dépôt pour CHAQUE test — même convention que
    `_isolate_db_path` (un test qui veut son propre fichier le repose par son
    propre monkeypatch, dernier appel gagnant). Aucun fichier n'est créé ici."""
    fr = tmp_path / "profil_dev.fr.txt"
    en = tmp_path / "profil_dev.en.txt"
    monkeypatch.setattr(paths, "CV_PROFIL_DEV_FR_PATH", fr)
    monkeypatch.setattr(paths, "CV_PROFIL_DEV_EN_PATH", en)
    monkeypatch.setattr(cv_profil, "CV_PROFIL_DEV_FR_PATH", fr)
    monkeypatch.setattr(cv_profil, "CV_PROFIL_DEV_EN_PATH", en)


@pytest.fixture(autouse=True)
def _parcours_sans_reseau(monkeypatch):
    """EXE-217, H9 : le point d'appel réseau du parcours de candidature échoue
    pour CHAQUE test qui ne l'a pas remplacé. Sans ce garde-fou, un test qui lance
    une vérification ou un run irait lire de vrais sites. L'erreur levée n'est pas
    une panne réseau : la lecture de l'offre est abandonnée, et ni le run ni le
    verdict d'expiration n'en sont changés."""

    def _refus(adresse: str):
        raise RuntimeError(f"réseau interdit en test : {adresse}")

    monkeypatch.setattr(parcours_reseau, "lire", _refus)


@pytest.fixture(autouse=True)
def _parcours_sans_navigateur(monkeypatch):
    """EXE-227, critère 20 : le navigateur du parcours est impossible à lancer
    pour CHAQUE test qui ne l'a pas remplacé. Une page refusée y reste « non
    vérifiable », comme avant EXE-227. Rend la liste des lancements refusés."""
    refuses: list[bool] = []

    def _impossible(visible: bool):
        refuses.append(visible)
        raise RuntimeError("navigateur interdit en test")

    monkeypatch.setattr(parcours_reseau, "lancer", _impossible, raising=False)
    return refuses


@pytest.fixture(autouse=True)
def _titre_cv_sans_modele(monkeypatch):
    """EXE-230, critère 37 : le modèle de titre du CV est un appel impossible pour
    CHAQUE test qui ne l'a pas remplacé. Un rejeu lancé sans simulation range
    toutes ses lignes au plancher, motif « appel en échec »."""

    async def _impossible(*, prompt, options):
        raise RuntimeError("modèle de titre interdit en test")
        yield  # pragma: no cover — fait de la fonction un générateur async

    monkeypatch.setattr(cv_titre_modele, "query", _impossible)
