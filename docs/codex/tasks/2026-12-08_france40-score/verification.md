# Vérification

## Collecte publique

Le parcours de production de la veille a lu la série JSON-stat
`namq_10_gdp` depuis une base temporaire le 8 décembre 2026. Pour la
France, la valeur publiée au T3 2026 ressort à −0,2 % sur le trimestre.
L’API a indiqué une mise à jour le 7 décembre à 22 h UTC. La réception
locale est celle du 8 décembre. La note de fond obtenue vaut **−10/100**.
La réouverture de la base a retrouvé cette note. Une décision située une
microseconde avant la réception ne voyait aucune donnée de fond.
[Série Eurostat](https://ec.europa.eu/eurostat/databrowser/view/namq_10_gdp/default/table?lang=fr) ·
[Résultats de l’Insee](https://www.insee.fr/fr/statistiques/9165918)

## Régression et interface

Les tests couvrent la qualification du pays, de la fréquence et de l’unité,
les valeurs absentes, la provenance, l’expiration, les révisions SQLite
et le filtrage des réceptions futures. La note de fond reste consultative.
- Rendu natif vérifié à 1 000 × 800. Parcours GUI à 125 % sur Windows avec
  la source Eurostat réelle, un journal temporaire et IG déconnecté. Le
  raccourci de l’onglet des notes a ouvert la veille, et l’actualisation
  a rendu visibles **−10/100**, la date de version et le lien de la série.
- Les 1 016 tests principaux, 28 tests Windows GUI, Lightstreamer et
  intégration en groupe isolé et 22 tests dédiés aux ordres manuels DEMO
  passent. Ruff, compilation Python, vérification du pack SR 4.1 et audit
  projet passent également.
