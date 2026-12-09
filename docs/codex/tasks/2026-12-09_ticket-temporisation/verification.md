# Vérification de la temporisation du ticket de simulation

## Scénario FOMC fictif

Le ticket d’achat sur l’Or Spot affiche le titre de la conférence et
l’heure UTC de fin de la fenêtre. Le scénario Qt avance l’horloge
pendant que le ticket est ouvert. L’ancien signal expire. À l’échéance,
le ticket attend une nouvelle bougie clôturée, un signal compatible,
une cotation récente et une évaluation du contexte faite après la
fenêtre. Il écarte un signal antérieur, un autre EPIC et un changement
de sens. La quantité et les frais saisis sont conservés.

La réévaluation produit zéro ouverture. La réponse Non et une actualité
devenue incompatible pendant la confirmation laissent la simulation
sans position. Le dernier Oui, avec le contexte et les contrôles requis,
produit une ouverture locale dans une simulation utilisant une base temporaire.
Les contrôles utilisent une horloge et des données fictives hors ligne.

## Présentation et régression

- Qt natif sous Windows à 100 % et 125 %. L’action est désactivée
  pendant l’attente et disponible après la réévaluation favorable.
- Contrôles de la temporisation en cas de perte du contexte, de ses
  bornes, de la couverture et du changement de session.
- 1 128 tests unitaires hors suites Qt isolées, 28 tests d’intégration
  et de flux de marché Qt et 24 tests Qt du panneau IG DEMO.
- Ruff, compilation Python, vérification du pack, audit SR 4.1 et diff Git.
