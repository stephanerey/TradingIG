# Vérification du tableau de bord IG DEMO

## Parcours Qt hors ligne

Le routeur et le contrôleur IG DEMO réels ont utilisé un transport de
test. Une ouverture confirmée apparaît dans le tableau de bord sans
nouvelle lecture quand le contrôleur dispose déjà des positions. Une
modification du stop conserve la limite, puis une clôture retire la
position de la liste des positions ouvertes.

Pour une position déjà ouverte avant la première consultation, une seule
lecture est déclenchée. Une lecture indisponible est signalée sans lancer
de nouvelle tentative automatique lorsque l’utilisateur revient à
l’onglet. Un nouveau compte DEMO efface les données précédentes, et LIVE
ne déclenche aucune lecture IG DEMO. La simulation locale conserve sa
propre projection.

## Contrôle Windows et régression

- Rendu Qt Windows natif à 1 280 × 900 pixels avec le thème réel, à 100 %
  et 125 %. L’entrée, le stop et la limite sont visibles sans défilement
  horizontal. Le contrôle utilise une position fictive et la vue
  indique l’heure de dernière lecture.
- 24 tests Qt du panneau IG DEMO, dont les parcours ci-dessus.
- 1 094 tests unitaires hors suites Qt isolées et 28 tests d’intégration
  et de flux de marché Qt.
- Les suites de protection du transport et du service d’exécution ont
  été vérifiées dans la campagne hors ligne.
- Ruff, compilation Python, vérification du pack, audit SR 4.1 et diff Git.

Le contrôle a utilisé des réponses de courtier simulées. La position
de la capture utilisateur est visible après relance et connexion au
même compte tant qu’IG la renvoie parmi les positions ouvertes.
