# Simulation comparative des filtres d’actualité

## Lot validé

Compléter la comparaison R11 des décisions par une exécution en simulation
locale. Comparer technique seule, calendrier, puis calendrier et actualité
sur un seul marché, avec les mêmes bougies, coûts et paramètres de risque.
Exposer une commande locale hors ligne, avec un exemple déterministe et
une lecture en lecture seule des archives du projet. Les opérations
quotidiennes et l’automatisation de l’interface restent un chantier futur.

## SR 4.1

Routes mutation, architecture, passage de lot, mémoire et vérification.
Guides aurora-lot-runner et aurora-architecture-check, compétence projet
codex-tradingig-paper-execution. Réutiliser les stratégies existantes,
RiskEngine, PaperBroker, le rejeu de veille et la synthèse de résultats.
Aucune opération IG, service externe, nouvelle dépendance ou planification.

## Conventions de preuve

- Lire les premières bougies de streaming clôturées et leurs réceptions dans
  SQLite. Pour les preuves de prix, inscrire leur empreinte et les horodatages.
  La décision attend la dernière réception nécessaire. L’ouverture survient
  au premier début de bougie éligible strictement après la décision, sans
  franchir de trou ni l’expiration du signal. Le cours d’exécution doit
  être dans la zone technique. Une position simultanée par variante.
- Fournir explicitement l’exposition par point, le capital de simulation,
  le spread, le glissement et les frais. Le spread fixe reconstitue la
  contrepartie Bid/Ask depuis la série choisie. L’hypothèse est identifiable
  dans le rapport. Les stops priment en cas de double touche et la fin de
  la fenêtre peut imposer une clôture marquée. Les cas non observables,
  non exécutés et les vetos demeurent visibles.
- Préserver la partition chronologique de test si elle est sélectionnée.
  Éprouver le moteur avec des données synthétiques affichées comme telles,
  puis vérifier les limites des archives locales. Un petit échantillon de
  démonstration ne valide aucune performance financière.
