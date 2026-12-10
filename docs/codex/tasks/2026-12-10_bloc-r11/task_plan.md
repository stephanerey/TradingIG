# Passe groupée R11

## Lots à livrer ensemble

1. Rendre Strategy Lab utilisable dans la GUI V2 avec période, source,
   stratégies existantes, hypothèses de coûts et comparaison explicite.
   Réutiliser la qualification SQLite, le replay point-in-time et le
   moteur de simulation. Rendre la recherche bornée et annulable.
2. Renforcer la collecte de veille sur les sources autorisées, la
   qualification par marché et la fraîcheur affichée. Séparer lecture
   publique, recherche à quota et consommation OpenAI consentie.
3. Rendre visibles et durables les propositions explicitement écartées
   avant ouverture et rapprocher ces décisions des replays et de leurs
   rapports. Distinguer une hypothèse contrefactuelle d'un fill simulé.
4. Regrouper les preuves automatisées et les essais différés dans une
   fiche unique. Préserver la confirmation des ouvertures simulées et
   des opérations manuelles DEMO, ainsi que la lecture seule de LIVE.

## Méthode et limites

Routes passe, mutation, architecture, interface, mémoire, puis
vérification de la SR Method 4.1. Compétences
`codex-tradingig-analysis-scanner` et `codex-tradingig-storage-audit`.
Travail dans `E:\PLDesign\IG_trading`. Le moteur de replay, SQLite et les
services existants restent les sources de vérité. Les essais utilisent
des données fictives ou des archives locales autorisées en lecture.
Un fournisseur absent garde une couverture inconnue. Les opérations
IG, les validations humaines en séance et les abonnements éventuels
restent des dépendances de recette. Les Barrières et les ordres natifs
en attente exigent un périmètre et des preuves IG propres avant mutation.
