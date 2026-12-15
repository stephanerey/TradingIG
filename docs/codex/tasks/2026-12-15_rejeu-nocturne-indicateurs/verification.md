# Vérification

- 1 552 tests réussis sous Windows. La campagne hors écran comprend
  1 510 tests, dont l’intégration de simulation locale. Les 42 tests
  Qt exécutés séparément sous Windows couvrent la navigation, le ticket
  de simulation et le panneau d’ordres manuels. Les tests ciblés de la
  liste de suivi passent après l’optimisation du cache graphique.
- Le journal nocturne, relu en lecture seule, contient 2 534 signaux
  directionnels sur cinq références. Le France 40 à 8 h 27 a été
  écarté avant la préparation du ticket. Le rejeu du classement à
  coûts et données identiques donne 67,65/100 après qualification de
  la veille, pour un seuil d’opportunité de 75/100. Ce score autorise
  la surveillance avec un seuil de 60/100.
- Le rejeu de la veille vérifie les lectures Insee et Eurostat sur la
  nuit, les publications lues sans fait pertinent récent et la fenêtre
  `10:30–11:15 Europe/Paris`. Une preuve encore inconnue bloque la
  neutralité. Les tests vérifient l’heure d’origine, l’absence d’effet
  rétroactif et la réévaluation sur un signal frais après la fenêtre.
- Les tests graphiques vérifient EMA, RSI, ATR et MACD à partir de
  bougies clôturées du produit affiché même sans signal sélectionné.
  Deux échelles ou bases de prix incompatibles excluent les niveaux
  de stratégie. Un changement de la seule bougie en cours réutilise
  les courbes des bougies clôturées.
- Ruff, compilation Python, vérification du diff, carte du dépôt et
  audits SR Method 4.1 réussis.

La session IG DEMO ouverte correspond au code précédent. La validation
de la séance avec ces changements reste à faire après relance.
