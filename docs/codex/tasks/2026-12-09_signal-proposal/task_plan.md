# Du signal à la proposition de simulation

## Objet du lot

Le suivi explique la décision du Scanner et le contrôle encore à réaliser
sur le ticket. La sélection volontaire d’un signal candidat dans
**Valeurs suivies → Analyse technique** prépare le ticket existant sur son
produit exact. Le ticket reprend sens, objectif et invalidation. Il évalue
le prix d’entrée au moment du contrôle, la validité, le ratio et le risque.
Le parcours manuel reste disponible par le brouillon habituel.

Une soumission locale confirmée enregistre son origine et les quantités
utilisées par le contrôle de risque. Les positions et réservations sont
comptées au moment de la décision, sans recalcul à partir du tableau.
Conserver la lisibilité des anciens enregistrements et checkpoints.

Afficher deux décimales pour les montants monétaires, y compris les zéros
finaux, indépendamment de la précision des cours, lots et calculs internes.

## SR Method 4.1

Routes mutation, interface, mémoire et vérification. Guides projet
`codex-tradingig-analysis-scanner` et `codex-tradingig-paper-execution`.
Les parcours se déroulent sur les bougies et le ticket déjà existants.
Une proposition exige toujours une confirmation avant soumission locale.

## Preuves attendues

- Produit, sens, zone d’entrée, niveaux et portée attestés sur le ticket.
- Refus justifié lorsque le résultat du Scanner, le prix, les coûts ou le
  contrôle de risque changent. La confirmation reste obligatoire.
- Explication lisible, identifiant exact dans le journal et compteur
  d’exposition capté par RiskEngine, compatible avec les anciennes données.
- Cas numériques avec zéros, négatifs et séparateurs d’affichage existants.
