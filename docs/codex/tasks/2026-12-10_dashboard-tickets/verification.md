# Vérification du suivi des tickets de simulation

## Scénario d’intégration

Une horloge contrôlée et des données fictives permettent de préparer
deux contrats avant d’afficher le tableau de bord. L’Or Spot attend une
conférence de la Fed. Le France 40 est bloqué par le plafond de risque
par opération. La table montre leurs motifs indépendamment.

Après la fenêtre, une nouvelle bougie, un contexte actualisé et une
cotation fraîche rendent le ticket de l’Or Spot prêt à confirmer sans
navigation. L’expiration de la cotation ou son retrait temporaire du
catalogue lui retire cet état et conserve le brouillon. La ligne
rouvre le bon contrat avec la quantité et les frais saisis. Une réponse
Non produit zéro ordre. Le Oui ouvre une seule position en simulation et
retire le ticket correspondant. Le changement de compte vide le suivi.

## Présentation et régression

- Vue Windows Qt inspectée à 100 % et 125 % avec une fenêtre de 1 200 × 900
  pixels logiques et des données fictives.
- 1 129 tests unitaires hors suites Qt isolées, 28 tests d’intégration
  et de flux de marché Qt et 24 tests Qt du panneau IG DEMO.
- Ruff, compilation Python, vérification du pack, audit SR 4.1 et diff Git.
