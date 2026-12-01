import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from orchestrator.job_search.paths import DB_PATH


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS offers (
            id                   INTEGER PRIMARY KEY,
            source               TEXT NOT NULL,
            source_id            TEXT NOT NULL,
            fingerprint          TEXT NOT NULL,
            title                TEXT,
            company              TEXT,
            location             TEXT,
            remote               INTEGER,
            contract_type        TEXT,
            nature_contract      TEXT,
            alternance           INTEGER NOT NULL DEFAULT 0,
            full_time            INTEGER,
            company_size         TEXT,
            experience_required  TEXT,
            rome_code            TEXT,
            rome_label           TEXT,
            url                  TEXT,
            fetched_at           TEXT,
            description          TEXT,
            seen_candidat        INTEGER NOT NULL DEFAULT 0,
            extracted_facts_json TEXT,
            UNIQUE(source, source_id)
        );

        CREATE TABLE IF NOT EXISTS verdicts (
            id         INTEGER PRIMARY KEY,
            offer_id   INTEGER REFERENCES offers(id),
            status     TEXT,
            created_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_offers_fingerprint ON offers(fingerprint);

        CREATE TABLE IF NOT EXISTS expirations (
            id               INTEGER PRIMARY KEY,
            offer_id         INTEGER NOT NULL REFERENCES offers(id),
            employer_url     TEXT,
            expired          INTEGER NOT NULL DEFAULT 0,
            last_checked_at  TEXT,
            checks_json      TEXT,  -- JSON array [{url, status_code, checked_at}] (EXE-76)
            UNIQUE(offer_id)
        );

        CREATE TABLE IF NOT EXISTS human_reviews (
            offer_id          TEXT PRIMARY KEY,
            ratings_json      TEXT NOT NULL,
            ai_snapshot_json  TEXT NOT NULL,
            global_audit_text TEXT,
            global_score      INTEGER,
            seen_at_review    INTEGER NOT NULL DEFAULT 0,
            created_at        TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS fiches_entreprise (
            id                    INTEGER PRIMARY KEY,
            offer_id              INTEGER NOT NULL REFERENCES offers(id),
            statut                TEXT NOT NULL DEFAULT 'pending', -- pending|done|error
            mode                  TEXT,   -- entreprise|offre_seule
            presentation          TEXT,   -- paragraphe de présentation de l'entreprise
            employeur_nom         TEXT,
            employeur_entite      TEXT,
            employeur_type_source TEXT,   -- direct|agence|agregateur|inconnu
            employeur_confiance   TEXT,   -- sur|probable|non_trouve
            employeur_methode     TEXT,
            employeur_urls_json   TEXT,   -- JSON array de strings
            employeur_site        TEXT,   -- adresse du site officiel, http(s) seulement (EXE-172)
            points_json           TEXT,   -- JSON array [{position,citation,url,tas,explication,pour_lettre,famille,date}]
            manques_json          TEXT,   -- JSON array de strings (EXE-170)
            alertes_json          TEXT,   -- JSON array de strings (EXE-170)
            sources_json          TEXT,   -- JSON array [{titre,url}] (EXE-170)
            avis_entreprise       TEXT,   -- mon avis sur l'entreprise, jamais envoyé à un modèle (EXE-170)
            session_id            TEXT,
            cost_usd              REAL,
            tools_called_json     TEXT,   -- JSON array des outils effectivement appelés
            api_key_source        TEXT,
            prompt_text           TEXT,   -- prompt envoyé (audit invariant)
            error_message         TEXT,
            created_at            TEXT NOT NULL,
            UNIQUE(offer_id)
        );

        CREATE TABLE IF NOT EXISTS cvs (
            id                       INTEGER PRIMARY KEY,
            offer_id                 INTEGER NOT NULL REFERENCES offers(id),
            statut                   TEXT NOT NULL DEFAULT 'pending', -- pending|done|error
            html                     TEXT,
            titre                    TEXT,
            localisation             TEXT,
            au_cv_json               TEXT,  -- JSON array : compétences du bloc généré (critère 19)
            demande_sans_y_etre_json TEXT,  -- JSON array : technos offre absentes du CV (critère 20)
            ajouts_permis_json       TEXT,  -- JSON array : ajouts calculés côté code (audit)
            groupes_json             TEXT,  -- JSON [{label, items}] : état courant du bloc (EXE-59)
            notions_json             TEXT,  -- JSON array : notions courantes (EXE-59)
            seuil_utilise            INTEGER, -- seuil de niveau au moment de ce calcul (critère 16)
            session_id               TEXT,
            cost_usd                 REAL,
            prompt_text              TEXT,  -- prompt envoyé (audit invariant)
            error_message            TEXT,
            created_at               TEXT NOT NULL,
            marque_pret_at           TEXT,  -- EXE-101 : date/heure de ma marque « Prête », NULL sinon
            en_html                  TEXT,  -- EXE-183 : CV anglais, traduction pure, NULL si absent
            en_error_message         TEXT,  -- EXE-183 : message si le CV anglais de référence manque (critère 23)
            profil                   TEXT,  -- EXE-184 : base|claude, calculé en Python (critères 1, 3, 5)
            profil_motif             TEXT,  -- EXE-184 : technos_offre|fiche_entreprise|aucune_mention|manuel
            UNIQUE(offer_id)
        );

        CREATE TABLE IF NOT EXISTS cv_settings (
            id           INTEGER PRIMARY KEY CHECK (id = 1), -- ligne unique (EXE-130)
            titre_defaut TEXT  -- titre des prochains CV générés, NULL = intitulé de l'offre
        );

        CREATE TABLE IF NOT EXISTS cv_corrections (
            id         INTEGER PRIMARY KEY,
            offer_id   INTEGER NOT NULL REFERENCES offers(id),
            action     TEXT NOT NULL, -- ajout|retrait (EXE-59)
            competence TEXT NOT NULL,
            maitrisee  INTEGER NOT NULL, -- 1 si dans un groupe, 0 si dans « Notions en : »
            groupe     TEXT, -- groupe touché ; NULL si l'action porte sur les notions
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS lettres (
            id                        INTEGER PRIMARY KEY,
            offer_id                  INTEGER NOT NULL REFERENCES offers(id),
            statut                    TEXT NOT NULL DEFAULT 'aucune', -- aucune|pending|done|error
            points_choisis_json       TEXT,  -- hérité (EXE-65 §H2) ; non lu par la génération depuis EXE-162
            points_choisis_origine    TEXT,  -- systeme|moi ; NULL = choix jamais posé (EXE-127)
            texte                     TEXT,
            tournures_signalees_json  TEXT,  -- JSON array des tournures interdites trouvées
            nb_mots                   INTEGER,
            depasse_longueur          INTEGER, -- 1 si nb_mots > 250 (EXE-162)
            modele                    TEXT,  -- nom du modèle fixé, enregistré (critère 21)
            modele_juge               TEXT,  -- EXE-169 : modèle du juge (opus, fixe), à part de modele
            session_id                TEXT,
            cost_usd                  REAL,
            prompt_text               TEXT,  -- hérité ; non écrit depuis EXE-162 (remplacé par appels_json)
            error_message             TEXT,
            created_at                TEXT NOT NULL,
            regeneration_en_cours     INTEGER NOT NULL DEFAULT 0, -- EXE-66
            regeneration_error        TEXT,  -- EXE-66 : dernier échec de régénération, distinct de error_message
            marque_pret_at            TEXT,  -- EXE-101 : date/heure de ma marque « Prête », NULL sinon
            fait_retenu_json          TEXT,  -- EXE-162 : fait de la fiche retenu par le tamis ; NULL = générique
            texte_type_id             TEXT,  -- EXE-162 : id du texte type du répertoire choisi par le tamis
            nb_tours                  INTEGER, -- EXE-162 : nombre de tours de la boucle (critère 5)
            raison_fin                TEXT,  -- EXE-162 : raison de fin de la boucle (critères 5, 9)
            jugement_json             TEXT,  -- EXE-162 : les quatre rubriques du juge sur la lettre finale
            releve_json               TEXT,  -- EXE-162 : dernier relevé du vérificateur (critère 5, 22)
            appels_json               TEXT,  -- EXE-162 : trace demande/réponse de chaque appel de la boucle
            faits_ecartes_json        TEXT NOT NULL DEFAULT '[]', -- EXE-162 : faits écartés (citation+lien)
            angle                     TEXT,  -- EXE-171 : mon angle d'accroche, remplace le choix du tamis
            decision                  TEXT NOT NULL DEFAULT 'a_decider', -- EXE-195 : a_decider|demandee|sans_lettre
            UNIQUE(offer_id)
        );

        CREATE TABLE IF NOT EXISTS lettre_versions (
            id                        INTEGER PRIMARY KEY,
            offer_id                  INTEGER NOT NULL REFERENCES offers(id),
            texte                     TEXT NOT NULL,
            tournures_signalees_json  TEXT,
            nb_mots                   INTEGER,
            depasse_longueur          INTEGER,
            origine                   TEXT NOT NULL, -- modele|moi (EXE-66)
            created_at                TEXT NOT NULL,
            fait_retenu_json          TEXT,  -- EXE-162 : fait retenu derrière cette version (critère 7)
            modele                    TEXT,  -- EXE-166 : modèle qui a écrit cette version ; NULL si origine='moi'
            modele_juge               TEXT,  -- EXE-169 : modèle du juge ; NULL si origine='moi'
            jugement_json             TEXT,  -- EXE-169 : les quatre rubriques du juge sur cette version
            nb_tours                  INTEGER, -- EXE-169 : nombre de tours de la boucle pour cette version
            raison_fin                TEXT,  -- EXE-169 : raison de fin de la boucle pour cette version
            angle_utilise             TEXT,  -- EXE-171 : angle qui a produit cette version ; NULL sinon
            repartie_de_ma_lettre     INTEGER NOT NULL DEFAULT 0, -- EXE-173 : version écrite par la boucle repartie d'une version « moi »
            appels_json               TEXT,  -- EXE-174 : appels de la génération qui a produit cette version ; NULL si aucun
            trace_id                  TEXT   -- EXE-174 : identifiant de la trace MLflow ; NULL si MLflow n'a pas pu écrire ou si appels_json est NULL
        );

        CREATE TABLE IF NOT EXISTS mails (
            id          INTEGER PRIMARY KEY,
            offer_id    INTEGER NOT NULL REFERENCES offers(id),
            objet       TEXT NOT NULL,
            corps       TEXT NOT NULL,
            origine     TEXT NOT NULL, -- modele|moi (EXE-176)
            modele      TEXT,          -- modèle qui a généré ce mail ; NULL si origine='moi'
            appel_json  TEXT,          -- trace de l'appel (modele, duree_s, cout_usd, demande, reponse) ; NULL si origine='moi'
            created_at  TEXT NOT NULL,
            UNIQUE(offer_id)
        );

        CREATE TABLE IF NOT EXISTS lettres_en (
            id               INTEGER PRIMARY KEY,
            offer_id         INTEGER NOT NULL REFERENCES offers(id),
            texte            TEXT NOT NULL, -- texte anglais courant (EXE-209)
            texte_fr_source  TEXT NOT NULL, -- texte français envoyé au modèle
            origine          TEXT NOT NULL, -- modele|moi
            modele           TEXT NOT NULL, -- modèle de la dernière traduction
            appel_json       TEXT,          -- trace de la dernière traduction
            created_at       TEXT NOT NULL, -- date de la dernière traduction
            updated_at       TEXT NOT NULL, -- date du dernier enregistrement
            UNIQUE(offer_id)
        );

        CREATE TABLE IF NOT EXISTS ajouts (
            id               INTEGER PRIMARY KEY,
            url              TEXT,  -- NULL : texte collé sans URL (EXE-82)
            texte            TEXT,  -- texte collé envoyé, rendu pour le reproposer (EXE-82)
            -- en_cours|termine|filtree|hors_perimetre|texte_a_coller|echec|deja_en_base (EXE-79)
            statut           TEXT NOT NULL DEFAULT 'en_cours',
            offer_id         INTEGER REFERENCES offers(id),
            categorie        TEXT,
            raison           TEXT,  -- raison du filtre dur si « filtrée »
            causes_json      TEXT,  -- JSON array des causes si « hors périmètre »
            message          TEXT,
            created_at       TEXT NOT NULL,
            finished_at      TEXT
        );

        CREATE TABLE IF NOT EXISTS parcours (
            offer_id         INTEGER PRIMARY KEY REFERENCES offers(id),
            lu_le            TEXT NOT NULL,  -- date et heure de la dernière lecture (EXE-217)
            maillons_json    TEXT NOT NULL,  -- JSON array [{site, adresse, reponse}]
            fin_forme        TEXT NOT NULL,  -- page|mail|formulaire|accueil|inconnue
            fin_adresse      TEXT,
            cle              TEXT,           -- clé de comparaison ; NULL pour une fin inconnue
            lieu_reel        TEXT,
            code_postal      TEXT,
            provinces_json   TEXT,           -- JSON array des provinces
            en_ligne_depuis  TEXT,           -- AAAA-MM-JJ
            ouverture        TEXT,           -- ouverte|fermée|non vérifiable (EXE-218)
            verifiee_le      TEXT,
            fermeture_json   TEXT,           -- JSON {signe, site, code, phrase}
            cause            TEXT,           -- cause d'un « non vérifiable » (EXE-232)
            entreprise_editx TEXT            -- entreprise que nomme l'annonce EDITx (EXE-238)
        );

        CREATE TABLE IF NOT EXISTS remises (
            offer_id   INTEGER PRIMARY KEY REFERENCES offers(id),
            remise_le  TEXT NOT NULL  -- offre remise à la main dans sa file (EXE-223)
        );

        CREATE TABLE IF NOT EXISTS verdicts_a_la_main (
            offer_id  INTEGER PRIMARY KEY REFERENCES offers(id),
            verdict   TEXT NOT NULL,  -- ouverte|fermée, dit à la main (EXE-228)
            pose_le   TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS liens_a_la_main (
            offer_id  INTEGER PRIMARY KEY REFERENCES offers(id),
            url       TEXT NOT NULL,  -- lien donné à une offre sans adresse (EXE-235)
            donne_le  TEXT NOT NULL
        );
    """)
    migrate_offers_schema(conn)
    migrate_legacy_extraction_failures(conn)
    migrate_fiches_entreprise_schema(conn)
    migrate_cvs_schema(conn)
    migrate_lettres_schema(conn)
    migrate_lettre_versions_schema(conn)
    migrate_ajouts_schema(conn)
    migrate_verdicts_schema(conn)
    migrate_parcours_schema(conn)
    run_reprise_candidatures(conn)


def migrate_ajouts_schema(conn: sqlite3.Connection) -> None:
    """EXE-82 : `url` devient facultative et `texte` est ajoutée — idempotent.

    SQLite ne lève pas un NOT NULL par ALTER : la table est reconstruite, lignes
    conservées telles quelles (`texte` vide pour les ajouts d'avant)."""
    cols = {row[1]: row for row in conn.execute("PRAGMA table_info(ajouts)")}
    if "texte" in cols and not cols["url"][3]:
        return
    conn.executescript("""
        BEGIN;
        CREATE TABLE ajouts_exe82 (
            id               INTEGER PRIMARY KEY,
            url              TEXT,
            texte            TEXT,
            statut           TEXT NOT NULL DEFAULT 'en_cours',
            offer_id         INTEGER REFERENCES offers(id),
            categorie        TEXT,
            raison           TEXT,
            causes_json      TEXT,
            message          TEXT,
            created_at       TEXT NOT NULL,
            finished_at      TEXT
        );
        INSERT INTO ajouts_exe82 (id, url, statut, offer_id, categorie, raison,
                                  causes_json, message, created_at, finished_at)
            SELECT id, url, statut, offer_id, categorie, raison,
                   causes_json, message, created_at, finished_at
            FROM ajouts;
        DROP TABLE ajouts;
        ALTER TABLE ajouts_exe82 RENAME TO ajouts;
        COMMIT;
    """)


def migrate_verdicts_schema(conn: sqlite3.Connection) -> None:
    """EXE-139 : date/heure de ma marque « Candidature envoyée », distincte du
    statut retenu/rejeté/candidaté — idempotent."""
    existing = {
        row[1] for row in conn.execute("PRAGMA table_info(verdicts)").fetchall()
    }
    if "envoyee_at" not in existing:
        conn.execute("ALTER TABLE verdicts ADD COLUMN envoyee_at TEXT")
    conn.commit()


def migrate_parcours_schema(conn: sqlite3.Connection) -> None:
    """EXE-218 : l'ouverture lue sur le parcours, sa date et le signe de
    fermeture ; EXE-232 : la cause d'un « non vérifiable » ; EXE-238 : l'entreprise
    que nomme l'annonce EDITx — idempotent. Un parcours lu avant n'en a pas."""
    existing = {
        row[1] for row in conn.execute("PRAGMA table_info(parcours)").fetchall()
    }
    colonnes = (
        "ouverture",
        "verifiee_le",
        "fermeture_json",
        "cause",
        "entreprise_editx",
    )
    for colonne in colonnes:
        if colonne not in existing:
            conn.execute(f"ALTER TABLE parcours ADD COLUMN {colonne} TEXT")
    conn.commit()


# Tables du module d'états du suivi des candidatures — tri, étape, historique
# des gestes, revue hors périmètre — séparées de `verdicts`, jamais fusionnées
# (architecture.md). Statements individuels (pas `executescript`, qui commite
# implicitement) : exécutés dans la transaction unique de
# `run_reprise_candidatures` (EXE-200, critère 6).
_SUIVI_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS etats_offre (
        offer_id INTEGER PRIMARY KEY REFERENCES offers(id),
        etat     TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS historique_gestes (
        id            INTEGER PRIMARY KEY,
        offer_id      INTEGER NOT NULL REFERENCES offers(id),
        geste         TEXT NOT NULL,
        etat_depart   TEXT NOT NULL,
        etat_arrivee  TEXT NOT NULL,
        motif         TEXT,
        effet_at      TEXT NOT NULL,
        enregistre_at TEXT NOT NULL,
        annule_at     TEXT
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_historique_gestes_offer
        ON historique_gestes(offer_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS revues_hors_perimetre (
        offer_id   INTEGER PRIMARY KEY REFERENCES offers(id),
        valeur     TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reprise_suivi_candidatures (
        id      INTEGER PRIMARY KEY CHECK (id = 1),
        done_at TEXT NOT NULL
    )
    """,
]


def _reprise_deja_faite(conn: sqlite3.Connection) -> bool:
    table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'reprise_suivi_candidatures'"
    ).fetchone()
    if table is None:
        return False
    row = conn.execute(
        "SELECT 1 FROM reprise_suivi_candidatures WHERE id = 1"
    ).fetchone()
    return row is not None


def _fichier_source(conn: sqlite3.Connection) -> Path | None:
    """Chemin du fichier EFFECTIVEMENT attaché à `conn` comme base « main »,
    ou `None` pour une base en mémoire (critère 4) — jamais `DB_PATH`, qui peut
    différer du fichier réellement migré en test (critère 1)."""
    for _, name, file in conn.execute("PRAGMA database_list"):
        if name == "main" and file:
            return Path(file)
    return None


def _poser_copie_securite(conn: sqlite3.Connection) -> None:
    """Copie de sécurité du fichier migré par `conn`, par la sauvegarde sqlite3
    intégrée (cohérente même avec une autre connexion ouverte, critère 3 — H6).
    Aucune copie pour une base sans fichier (critère 4). Passe par une connexion
    neuve dédiée à la lecture source : `conn.backup()` directement sur `conn`
    alors qu'il tient le verrou d'écriture de la transaction unique (critère 6,
    8) bloque indéfiniment (observé) — une connexion à part lit sans conflit."""
    source = _fichier_source(conn)
    if source is None:
        return
    backup_path = source.with_name(source.stem + ".avant-tck311" + source.suffix)
    source_conn = sqlite3.connect(source)
    backup_conn = sqlite3.connect(backup_path)
    try:
        source_conn.backup(backup_conn)
    finally:
        backup_conn.close()
        source_conn.close()


def run_reprise_candidatures(conn: sqlite3.Connection) -> None:
    """TCK-311/EXE-193, étendu EXE-200 (critères 1-10) : migre une base
    d'avant la fiche (`verdicts`) vers le module d'états, une seule fois
    (critère 10). Création des tables, copie de sécurité, validation et
    écritures de la reprise forment une seule transaction (critère 6) ; sûr
    entre démarrages concurrents (critère 8) par verrou d'écriture SQLite."""
    if _reprise_deja_faite(conn):
        return

    from orchestrator.job_search.suivi import reprise as suivi_reprise

    original_isolation = conn.isolation_level
    conn.isolation_level = None  # transaction pilotée à la main ci-dessous
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if _reprise_deja_faite(conn):
                conn.rollback()
                return
            suivi_reprise.valider_verdicts(conn)  # critère 9, avant toute écriture
            _poser_copie_securite(conn)  # critères 1-4, avant les tables du suivi
            for statement in _SUIVI_SCHEMA_STATEMENTS:
                conn.execute(statement)
            suivi_reprise.migrer_verdicts(conn)
            conn.execute(
                "INSERT INTO reprise_suivi_candidatures (id, done_at) VALUES (1, ?)",
                (datetime.now(timezone.utc).isoformat(),),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.isolation_level = original_isolation


def migrate_cvs_schema(conn: sqlite3.Connection) -> None:
    """Colonnes ajoutées après la première livraison (EXE-58, EXE-101) — idempotent."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(cvs)").fetchall()}
    for col in (
        "groupes_json",
        "notions_json",
        "marque_pret_at",
        "en_html",
        "en_error_message",
        "profil",
        "profil_motif",
    ):
        if col not in existing:
            conn.execute(f"ALTER TABLE cvs ADD COLUMN {col} TEXT")
    # EXE-236 : titre anglais enregistré à part, origine du titre, motif et cause
    # d'un titre au plancher, durée et coût de l'appel du modèle de titre.
    for col, col_type in (
        ("titre_en", "TEXT"),
        ("titre_origine", "TEXT"),
        ("titre_motif", "TEXT"),
        ("titre_cause", "TEXT"),
        ("titre_duree_s", "REAL"),
        ("titre_cout_usd", "REAL"),
    ):
        if col not in existing:
            _ajouter_colonne(conn, "cvs", col, col_type)
    conn.commit()


def migrate_lettres_schema(conn: sqlite3.Connection) -> None:
    """Colonnes ajoutées après la première livraison (EXE-65, EXE-66, EXE-101) — idempotent."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(lettres)").fetchall()}
    if "regeneration_en_cours" not in existing:
        conn.execute(
            "ALTER TABLE lettres ADD COLUMN regeneration_en_cours "
            "INTEGER NOT NULL DEFAULT 0"
        )
    if "regeneration_error" not in existing:
        conn.execute("ALTER TABLE lettres ADD COLUMN regeneration_error TEXT")
    if "marque_pret_at" not in existing:
        conn.execute("ALTER TABLE lettres ADD COLUMN marque_pret_at TEXT")
    if "points_choisis_origine" not in existing:
        conn.execute("ALTER TABLE lettres ADD COLUMN points_choisis_origine TEXT")
    for col in (
        "fait_retenu_json",
        "texte_type_id",
        "raison_fin",
        "jugement_json",
        "releve_json",
        "appels_json",
    ):
        if col not in existing:
            conn.execute(f"ALTER TABLE lettres ADD COLUMN {col} TEXT")
    if "nb_tours" not in existing:
        conn.execute("ALTER TABLE lettres ADD COLUMN nb_tours INTEGER")
    if "faits_ecartes_json" not in existing:
        conn.execute(
            "ALTER TABLE lettres ADD COLUMN faits_ecartes_json TEXT NOT NULL DEFAULT '[]'"
        )
    if "modele_juge" not in existing:
        conn.execute("ALTER TABLE lettres ADD COLUMN modele_juge TEXT")
    if "angle" not in existing:
        conn.execute("ALTER TABLE lettres ADD COLUMN angle TEXT")
    if "decision" not in existing:
        # EXE-195 : une ligne qui existait déjà avant ce ticket porte une
        # lettre déjà demandée (attente, génération, générée, Prête ou en
        # erreur) — jamais « à décider » ni « sans lettre », qui n'ont de sens
        # que pour un choix posé après ce ticket (critères 15, 16).
        conn.execute(
            "ALTER TABLE lettres ADD COLUMN decision TEXT NOT NULL DEFAULT 'a_decider'"
        )
        conn.execute("UPDATE lettres SET decision = 'demandee'")
    conn.commit()


def migrate_lettre_versions_schema(conn: sqlite3.Connection) -> None:
    """Colonnes ajoutées après la première livraison (EXE-162, EXE-166, EXE-169) —
    idempotente."""
    existing = {
        row[1] for row in conn.execute("PRAGMA table_info(lettre_versions)").fetchall()
    }
    if "fait_retenu_json" not in existing:
        conn.execute("ALTER TABLE lettre_versions ADD COLUMN fait_retenu_json TEXT")
    if "modele" not in existing:
        conn.execute("ALTER TABLE lettre_versions ADD COLUMN modele TEXT")
    if "modele_juge" not in existing:
        conn.execute("ALTER TABLE lettre_versions ADD COLUMN modele_juge TEXT")
    if "jugement_json" not in existing:
        conn.execute("ALTER TABLE lettre_versions ADD COLUMN jugement_json TEXT")
    if "nb_tours" not in existing:
        conn.execute("ALTER TABLE lettre_versions ADD COLUMN nb_tours INTEGER")
    if "raison_fin" not in existing:
        conn.execute("ALTER TABLE lettre_versions ADD COLUMN raison_fin TEXT")
    if "angle_utilise" not in existing:
        conn.execute("ALTER TABLE lettre_versions ADD COLUMN angle_utilise TEXT")
    if "repartie_de_ma_lettre" not in existing:
        conn.execute(
            "ALTER TABLE lettre_versions ADD COLUMN repartie_de_ma_lettre "
            "INTEGER NOT NULL DEFAULT 0"
        )
    if "appels_json" not in existing:
        conn.execute("ALTER TABLE lettre_versions ADD COLUMN appels_json TEXT")
    if "trace_id" not in existing:
        conn.execute("ALTER TABLE lettre_versions ADD COLUMN trace_id TEXT")
    conn.commit()


# Signature exacte des faits de repli produits par l'ancien `_fallback()` d'une
# extraction en échec, avant EXE-98 (scoring/extractor.py, historique figé ici).
_LEGACY_FALLBACK_FACTS_JSON = (
    '{"seniority_required":"intermediate","techs_required":[],"domain":"other",'
    '"role_level":"ic","langues_requises":[],"parse_failed":true}'
)


def migrate_legacy_extraction_failures(conn: sqlite3.Connection) -> None:
    """EXE-98 (architecture.md, exception TCK-273) : avant ce ticket, une extraction
    en échec persistait des faits de repli et finissait rangée « sans techno »,
    indiscernable d'une vraie offre sans technologie exigée. Toute offre non filtrée,
    jamais réextraite (`extraction_version IS NULL`), dont les faits enregistrés sont
    EXACTEMENT ce signal, repasse « à refaire » avec 1 essai et perd sa cause
    hors-périmètre. Idempotent : les faits sont effacés, un second passage ne
    retrouve plus la correspondance exacte."""
    conn.execute(
        """
        UPDATE offers
        SET extraction_status     = 'retry',
            extraction_attempts   = 1,
            extracted_facts_json  = NULL,
            hors_perimetre_reason = NULL,
            perimetre_causes      = NULL
        WHERE filtered_out = 0
          AND extraction_version IS NULL
          AND extraction_status IS NULL
          AND extracted_facts_json = ?
        """,
        (_LEGACY_FALLBACK_FACTS_JSON,),
    )
    conn.commit()


def migrate_fiches_entreprise_schema(conn: sqlite3.Connection) -> None:
    """Colonnes ajoutées après la première livraison + migration de données (idempotentes)."""
    existing = {
        row[1]
        for row in conn.execute("PRAGMA table_info(fiches_entreprise)").fetchall()
    }
    if "presentation" not in existing:
        conn.execute("ALTER TABLE fiches_entreprise ADD COLUMN presentation TEXT")

    # EXE-170 : dossier (manques/alertes/sources) + mon avis — idempotent.
    for col in ("manques_json", "alertes_json", "sources_json", "avis_entreprise"):
        if col not in existing:
            conn.execute(f"ALTER TABLE fiches_entreprise ADD COLUMN {col} TEXT")

    # EXE-172 : adresse du site officiel — idempotent, fiches antérieures lues sans elle.
    if "employeur_site" not in existing:
        conn.execute("ALTER TABLE fiches_entreprise ADD COLUMN employeur_site TEXT")

    # Corrections post-essai (2026-09-28) : tas 'ne_se_pretend_pas' → 'rien'. Les champs `reaction`
    # restent tels quels dans le JSON existant — plus lus ni écrits, mais non purgés (pas de perte).
    import json as _json

    for row in conn.execute(
        "SELECT offer_id, points_json FROM fiches_entreprise WHERE points_json IS NOT NULL"
    ):
        points = _json.loads(row["points_json"])
        changed = False
        for p in points:
            if p.get("tas") == "ne_se_pretend_pas":
                p["tas"] = "rien"
                changed = True
        if changed:
            conn.execute(
                "UPDATE fiches_entreprise SET points_json = ? WHERE offer_id = ?",
                (_json.dumps(points, ensure_ascii=False), row["offer_id"]),
            )
    conn.commit()


def _ajouter_colonne(
    conn: sqlite3.Connection, table: str, col: str, col_type: str
) -> None:
    """Ajoute une colonne, sans erreur si un autre démarrage vient de l'ajouter.

    Deux démarrages simultanés lisent la même liste de colonnes, puis ajoutent
    tous deux celles qui manquent : le second recevait « duplicate column name »
    et s'arrêtait. Constaté le 25 novembre 2026 au contrôle après merge du jet 60.
    """
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
    except sqlite3.OperationalError as exc:
        if "duplicate column name" not in str(exc):
            raise


def migrate_offers_schema(conn: sqlite3.Connection) -> None:
    """Apply incremental column additions/removals to an existing offers table."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(offers)").fetchall()}

    add_cols = [
        ("description", "TEXT"),
        ("seen_candidat", "INTEGER NOT NULL DEFAULT 0"),
        ("nature_contract", "TEXT"),
        ("alternance", "INTEGER NOT NULL DEFAULT 0"),
        ("full_time", "INTEGER"),
        ("company_size", "TEXT"),
        ("experience_required", "TEXT"),
        ("rome_code", "TEXT"),
        ("rome_label", "TEXT"),
        ("extracted_facts_json", "TEXT"),
        ("filtered_out", "INTEGER NOT NULL DEFAULT 0"),
        ("filter_reason", "TEXT"),
        ("category", "TEXT"),
        # chantier hors-périmètre — dérivé, recalculé à chaque rescore
        ("hors_perimetre_reason", "TEXT"),
        # chantier review humaine — colonnes d'interaction (comme seen_candidat)
        ("categorie_suggeree", "TEXT"),
        ("categorie_corrigee", "TEXT"),
        ("remarque", "TEXT"),
        ("reviewed_at", "TEXT"),
        # chantier HTML→Markdown — brut source conservé, description = dérivé MD
        ("description_raw", "TEXT"),
        # chantier divergence front — matching techs persisté au (re)score
        ("techs_matched_json", "TEXT"),
        ("techs_missing_json", "TEXT"),
        # lot G — gates éliminatoires : causes multiples (JSON list)
        ("perimetre_causes", "TEXT"),
        # staleness : timestamp du dernier (re)score — comparé à reviewed_at
        ("rescored_at", "TEXT"),
        # chantier belge — langue de rédaction de l'annonce (fr|en|nl|other)
        ("ad_language", "TEXT"),
        # TCK-211 — version de l'extraction (modèle + empreinte prompt + schéma)
        ("extraction_version", "TEXT"),
        # EXE-98/EXE-99 — état d'une extraction qui n'a pas (encore) produit de
        # faits définitifs : NULL (normal) | pending | retry | unreadable |
        # second_pass_pending (architecture.md TCK-273) | missing_text (EXE-115,
        # architecture.md « Offre sans texte »)
        ("extraction_status", "TEXT"),
        ("extraction_attempts", "INTEGER NOT NULL DEFAULT 0"),
        # EXE-99 — essais du modèle de précision sur une offre classée
        # parfait/rêve par le tri, indépendant d'extraction_attempts (lecture)
        ("second_pass_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ]
    for col, col_type in add_cols:
        if col not in existing:
            _ajouter_colonne(conn, "offers", col, col_type)

    # Renommage seen → seen_candidat (chantier vue candidat)
    if "seen" in existing and "seen_candidat" not in existing:
        conn.execute("ALTER TABLE offers RENAME COLUMN seen TO seen_candidat")

    # Suppression des anciens champs de scoring Zone A
    for col in ("score", "criteria_json"):
        if col in existing:
            conn.execute(f"ALTER TABLE offers DROP COLUMN {col}")

    # Chantier review humaine — drop scoring /10-/100 (L5)
    for col in (
        "desirability",
        "desirability_detail",
        "attainability",
        "attainability_detail",
        "score_in_category",
        "attain_tech",
        "attain_role",
        "blocked_by",
    ):
        if col in existing:
            conn.execute(f"ALTER TABLE offers DROP COLUMN {col}")

    conn.commit()
