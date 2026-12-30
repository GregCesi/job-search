# Conventions : noms, langue, documents

Règles de forme décidées par Grégoire. Elles valent pour tout nouveau fichier et tout nouveau code, écrits par la boucle, par Claude Code ou par le chat.

## Noms de fichiers et de tests

- Le nom dit ce que contient le fichier. Jamais de numéro de ticket (`TCK-n`, `EXE-n`) dans un nom de fichier, de test ou de fonction : dans deux mois, personne ne sait ce que c'est.
- Le numéro de ticket va dans le fichier, en tête, pour retrouver le pourquoi.
- Un test porte le nom de ce qu'il vérifie : `test_reference_spread.py`, pas `test_tck431_reference_spread.py`.
- Une copie gardée avant une modification dit l'étape et la date : `jeu-annote.avant-correction-2026-12-30.json`.
- Les fichiers déjà nommés par un ticket gardent leur nom, même quand un ticket les modifie. Ils se renomment d'un coup, dans un travail prévu pour ça : d'autres fichiers les citent.

_Décidé le 30 décembre 2026._

## Langue du code

- Les noms, les commentaires et les docstrings du nouveau code sont en anglais. Pas de mélange (`lignes_numerotees`).
- Les textes que l'application affiche ne sont pas concernés.
- Le code existant en français ne se traduit pas au passage.

_Décidé le 9 décembre 2026._

## README et documents

- Le README ne porte ni date ni numéro de ticket. Il présente les résultats simplement, sans analyse qui n'a pas été faite.
- Pas de tiret cadratin dans un texte nouveau.

## Ajouter une règle ici

Une règle entre dans ce fichier quand Grégoire l'a décidée, avec sa date. Une règle de fond (architecture, scoring, pipeline) va dans le fichier de son sujet.
