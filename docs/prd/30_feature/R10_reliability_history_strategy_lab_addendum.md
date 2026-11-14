# Addendum R10 — Fiabilité, historique, replay et Strategy Lab

**Statut :** implémenté, validation humaine groupée en attente  
**Date :** 2026-11-14  
**Méthode :** SR Method 4.1

Cet addendum complète F003, F004, F005, F007, F009, F010 et F013. Il ne remplace
pas leurs règles de sécurité et n'autorise aucune exécution réelle ou automatique.

## Invariants de sécurité

- LIVE reste une source de lecture et de simulation locale dans ce périmètre.
- Aucun signal, replay, contexte IA ou résultat d'expérience n'autorise un ordre IG.
- Toute ouverture simulée exige une identité exacte, une preuve de prix fraîche et
  une confirmation explicite.
- Les migrations SQLite sont additives et précédées d'une sauvegarde cohérente.
- Les clés, corps d'articles et données sensibles de compte sont exclus des preuves
  et exports de recherche.

## Couverture fonctionnelle

| Lot | Couverture livrée |
|---|---|
| R10-00 | Preuve de prix et d'identité, journal sémantique, rotation des logs. |
| R10-01 | Historique M1 local idempotent, séparation environnement/compte/EPIC/base de prix, recharge bornée et détection des trous. |
| R10-02 | Contrats de stratégies versionnés, paramètres, warmup, temporalité, validité et provenance. |
| R10-03 | Évaluations et propositions persistées, transitions explicites et corrélation avec la simulation. |
| R10-04 | Ordres conditionnels restaurables et clôtures partielles en simulation locale. |
| R10-05 | Replay sans information future, métriques MFE/MAE, profit factor et drawdown. |
| R10-06 | Contexte macro/IA point-in-time, sources et versions ; décision WAIT si la preuve est insuffisante. |
| R10-07 | Fondations d'expériences reproductibles, états de validation et résultats out-of-sample/walk-forward. |
| Dashboard | Projections de synthèse, diagnostics et vues historiques préparées dans l'interface. |

## Règles de replay et de recherche

- Un replay ne peut lire que les bougies, faits et contextes disponibles à la date
  simulée ; un trou de données reste visible et n'est jamais inventé.
- Un résultat ex-post est une hypothèse. Il ne devient pas une stratégie validée.
- Une validation out-of-sample exige plusieurs fenêtres positives et traçables.
- Toute preuve manquante, inconnue, contradictoire, expirée ou à risque élevé produit
  WAIT plutôt qu'une direction artificielle.
- Les expériences conservent versions, paramètres, univers, période, métriques et
  provenance afin de permettre une reproduction et un audit ultérieurs.

## Limites volontaires de cette livraison

Ne sont pas activés : découverte automatique de stratégies, optimisation autonome,
promotion automatique d'une expérience, tableau de bord opérationnel final,
exécution LIVE/AUTO et modification des garde-fous d'ordre. Ces éléments exigent
une décision produit et une validation séparées.

## Acceptation

La matrice d'implémentation est tenue dans
`docs/codex/tasks/2026-11-14_r10-reliability-history/completion_matrix.md` et la
validation groupée dans
`docs/codex/tasks/2026-11-14_r10-reliability-history/verification.md`.
