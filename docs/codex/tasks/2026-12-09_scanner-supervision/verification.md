# Vérification du suivi Scanner

## Données, décision et fraîcheur

Les tests vérifient la distinction entre préchauffage, analyse en cours,
absence d’un signal attesté, attente, restriction, divergence entre
stratégies et candidat. La note et les niveaux restent liés au signal
exact du produit analysé. Une cotation seule ne renouvelle pas la
validité. Un résultat futur ou périmé ne peut pas être promu.

Le test Qt ouvre l’onglet sans ticket, reçoit cinq marchés, montre le
France 40 à 5/24 bougies, puis affiche une piste issue d’un instantané
de test. Elle expire sans cotation supplémentaire. Une coupure de flux
retire ses chiffres. Un changement de génération ignore les données de
la session précédente. La vue se traduit en anglais à partir des mêmes
instantanés.

## Contrôle Windows

Rendu Qt natif à 1 280 × 900 pixels, à 100 % et 125 %, avec le thème réel
et des données de test. Les cinq lignes du Scanner restent visibles
avec un journal vide ou alimenté. Le journal alimenté dispose de son
défilement vertical dans la vue compacte.

## Régression

- 1 104 tests unitaires hors suites Qt isolées.
- 28 tests d’intégration et de flux de marché Qt.
- 24 tests Qt du panneau IG DEMO.
- Ruff, compilation Python, vérification du pack, audit SR 4.1 et diff Git.

## Portée de la preuve

La vérification porte sur des instantanés hors ligne et le trajet Qt
existant. La vue reprend l’état courant de la session. La simulation,
les lectures IG et le journal utilisent leurs propres chemins existants.
