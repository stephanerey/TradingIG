# Vérification du parcours signal et proposition

## Ticket de simulation

Le double-clic dans Analyse technique ouvre le ticket sur un signal fictif
de produit exact. Le test vérifie l’identité de l’intention entre la revue
et la demande suivante, la reprise du stop et de la validité, le budget
affiché à deux décimales et l’absence de soumission au double-clic. Un
prix d’entrée déplacé hors zone est explicitement refusé. Un changement
de génération invalide le lien avant la confirmation.

## Preuves de risque dans le journal

Le contrôleur de simulation ouvre deux positions de test. La troisième
soumission est refusée par le plafond. La relecture SQLite retrouve
les deux places occupées sur deux, la perte estimée de 3,75 € et le
budget de 10,00 €. Les chiffres restent identiques après clôture d’une
autre position. Les anciens checkpoints et dossiers se relisent avec
les preuves absentes signalées comme telles.

## Présentation et régression

- Rendu Qt Windows natif à 1 280 × 900 pixels, à 100 % et 125 %, avec
  le thème réel et des données fictives. Les motifs et les montants du
  journal restent visibles en faisant défiler le détail. À 125 %, la
  première ligne du journal est lisible en entier dans sa zone défilable.
- Tests des montants sur les cartes de compte, les confirmations et les
  vues de PnL. Les prix et quantités utilisent leur précision existante.
- 1 106 tests unitaires hors suites Qt isolées, 28 tests d’intégration
  et de flux de marché Qt et 24 tests Qt du panneau IG DEMO.
- Ruff, compilation Python, vérification du pack, audit SR 4.1 et diff Git.

Les contrôles ont utilisé les interfaces réelles avec des données de test.
Le journal durable commence à la soumission. Les motifs de préparation
s’affichent directement dans le ticket.
