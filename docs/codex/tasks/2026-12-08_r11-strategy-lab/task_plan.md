# R11 — Reprise locale, audit et premier lot Strategy Lab

## Objectif vérifiable

Reprendre TradingIG sur ce PC dans `E:\PLDesign\IG_trading`, reconstruire un
environnement Python 3.12 isolé, établir la baseline R11-00 et implémenter le
plus petit parcours R11-01 réellement utile hors ligne en réutilisant les
contrats R10, sans ordre IG ni donnée future.

## Autorité, hypothèses et périmètre

- Autorité : demande utilisateur du 8 décembre 2026 et instruction R11 versionnée.
- Branche : `docs/gui-v2-prd`, suivie depuis `origin/docs/gui-v2-prd`.
- SQLite reste locale ; aucune restauration de l'ancienne base et aucune migration
  destructive.
- Les credentials seront saisis ultérieurement et ne sont pas requis pour les
  tests hors ligne.
- La passe courante couvre l'installation, R11-00 et un premier lot borné R11-01.
- Toute mutation broker, AUTO, appel IA payant et conclusion de rentabilité restent
  hors périmètre.

## Compétences appliquées

- `aurora-lot-runner` : reprise longue et passe autonome bornée.
- `codex-tradingig-storage-audit` : lecture SQLite, identité des datasets et
  persistance additive/auditable.
- `codex-tradingig-analysis-scanner` : stratégies existantes, bougies closes,
  warm-up, provenance et déterminisme.

## Plus petite approche suffisante

1. Installer le venv depuis `pyproject.toml` et vérifier imports/outils.
2. Exécuter la baseline séparée Windows documentée et conserver les résultats.
3. Auditer les services R10, le schéma SQLite, les projections et tests pour
   produire la matrice `présent / incomplet / absent` de R11.
4. Sélectionner un seul lot R11-01 sans architecture parallèle : dataset borné,
   identité déterministe et exécution hors ligne reproductible, selon les lacunes
   constatées.
5. Ajouter les tests ciblés, puis relancer les preuves proportionnées et la
   régression prescrite.
6. Mettre à jour la mémoire SR et `docs/CURRENT_STATE.md`, vérifier le diff et les
   secrets, puis committer et publier seulement les changements validés.

## Preuve finale planifiée

- `python -m pip check`
- campagnes pytest documentées, suite PyQt/Lightstreamer isolée
- `python -m ruff check src tests`
- `python -m compileall -q src`
- `git diff --check`
- smoke GUI V2 natif Windows sans credentials, avec constat explicite de ses
  limites
