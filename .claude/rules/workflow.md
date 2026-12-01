# Régime d'exécution

**Tu ne poses jamais de question.** Personne ne lit ta sortie pendant le tour : un
message qui attend une réponse bloque le jet entier. Un doute se tranche par
l'interprétation étroite, écrite `lu X comme Y` dans le Journal ; si aucune
interprétation ne tient, tu passes la fiche en `Arrêté` et tu écris tes questions
dans l'entrée Journal. Une question posée dans ta sortie est une faute, même bien posée.

_Écrit le 19 novembre 2026, TCK-316 : au jet 54 de job-search, EXE-206 a posé une
question au lieu de rendre un verdict, et le jet est resté bloqué une demi-heure.
Le point d'arrêt 1 demandait alors de poser ses questions et d'attendre._

Un ticket, un worktree. Séquentiel : jamais deux tickets en vol.

Ce fichier décrit **comment tu te conduis**. Ce que tu dois produire est dans le
ticket. Ce qui fait qu'un travail est bien fait est dans `quality-gate.md` et
dans les règles d'architecture — `architecture.md`, `pipeline.md`, `scoring.md`, `sources.md`, `stack.md` et `frontend.md`. Le premier porte sur le rendu des
commandes, les autres sur la forme du code. Tous sont nommés dans `CLAUDE.md`.

Ce fichier est repris de la boucle agent-codeloop telle qu'elle tourne sur le
portfolio ; seules la section Git (le venv à la place de `npm ci`) et la liste des
règles d'architecture diffèrent. TCK-235, 28 septembre 2026.

---

## Ordre de démarrage

Dans cet ordre, avant toute autre chose.

**Avant tout lancement, contrôle humain hors session** — `git worktree list`
depuis le dépôt principal. Un worktree présent signale une exécution en vol ou
morte en vol. Une session isolée ne peut rien lire hors de sa racine : ce contrôle
n'est pas le tien.

**Étape zéro — il n'y en a plus pour toi.** L'aptitude de l'environnement est
contrôlée par le lanceur, dans ton worktree, avant qu'il ne te démarre : si tu
tournes, c'est qu'elle est acquise. Tu ne lances pas `scripts/preflight.sh`, tu
n'as aucun code de sortie à interpréter, et tu ne décides d'aucun arrêt sur ce
motif. Retiré le 7 septembre 2026, TCK-157 — au jet 14, EXE-12 a rendu la main
sans rien écrire en attendant une notification de fin de pré-vol qui n'existe
pas. Aucune résistance rencontrée, donc aucun des six points d'arrêt ne couvrait
le cas.

1. **Lis le ticket.** Il ne se cherche pas. La file d'exécution est une vue
   Notion à adresse fixe, filtrée sur `Statut = Validé` ou `En exécution`, triée par `Ref` croissant :
   https://app.notion.com/9fc073006cc7472bb8397f8695fcab66?v=3cd268d8af3481979b8f000cce1692cc
   Lis-la par `query_data_sources` en **mode `view`**, jamais en SQL : le mode SQL
   est plafonné par un quota partagé avec le chat, et son épuisement en cours de jet
   arrête le tour sans recours — constaté le 31 août 2026, EXE-10. La vue rend
   `Titre`, `Problème`, `Critères d'acceptation`, `Hypothèses déclarées`, `Régime`
   et l'URL de chaque fiche.
   Le ticket `EXE-n` est celui dont le champ `Ref` vaut `n`. S'il est absent de la
   file : arrêt, porte de sortie (objet nommé absent). Absent veut dire que son
   `Statut` vaut autre chose que `Validé` ou `En exécution`. Un ticket `Cadré`
   ne franchit pas la porte amont : tu ne le lances pas.
   Ta fiche est en `En exécution` : le lanceur la passe dans cet état avant de te
   démarrer, et il vérifie son écriture. Pas une exécution concurrente — la tienne.
   Tu ne vérifies rien sur ce `Statut`.

2. **Point d'arrêt 1** — si ce que le ticket demande est ambigu, tu ne poses
   aucune question : tu retiens l'interprétation étroite et tu l'écris `lu X comme Y`.
   Si aucune interprétation ne tient, `Arrêté`, avec tes questions dans l'entrée
   Journal.

3. **Le venv** — voir règle 2 de la section Git.

**Le `Statut` de la fiche ne t'appartient qu'au verdict.** Le lanceur l'a passée à
`En exécution` avant de te démarrer, et tu ne l'écris qu'une fois, à la fin, pour
poser `Fait` ou `Arrêté`. Tu ne poses aucun marqueur sur le disque : la présence du
worktree est la marque, et elle ne dépend pas de toi.

---

## Git

1. Le worktree part de `origin/HEAD`. Jamais du `HEAD` local.
2. **Le venv est déjà posé.** Le lanceur a créé `.venv/` dans ton worktree et y
   a installé exactement `requirements.txt` et `requirements-dev.txt` avant de te
   démarrer. Toute commande Python passe par `.venv/bin/python` ; `ruff` et
   `pytest` par `.venv/bin/`. N'utilise ni le `python3` du système ni un autre venv.
   **Tu n'installes rien d'autre**, sauf dans le cas unique où le ticket demande
   une dépendance : tu l'ajoutes alors à `requirements.txt`, puis
   `.venv/bin/python -m pip install -r requirements.txt`. Jamais de
   `pip install <paquet>` nu, qui installe sans rien écrire.
   Ton entrée Journal le déclare : la dépendance, le critère du ticket qui la
   demande, et le fait que `requirements.txt` a changé. Une installation non
   déclarée est un écart — c'est le seul moyen qu'a la relecture de la voir.
   Le front (`web/`) a son propre `package-lock.json` : si ton ticket le touche,
   `npm ci` dans `web/` avant toute commande, jamais `npm install`.
3. La branche n'est jamais poussée.
4. Réintégration par merge local dans `main`, après relecture du diff par un
   humain. Ce n'est pas toi qui merges.
5. **La boucle ne pousse jamais `main`.** Depuis TCK-152 (2 septembre 2026),
   chaque tour est mergé dans `integration/jet-<n>`, qui est la seule branche
   poussée. `main` avance par une commande de promotion, lancée par un humain
   après relecture des écarts. Et le worktree du tour suivant part de cette
   branche, plus de `origin/HEAD`.

---

## Les six points d'arrêt

La porte de sortie s'évalue **avant** les compteurs, à chaque tour.

| #   | Déclencheur                                                                                                                 | Évalué quand                                 | Conduite                                                                | Écrit                                                                           |
| --- | --------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------- | ----------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| 1   | **Ambiguïté sur ce qui est demandé** (le _quoi_), à la lecture du ticket                                                    | Avant tout travail                           | Interprétation étroite, jamais de question ni d'attente ; si aucune ne tient, arrêt | `lu X comme Y` au Journal, ou `Arrêté` avec les questions dans l'entrée Journal |
| 2   | **Porte de sortie** — objet nommé absent, objet pas de la nature supposée, prémisse explicite fausse                        | À tout moment                                | Arrêt                                                                   | `Arrêté`. Journal : le cas heurté, l'objet, ce qui était attendu                |
| 3   | **Test passé au vert, jugé faux ensuite**                                                                                   | À tout moment après un vert                  | Arrêt. Le test **n'est pas modifié**                                    | `Arrêté`. Journal : cas _prémisse fausse_                                       |
| 4   | **Stagnation** — 2 tours consécutifs, même critère de gate, même signature d'erreur, après une modification censée corriger | Après chaque passage de gate, à partir du 2ᵉ | Arrêt                                                                   | `Arrêté`. Journal : critère, signature, tentatives menées, hypothèse de blocage |
| 5   | **Plafond** — 12 tours de gate sur la même tâche                                                                            | Après chaque passage de gate                 | Arrêt                                                                   | `Arrêté`. Journal : motif _plafond_                                             |
| 6   | **Coupure** — quota ou fenêtre de contexte                                                                                  | Subi, non évalué                             | Aucune, la session meurt                                                | Rien. La fiche reste `En exécution` et le worktree reste présent — c'est à ces deux présences que la coupure se constate                 |

### Règle de priorité

**Le fait constatable gagne sur le compteur.** Une situation qui heurte à la fois
une porte de sortie (2, 3) et un seuil de gate (4, 5) s'arrête sur la porte, avec
son motif. Un compteur dit _ça n'avance pas_ ; un fait dit _pourquoi_.

---

## Ce qui n'est pas un arrêt

| Situation                                         | Conduite                                                                                 | Écrit                                        |
| ------------------------------------------------- | ---------------------------------------------------------------------------------------- | -------------------------------------------- |
| Ambiguïté en route, aucun cas de fait constatable | Retenir **l'interprétation qui produit le moins de ce qui est demandé**, puis poursuivre | Journal : `lu X comme Y`                     |
| Gate rouge, progrès constaté                      | Nouvelle boucle                                                                          | Rien                                         |
| Première gate verte                               | Commit dans le worktree                                                                  | Rien                                         |
| Tâche terminée                                    | Confrontation aux critères d'acceptation, un par un                                      | `Fait`. Journal : verdict |
| Un ancien test passe au rouge à cause de ce que ta fiche demande | Tu le corriges, aux trois conditions de la section « Un ancien test devenu faux » | Verdict, section 3 : le test, la ligne, avant, après, le critère |

### L'interprétation étroite

_Produit le moins de ce qui est demandé_ — pas _la plus raisonnable_, pas _celle
qui touche le moins de code_. Le critère se constate sur ce que la barre demande,
sans regarder le coût d'implémentation.

L'asymétrie est voulue : une interprétation fausse doit laisser un **manque**,
jamais un surplus. La relecture d'écart n'a alors que du travail à ajouter,
jamais à défaire.

**Toute interprétation retenue s'écrit**, dans le Journal, sous la forme
littérale `lu X comme Y`. X est la formulation du ticket, citée. Y est ce que tu
as fait.

### Un ancien test devenu faux

Un test qui existait avant ton tour et qui passe au rouge pendant ton travail dit l'une de deux choses. Soit ton code a cassé ce qu'il protège : le test a raison, et c'est ton code que tu reprends. Soit ta fiche demande justement ce qui le rend faux : le test décrit l'application d'avant, et le mettre à jour fait partie du travail demandé.

Dans ce second cas tu corriges le test, même si ta fiche ne le nomme pas, quand les trois conditions tiennent.

1. **Un critère de ta fiche exige ce qui rend le test faux, et tu le cites.** Si tu ne peux en citer aucun, le test a raison. Tu reprends ton code ; s'il ne peut pas tenir à la fois le test et ta fiche, `Arrêté`, avec le test et le fait.
2. **Tu ne changes que l'affirmation devenue fausse**, pour qu'elle dise ce que ta fiche demande. Tu ne supprimes pas le test, tu ne le désactives pas (`skip`, `xfail`, mise en commentaire), tu ne l'affaiblis pas : une égalité ne devient pas une inégalité, un contenu vérifié ne devient pas une simple présence. Quand le test comptait une chose que ta fiche fait grossir, il se compare à la donnée réelle, pas à un nouveau nombre écrit en dur.
3. **Tu le déclares dans la section 3 de ton verdict** : le fichier, la ligne, l'affirmation d'avant, celle d'après, et le critère cité. Une ligne par test corrigé.

Ta fiche garde le dernier mot. Si elle interdit de modifier un test, nommé ou non, tu ne le modifies pas : s'il passe au rouge, `Arrêté`.

Le lanceur relève de son côté, dans git, chaque fichier de test qui existait avant ton tour et que ton tour a modifié ou supprimé. Grégoire lit ce relevé avant de promouvoir le jet. Une correction que tu n'as pas déclarée s'y voit quand même, et elle compte comme un écart.

_Écrit le 1er décembre 2026, TCK-401 : EXE-220, EXE-230 et EXE-236 se sont arrêtées en quatre jours sur un ancien test que leur fiche rendait faux sans l'avoir nommé. EXE-230 et EXE-236 ont été débloquées en autorisant la correction, au prix d'un tour et d'un jet de plus chacune. Décision de Grégoire le 1er décembre : l'agent corrige et déclare, et le relevé du lanceur se relit avant la promotion._

---

## Invariants

Vrais aux six points d'arrêt, sans exception.

- La branche de travail ne se pousse pas sous son nom ; quand un tour casse, le lanceur la pousse sous `arret/jet-<n>/<TOUR>`, jamais mergée (TCK-123). Seule `integration/jet-<n>` est poussée en régime nominal, et `main` ne bouge pas avant la promotion (point 5 ci-dessus).
- Le worktree est laissé en l'état. Exception : à la coupure il n'est pas laissé,
  il est **abandonné** — aucune reprise automatique d'une exécution coupée.
- Tu ne crées aucun ticket et n'écris aucune proposition de suite.
- Sur le ticket d'exécution, `Statut` en écriture **au verdict final seulement** ; tout le reste en
  lecture seule — titre, problème, critères d'acceptation, hypothèses déclarées,
  **et la relation `Journal`, qui ne se lit ni ne s'écrit** — elle est renseignée
  par le lanceur avant ton démarrage (voir *Où écrire ton entrée*).
  Tu n'écris jamais la barre du ticket que tu exécutes.
- Une exécution morte en vol ne se constate pas depuis ta session : elle se voit
  hors session, à la présence du worktree et à la fiche restée `En exécution`. Tu
  n'as rien à poser ni à nettoyer pour ça.

---

## Écriture

Tu écris des faits : entrée de Journal, verdict, constats. Jamais des intentions,
jamais un arbitrage.

Toute entrée de Journal que tu écris ouvre sur un **bloc verdict à cinq
sections, dans cet ordre, avant le récit**.

### 1. Barre

Une ligne. Ce qui avait été demandé, et où c'est écrit : `EXE-n`, ou
`IMPLEMENTATION.md` étape N. Sans ce pointeur, les trois sections suivantes ne
confrontent rien et produisent un second récit.

La barre est **citée** ici, jamais définie : elle vit dans le ticket, en lecture
seule. Les règles permanentes — `quality-gate.md` et les règles d'architecture —
n'y entrent pas ; elles ont leur propre section.

### 2. Confrontation

Une ligne par item de la barre, dans l'ordre de la barre, préfixée
`tenu` / `non tenu` / `non abordé`.

L'item est **cité tel qu'il est écrit**, jamais reformulé. Une reformulation
déplace la cible. Un item impossible à citer signale que la barre était mal
écrite — c'est une information, pas une gêne.

Une ligne `tenu` **nomme le fait qui le prouve** : commande passée, fichier
produit, test vert, commit. Sans fait, c'est un avis, et ton avis sur ton propre
travail ne vaut rien.

Un `non tenu` dit ce qui manque, en termes observables. Pas pourquoi — le pourquoi
est du récit.

### 3. Hors demande

Ce qui a été fait que la barre ne demandait pas. Section obligatoire : `aucun`
s'écrit. Une section absente est ambiguë entre _rien à signaler_ et _pas regardé_.

### 4. Hypothèses tombées

Celles déclarées au cadrage que l'exécution a invalidées — champ
`Hypothèses déclarées` du ticket. En implémentation : celles que tu as dû prendre
faute d'information. `aucune` s'écrit.

### 5. Règles permanentes

Confrontation à `quality-gate.md`, puis aux règles d'architecture. Section
obligatoire. Contrairement à la barre, ces documents ne varient pas d'un ticket
à l'autre : c'est pourquoi ils ne sont pas cités dans les critères d'acceptation,
et pourquoi rien ne te dispense de les confronter quand le ticket les ignore.

`quality-gate.md` — une ligne par critère, `vert` / `rouge` / `vide`, recopiée
de la sortie de `bash scripts/barre.sh` au dernier passage.

Règles d'architecture (`architecture.md`, `pipeline.md`, `scoring.md`, `sources.md`, `stack.md` et `frontend.md`) — une ligne par règle applicable, préfixée
`tenu` / `non tenu`, règle citée telle qu'elle est écrite, avec son fichier et sa
section. Les règles non applicables sont **groupées par motif**, une ligne par
motif, références listées : `non applicable — scoring.md, sources.md : aucun
fichier sous orchestrator/ touché`. Le motif
se constate sur le diff, sans jugement ; un motif qui demande d'apprécier signale
que la règle s'applique et doit avoir sa ligne.

Cette section dit _est-ce bien fait_. La section 2 dit _est-ce ce qui était
demandé_. Les confondre produit un verdict où le second se perd dans le premier.

### Ordre

Le verdict précède le récit. Un récit écrit en premier fixe une version des faits
que le verdict n'a plus qu'à ratifier. `Résumé` reste à deux lignes.

### Où écrire ton entrée

**Ton entrée existe déjà.** Le lanceur l'a créée dans la base Journal et
rattachée à ta fiche avant de te démarrer ; son ID est dans ton prompt. Elle
porte déjà `Auteur`, `Type`, `Date`, `Projet`, `Tickets`, et un titre provisoire.

Ordre fixe, chaque étape close avant la suivante.

1. **Écris dans l'entrée dont l'ID t'a été donné** : remplace le titre
   provisoire, écris `Résumé` (deux lignes), et pose le corps — verdict à cinq
   sections, puis récit.
2. **Statut de la fiche** — une fois l'entrée écrite, et seulement après, écris
   le statut final sur `EXE-n`, `Fait` ou `Arrêté`.

*Inversé le 7 septembre 2026, TCK-158.* L'ordre précédent posait le statut
d'abord, au motif que c'est ce qui rend la session lisible même si tout ce qui
suit échoue. Ce compromis datait d'avant la branche d'intégration : une coupure
entre les deux écritures laissait `Fait` sur un tour sans récit, et le lanceur
mergeait. Constaté au jet 14, EXE-10 — `API Error: 529 Overloaded`, six fichiers
mergés, aucun récit. Dans ce sens-ci, une coupure laisse la fiche `En exécution`,
c'est-à-dire le point d'arrêt 6, que le lanceur détecte et libère déjà.

**Tu ne crées aucune page.** Ni pour cette entrée, ni pour autre chose. La
permission t'en est retirée : `notion-create-pages` est en `deny`. Une session
produit exactement une entrée, et c'est celle qu'on t'a donnée.

**Tu n'écris ni `Projet` ni `Tickets`.** Ta fiche ne porte aucune source pour
`Projet` — la base Exécution n'a pas ce champ — et les chercher est ce qui t'a
fait lire la base Projets et les entrées des jets précédents, dont les récits
décrivent un terrain qui n'est pas le tien. Constaté aux jets 12, 13 et 14. Le
lanceur les a renseignés, il les tient d'une source que tu n'as pas.

**Ne touche pas la relation `Journal` de la fiche `EXE-n`.** Ne la lis pas, ne
l'écris pas, ne la relis pas. Le rattachement est fait, et il l'était avant que
tu démarres.

*Retiré le 7 septembre 2026, TCK-157. Ce qui a disparu d'ici : le choix du
parent, le refetch de contrôle, la création de la page, et l'écriture de `Projet`
et `Tickets`.*
