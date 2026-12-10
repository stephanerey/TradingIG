# Vérification de la chronologie des tickets de simulation

## Trajet hors ligne sur deux contrats

Dans un scénario fictif, l’Or Spot attend la conférence de la Fed. La
chronologie montre la fin d’attente, la disponibilité du nouveau signal
et le passage à l’état prêt à confirmer. La perte puis le retour de la
cotation ajoutent les transitions correspondantes. Une cotation reçue
pendant un état inchangé ne crée aucune ligne.

Le France 40 passe en refus pour le budget après modification de la
quantité. La perte estimée courante se met à jour lorsqu’on réduit la
taille. Le montant observé lors du premier refus reste dans cette
transition. Chaque contrat garde sa chronologie. Le passage par le
tableau de bord ne crée aucun ordre. Le scénario vérifie la confirmation
manuelle dans le ticket de simulation.

## Vérifications techniques

- Historique borné et heure réellement observée en cas d’ajustement de
  l’horloge, déduplication par motif stable et isolation des contrats.
- Vue Qt native inspectée sous Windows à 100 % et 125 % dans une fenêtre
  de 1 200 × 900 pixels logiques avec données fictives.
- 1 132 tests unitaires hors suites Qt isolées, 28 tests d’intégration
  et de flux de marché Qt et 24 tests Qt du panneau IG DEMO.
- Ruff, compilation Python, vérification du pack, audit SR 4.1 et diff Git.

Une exécution de la suite a détecté un bouton supplémentaire dans un
test du Scanner historique. Le test isolé et la relance complète avec
diagnostic Qt ont réussi. L’origine de cet écart intermittent reste à
identifier.
