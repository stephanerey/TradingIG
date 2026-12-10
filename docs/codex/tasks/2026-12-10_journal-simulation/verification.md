# Vérification groupée du journal de simulation

## Hors ligne

- Le scénario Fed utilise l’interface Qt et une base SQLite temporaire.
  Avant confirmation et après réponse Non, la proposition n’apparaît
  pas dans le journal. Un changement incompatible du contexte dans la
  boîte de confirmation bloque aussi la soumission. Un Oui valide relie
  le signal initial, le nouveau signal et la chronologie à la même
  position. Une nouvelle instance de lecture retrouve les étapes.
- La clôture manuelle après réduction partielle et les clôtures par
  stop modifié ou objectif relisent les chiffres du simulateur dans un
  journal rouvert. Le test ouvre aussi une sauvegarde de session au
  format antérieur. Une lecture avec un autre compte ou environnement
  garde son propre périmètre. Une ancienne provenance ou un marqueur
  invalide reste lisible avec les faits disponibles.
- Vue Qt native inspectée sous Windows à 100 % et 125 % à 1 200 × 900
  pixels logiques avec données fictives. La sélection d’une position
  remet la proposition liée en vue.
- 1 145 tests unitaires hors suites Qt isolées, 28 tests d’intégration
  et de flux de marché Qt et 24 tests Qt du panneau IG DEMO.
- Ruff, compilation Python, vérification du pack, audit SR 4.1 et diff Git.

## À regrouper lors de la validation en séance

1. Préparer un ticket du Scanner, consulter son motif d’attente, puis
   vérifier son passage à l’état prêt à confirmer quand les conditions
   sont réunies.
2. Ouvrir la position en simulation par confirmation manuelle. Dans
   **Tableau de bord → Suivi simulation**, sélectionner la proposition
   journalisée et comparer le signal confirmé au ticket.
3. Clôturer la position simulée. Relancer TradingIG et retrouver la
   proposition, le motif de clôture, le prix final et le PnL de la
   position corrélée avec le compte d’origine sélectionné.
