# job-search

Un outil qui trie des offres d'emploi à ma place, pour que je ne lise que celles qui valent la peine.

Il collecte des offres sur plusieurs sources, fait extraire par un LLM local ce que chaque offre exige, puis les classe en Python selon un profil candidat écrit en YAML. **Le système filtre et classe, il ne décide pas** : la décision de postuler reste humaine.

![Détail d'une offre : avis IA, faits extraits par le LLM, verdict](docs/img/detail-offre.png)

## Comment ça marche

```
sources ──► déduplication ──► filtres durs ──► extraction LLM ──► scoring Python ──► interface web
```

**Le LLM ne parle qu'une fois par offre, et dans un vocabulaire fermé.** À l'ingestion, un modèle local (Ollama) lit l'annonce et rend des faits structurés : séniorité, niveau de rôle, domaine, technos avec leur importance, langues exigées. Rien d'autre, jamais de texte libre. C'est ce qui rend le scoring déterministe possible par-dessus.

**Le scoring est du Python, pas du LLM.** Chaque offre est notée sur deux axes indépendants, calculés à partir des faits extraits et du profil :

|                   | Atteignable    | Non atteignable |
|-------------------|----------------|-----------------|
| **Désirable**     | Offre parfaite | Offre de rêve   |
| **Non désirable** | Atteignable    | Hors            |

Conséquence : modifier le profil (une compétence, une zone, un seuil) recalcule tout à froid, sans rappeler le modèle. Seul l'élargissement du vocabulaire d'extraction oblige à réextraire.

**Chaque classement s'explique.** L'interface affiche pourquoi une offre tombe dans sa case : compétences possédées, compétences manquantes, écart de séniorité.

**Chaque appel au modèle est tracé** (prompt système, prompt utilisateur, réponse) et peut être annoté. C'est le matériau de l'analyse d'erreurs, et le système a été refondu plusieurs fois à partir des erreurs observées.

**Une offre écartée n'est jamais perdue.** Les exclusions (contrat non visé, poste de management, aucune techno identifiable) sont des décisions personnelles, pas techniques : l'offre reste catégorisée et revient à sa place si la règle change.

## Deux vues

- **Vue candidat** : utiliser l'outil. Quatre onglets par intention (Cibles, Gaps, Filet, Retenues), filtrés sur les zones géographiques visées.
- **Vue opérateur** : tester l'outil. Offres à traiter, offres hors périmètre avec leur cause, traces LLM. C'est ici qu'on vérifie que les filtres ne coupent pas ce qu'ils ne devraient pas.

## Stack

Python · FastAPI · SQLite · Ollama · Nuxt 4 · Tailwind · Pinia

```
job-search/
├── orchestrator/   pipeline : collecte, extraction, scoring (CLI)
├── api/            FastAPI : offres, verdicts, traces
├── web/            interface Nuxt
├── profiles/       profil candidat YAML + alias de technos
└── tests/
```

## Installation

Prérequis : Python 3.11+, Node 20+, [Ollama](https://ollama.com) avec un modèle installé.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                              # identifiants France Travail, hôte et modèle Ollama
cp profiles/example.yaml profiles/moi.yaml        # votre profil : compétences, zones, contrats
```

### Lancer

```bash
# Pipeline complet : collecte → extraction → scoring
python -m orchestrator.job_search.run --profile profiles/moi.yaml

# API
source .venv/bin/activate
uvicorn api.main:app --reload                     # http://localhost:8000

# Interface
cd web && npm install && npm run dev              # http://localhost:3000

# Interface MLflow — suivi des runs (réglages, volumes, échecs, durées)
mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5002   # http://localhost:5002
```

### Recalculer sans recollecter

```bash
python -m orchestrator.job_search.rescore --profile profiles/moi.yaml             # offres sans catégorie
python -m orchestrator.job_search.rescore --force --profile profiles/moi.yaml     # toutes les offres
python -m orchestrator.job_search.rescore --re-extract --profile profiles/moi.yaml  # réextraction LLM
python -m orchestrator.job_search.rescore --dry-run --profile profiles/moi.yaml   # sans écrire en base
```

### Jeu de référence

Mesure la justesse d'une extraction (modèle ou prompt) contre un attendu écrit à la main, hors ingestion. Le jeu annoté vit dans `data/`, hors git ; les commandes le reçoivent par `--jeu data/reference/annotation/jeu-annote.json`.

```bash
python -m orchestrator.job_search.reference.ajouter --ids 123,456     # ajoute des offres au jeu (préremplies, non relues)
python -m orchestrator.job_search.reference.rejouer --model llama3    # rejoue les entrées relues, écrit un rapport + un run MLflow (expérience « reference »)
python -m orchestrator.job_search.reference.regrade --run data/reference/reports/rejeu_….json  # renote les réponses d'un ancien run avec la formule actuelle, sans rappeler le modèle
python -m orchestrator.job_search.reference.baseline --runs <run>.json …  # note de référence de plusieurs runs identiques, avec sa marge de hasard
python -m orchestrator.job_search.reference.compare --before <run>.json … --after <run>.json …  # dit si l'écart entre deux prompts est un progrès ou du hasard, et écrit une page des réponses qui changent
```

#### Comment le jeu a été construit

1. **Premier jet** : 60 offres réelles annotées à la main, sans voir les réponses du modèle.
2. **Relecture** : les annotations sont relues une par une, et chaque cas ambigu devient une règle écrite dans un guide.
3. **Lecture des erreurs du modèle** : chaque champ faux reçoit une cause. Certaines fois, c'est l'annotation qui avait tort.
4. **Correction** : ces annotations sont corrigées d'après le texte de l'offre, le guide est mis à jour, et la note de référence est recalculée sur les mêmes réponses du modèle.

Chaque rapport affiche l'empreinte du jeu qui a servi à noter. Deux notes ne se comparent que si elles viennent de la même version du jeu : quand le jeu est corrigé, la note bouge sans que le modèle ait changé. Limite connue : la correction s'est faite après avoir vu les réponses du modèle.

#### Règles d'annotation

L'attendu se rédige avant de regarder la sortie du modèle : relire une extraction déjà faite revient à la valider.

- **Langues** : la langue dans laquelle l'offre est rédigée, plus toute langue qu'elle exige. Une langue donnée comme un atout n'entre pas.
- **Technos** : ce qui s'installe, s'exécute ou sert à coder, plus les techniques d'IA nommées (RAG, fine-tuning). Les pratiques et les catégories (agile, CI/CD) n'entrent pas.
- **Technos implicites** : comptées quand un seul outil vient à l'esprit (« conteneurisation » donne `docker`). Si plusieurs sont possibles, aucune n'entre.
- **Alternatives** (« A ou B ») : chaque élément au niveau de l'exigence. Le schéma ne sait pas dire « l'un des deux », ce qui pénalise un candidat qui n'en a qu'un.
- **Importance** : `core` pour la techno principale du poste, une ou deux en général ; `required` par défaut ; `nice_to_have` seulement si l'offre le dit (« un plus », « souhaité »).
- **Séniorité** : les années écrites priment. Si l'offre accepte deux niveaux, le plus bas ; si elle ne dit rien, `intermediate`.

Une techno qui ne rejoint pas son nom dans le profil est un manque d'alias : il se corrige dans `profiles/alias.yaml` dès qu'il est vu.

## Le profil

`profiles/example.yaml` montre le format : compétences notées sur deux échelles (niveau réel et envie), zones géographiques, types de contrat, plafond de séniorité. Le barème de niveau est dans `docs/bareme-niveau.md`. `profiles/alias.yaml` unifie les écritures d'une même techno (« JS », « JavaScript »…).

## Carte du code

La carte est une page autonome où l'on passe des systèmes aux fichiers Python de `api/` et `orchestrator/`, avec pour chaque fichier sa phrase, ce qu'il importe, qui l'importe et les tests qui l'importent ; elle n'est pas dans git, cette ligne la régénère depuis la racine du dépôt puis l'ouvre (macOS) :

```bash
.venv/bin/python -m outils.carte && open docs/carte/index.html
```
