# R10 — Fiabilité, historique, replay et fondations Strategy Lab

## Objectif

Appliquer le périmètre complet autorisé du prompt R10 selon SR Method 4.1 sans
élargir les capacités d'exécution : fiabiliser les preuves, construire l'historique
local et le replay point-in-time, enrichir le journal de simulation et préparer les
contrats gouvernés du Strategy Lab et du tableau de bord de recherche.

## Autorité et périmètre

- Entrée autoritative : `TradingIG_Prompt_Codex_R10_StrategyLab_Dashboard.txt`.
- Exécution IG réelle et automatique : hors périmètre, inchangée et désactivée.
- Migrations : additives, sauvegardées avant modification, sans destruction.
- Lots couverts : R10-00 à R10-06, fondations bornées de R10-07 et projections
  de tableau de bord prévues par le prompt.
- Découverte automatique de stratégies, optimisation autonome, exécution LIVE/AUTO
  et tableau de bord opérationnel final : explicitement hors de cette passe.

## Compétences appliquées

- `aurora-architecture-check` : frontières, consommateurs et réversibilité.
- `codex-tradingig-storage-audit` : migration SQLite, UTC, Decimal, idempotence.

## Plan exécuté

1. Introduire les contrats `QuoteIdentity` et `PriceEvidence`, puis les propager à
   la préparation et à la soumission en simulation.
2. Classer les cycles techniques en `EVALUATED`, `SKIPPED`, `UNAVAILABLE` ou
   `FAILED`, limiter les indisponibilités répétitives et passer les logs applicatifs
   à INFO par défaut avec rotation bornée.
3. Ajouter un schéma SQLite additif pour les bougies clôturées, un dépôt
   idempotent et la recharge bornée par environnement/compte/EPIC/base de prix.
4. Auditer et versionner les stratégies existantes : paramètres, warmup,
   continuité, temporalité, validité, provenance et état des données.
5. Persister les évaluations, propositions, transitions et corrélations avec les
   positions de simulation ; restaurer les ordres conditionnels et les clôtures
   partielles sans transmission à IG.
6. Ajouter le replay borné, les métriques MFE/MAE, profit factor et drawdown,
   ainsi que les contrats out-of-sample et walk-forward gouvernés.
7. Historiser le contexte macro/IA disponible à l'instant de décision, sans corps
   d'article, et imposer WAIT si la preuve point-in-time est absente, inconnue,
   contradictoire ou à risque élevé.
8. Préparer les expériences de recherche reproductibles, leurs états de validation
   et les projections de diagnostic/tableau de bord sans activation automatique.
9. Vérifier par compilation, cohérence SR, style, tests unitaires et replay, puis
   grouper la validation humaine à la fin.

## Critères d'arrêt

- Décision produit nouvelle ayant un impact sur LIVE/AUTO.
- Migration non additive ou données existantes non reconnues.
- Preuve de prix ambiguë entre produit exact et EPIC de référence.

## État de sortie

- Implémentation autorisée : terminée.
- Vérification automatisée : verte.
- Validation humaine : regroupée selon `verification.md`.
- Publication distante et exécution réelle : non effectuées.

