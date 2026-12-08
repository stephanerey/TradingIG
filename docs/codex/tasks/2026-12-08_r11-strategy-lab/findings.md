# Constatations R11

## Reprise initiale

- Le répertoire cible `E:\PLDesign\IG_trading` était vide avant le clone.
- Git 2.45.1 est disponible.
- La branche locale `docs/gui-v2-prd` suit la branche distante et son HEAD initial
  est `b536149015cd57ec078d9e0d8f3e7909020001f8`, identique au checkpoint annoncé.
- Le mode de connaissance SR est `core` ; Rooms/Nexus n'est donc pas appelé.
- R10 conserve le statut `implemented_pending_grouped_validation` et ses onze
  validations humaines restent ouvertes.

## Audit R11-00

- Les fondations R10 sont substantielles : replay future-blind, plans
  chronologiques, identité/persistance d'expériences, métriques principales,
  propositions/transitions/corrélations et vues read-only existent déjà.
- Le Strategy Lab visible est une projection en lecture seule ; il ne sait pas
  sélectionner ni lancer une expérience.
- `MarketCandleRepository` recharge seulement les dernières bougies avec une
  limite. Il ne propose pas encore de période UTC paginée, ce qui bloque la
  sélection reproductible d'un dataset R11 sans lire une série entière.
- Les services de replay construisent des préfixes immuables future-blind, mais
  le cycle complet jusqu'au fill Paper, aux coûts et à la sortie n'est pas encore
  orchestré par le Strategy Lab.
- La matrice détaillée est conservée dans `coverage_matrix.md`.

## Baseline de ce PC

- Python 3.12.8 ; pip 26.3 ; `pip check` sans dépendance cassée.
- 778 tests unitaires principaux réussis en 43,57 s.
- 25 tests GUI/Lightstreamer isolés réussis en 1,24 s.
- 1 test replay/intégration réussi ; Ruff, compileall et `git diff --check` verts.

## Après R11-01A

- `MarketCandleRepository.iter_range` expose uniquement la correction canonique
  par intervalle UTC semi-ouvert et par lots chronologiques bornés.
- `StrategyLabDatasetService` refuse les sélections vides, supérieures au budget,
  insuffisantes pour le warm-up ou contenant un gap non attesté quand la
  continuité est requise.
- L'empreinte du dataset inclut les bornes UTC demandées : deux fenêtres distinctes
  ne partagent pas silencieusement la même identité même si elles contiennent les
  mêmes bougies.
- Les fermetures de marché peuvent être acceptées seulement via une attestation
  injectée ; sans calendrier, un trou reste `UNKNOWN_GAP` et le gate est conservateur.
- Le résultat marque explicitement les fixtures synthétiques et réutilise le
  `ReplayDataset` R10, sans nouveau moteur de stratégie ni migration SQLite.
