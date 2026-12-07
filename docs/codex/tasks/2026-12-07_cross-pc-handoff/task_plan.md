# Plan — checkpoint de reprise multi-PC

## Objectif

Rendre le projet TradingIG reprenable sur un autre PC et dans Codex Cloud sans
perdre le code, la mémoire de développement, le prompt R11 ni les données runtime
utiles, tout en excluant les secrets et les données trop volumineuses ou inutiles.

## Périmètre

1. Vérifier HEAD, branche, suivi distant et propreté du dépôt.
2. Inventorier les éléments utiles restés hors Git.
3. Construire une sauvegarde SQLite cohérente et une archive privée anonymisée.
4. Versionner le prompt R11 et une procédure de reprise reproductible.
5. Vérifier le diff, committer et publier sur la branche de continuité.

## Règles appliquées

- protocole de stockage/audit TradingIG : sauvegarde non destructive, contrôle
  d'intégrité, exclusion stricte des secrets et absence de migration ;
- documentation uniquement dans le dépôt : aucun changement métier, schéma ou
  garde-fou de broker ;
- aucun fichier runtime privé, log brut, `.venv` ou cache d'outil dans GitHub.

## Critères de sortie

- archive privée vérifiée par checksum et `PRAGMA quick_check` ;
- R11 et handoff présents dans GitHub ;
- branche distante mise à jour par fast-forward ;
- procédure de clone, restauration, tests et reprise Codex prête à exécuter.
