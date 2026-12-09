# Vérification

## Exemple autonome

Depuis le dépôt Windows, la commande suivante lance la comparaison hors
ligne. Les 126 bougies de l’or sont fictives. Les résultats portent sur la
partition de test de 92 bougies.

    .\.venv\Scripts\trading-ig-assistant.exe replay-economics --example

| Variante | Clôtures simulées | PnL net simulé |
| --- | ---: | ---: |
| Technique seule | 4 | +10,29 EUR |
| Technique et calendrier | 3 | +7,24 EUR |
| Technique, calendrier et actualité | 2 | +4,39 EUR |

Toutes les variantes ont le même capital de départ de 10 000 EUR, la même
exposition de 1 EUR par point et les mêmes coûts. Le scénario contient une
fenêtre FOMC, une réévaluation à l’ouverture et une absence temporaire de
preuve d’actualité. La taille et la construction du scénario ne permettent
aucune conclusion de performance.

## Archives locales réelles

Une exécution en lecture seule sur le France 40 DEMO MID a qualifié les 82
bougies M1 du 8 décembre de 20 h 19 à 21 h 41 UTC. La première réception
valide est postérieure de 59,523 ms à la clôture. Les réceptions de cette
séquence suivent les clôtures de 44,702 à 119,680 ms. La partition de test
compte 30 bougies, après 40 bougies d’apprentissage réservées et 12 de
validation. Aucun réglage de stratégie n’a été effectué dans cette exécution.

Avec les hypothèses du contrôle, les variantes technique et calendrier ont
chacune 30 décisions vendeuses et zéro entrée simulée. La plupart des
ouvertures étaient hors de la zone d’entrée. La variante avec actualité
produit 30 attentes pour absence de biais historique qualifié. Ce contrôle
vérifie la lecture des données et la restitution des refus.

Commande de reproduction de la fenêtre enregistrée et de ses hypothèses.

    .\.venv\Scripts\trading-ig-assistant.exe replay-economics --market FRANCE_40 --epic IX.D.CAC.IMF.IP --environment demo --price-basis mid --start 2026-12-08T20:19:00Z --end 2026-12-08T21:41:00Z --currency EUR --initial-equity 10000 --cash-per-point 0.5 --spread-points 2 --fee-per-unit-per-side 0.20 --slippage-points-per-side 0.10 --train-points 40 --validation-points 12

## Régressions

La preuve couvre les bougies tardives, les versions corrigées, les trous aux
bornes et les données SQLite en lecture seule. La simulation vérifie la
réouverture tardive, l’expiration, les protections, le risque, les coûts et
l’ordre conservateur des doubles touches. Les résultats restent attachés à
une empreinte et à un périmètre de marché exact.

La campagne finale donne 1 074 tests principaux, 28 tests Windows GUI,
Lightstreamer et intégration dans le groupe isolé et 22 tests dédiés aux
ordres manuels DEMO. Ruff, compilation Python, vérification du pack
SR 4.1, audit projet et contrôle du diff passent.
