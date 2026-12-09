# Vérification du post-mortem

## Rapport et export sur données fictives

`replay-economics --example --post-mortem` retrouve les 4, 3 et 2 clôtures
simulées du comparatif initial, avec +10,29 €, +7,24 € et +4,39 € nets.
Le rapport couvre 92 décisions. Il met en évidence 55 écarts entre
variantes, 45 décisions en temporisation calendrier et 56 décisions avec
actualité directionnelle. Une publication horodatée a été reçue après 60 s.
La trace relie l’entrée après la réception de la bougie, les deux prix,
les commissions et le résultat à la position simulée correspondante.
L’export contient 276 lignes de données, soit 92 par variante, en UTF-8
avec marque d’encodage pour l’ouverture dans un tableur.

## Portefeuille fictif à capital commun

`replay-economics --capacity-example` rejoue trois propositions sur des
bougies M1 alignées. Chaque portefeuille repart de 10 000 € avec les mêmes
coûts et un seul moteur de risque par plafond.

| Plafond | Pic de positions | Risque ouvert maximal | Clôtures | Résultat net simulé |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 2,70 € | 1 | +2,60 € |
| 2 | 2 | 5,40 € | 2 | +5,20 € |
| 3 | 3 | 8,10 € | 3 | +2,80 € |

Le plafond de 2 retient le France 40 et l’Allemagne 40 et refuse le US
Tech 100. Avec 3 places, le US Tech 100 ferme au stop. Les tests contrôlent
le maintien d’une place occupée tant que la clôture reste à recevoir et
la valorisation commune des sorties connues à la même heure.

## Lecture de l’archive France 40

Lecture de 82 bougies `IX.D.CAC.IMF.IP`, DEMO, M1, MID, du 8 décembre
2026 entre 20 h 19 et 21 h 41 UTC. La partition de test contient les 30
dernières bougies. La stratégie a proposé 30 ventes. Pour les deux
premières variantes, 25 ouvertures étaient hors zone d’entrée, 3 avaient
des niveaux incompatibles avec le prix d’ouverture et 2 étaient trop
proches de la fin de l’échantillon. Le filtre actualité a mis les 30
décisions en attente faute de preuve directionnelle. Aucune entrée
simulée ni mesure de PnL pour cet échantillon.

## Régression et contrôle SR 4.1

- 1 088 tests unitaires hors suites Qt isolées.
- 28 tests d’intégration et de flux de marché Qt.
- 22 tests du panneau IG DEMO manuel.
- 28 tests ciblés sur l’économie du replay, la corrélation des décisions et
  la commande finale. Ils sont compris dans la campagne unitaire.
- Ruff, compilation Python, vérification du pack, audit SR 4.1 et
  `git diff --check` réussis.

## Limites de validation

La comparaison de capacité porte sur un scénario fictif en devise commune
avec coûts fixes. La validation sur archives se limite au France 40 et à
cette fenêtre. Elle utilise les réceptions SQLite locales en lecture seule.
