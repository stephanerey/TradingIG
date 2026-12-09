# Vérification du suivi avec calendrier et actualité

## Scénario FOMC reproductible

Le test Qt construit un achat technique sur l’Or Spot avec une note
technique de 78/100. Un communiqué Fed fictif reçu une heure avant
l’évaluation produit +29/100 selon les règles de la veille. Une
conférence FOMC au format officiel est programmée vingt minutes
après l’évaluation. La technique reste à l’achat. Le calendrier et la
lecture consultative avec filtres indiquent l’attente jusqu’à quinze
minutes après l’horaire de la conférence. Le tableau affiche la source
et laisse la note favorable visible.

Avec les mêmes données techniques et une couverture attestée, retirer
l’annonce permet de conserver l’achat. Une actualité opposée entraîne
une attente. Les tests contrôlent le périmètre par marché et horizon, les
preuves futures, la note inconnue, l’expiration et les bornes du calendrier.

## Branchement et séparation des opérations

Un vrai contrôleur de veille et une base SQLite temporaire relisent
l’annonce enregistrée au démarrage, avant ouverture de la page Macro / IA.
Le transport de test compte zéro appel de collecte sur ce parcours. Les
signaux restent consultatifs et le test Qt constate zéro soumission.

## Présentation et régression

- Affichage Qt natif sous Windows sur données fictives, à 100 % et 125 %.
- Contrôles de l’exemple en français et des vues et règles existantes.
- 1 116 tests unitaires hors suites Qt isolées, 28 tests d’intégration
  et de flux de marché Qt et 24 tests Qt du panneau IG DEMO.
- Ruff, compilation Python, vérification du pack, audit SR 4.1 et diff Git.

La note affichée provient des règles locales sur six heures. La vérification
utilise un événement fictif et des données de test hors ligne.
