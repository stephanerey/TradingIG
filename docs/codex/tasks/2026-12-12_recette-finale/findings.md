# Constats et dépendances

- IG Labs documente les routes d’ordres OTC sur le gateway LIVE.
  La qualification manuelle porte sur le contrat CFD France 40 EUR
  du pilote existant, avec vérification des règles exactes du courtier.
  [Guide IG](https://labs.ig.com/rest-trading-api-guide.html)
  [Positions OTC](https://labs.ig.com/reference/positions-otc.html)
  [Ordres en attente](https://labs.ig.com/reference/working-orders-otc.html)
- Le contrat public d’ouverture OTC ne décrit pas la sélection du KO.
  Le projet ouvre la fiche Barrière en lecture, avec isolement de compte,
  d’environnement et d’EPIC. La soumission exige un contrat officiel.
  [Constats Barrières](../2026-12-10_demo-ko-ordres/findings.md)
- Les archives peuvent comporter des fermetures attestées et des
  interruptions de collecte. Les bougies disponibles permettent de
  rejouer les fenêtres isolées et d’indiquer les interruptions en UTC.
- Un déclenchement entre l’amendement de l’ordre IG et la relecture
  reste à réconcilier lorsque le lien ordre-position est inconnu.
  La recette pourra relever la réponse IG sous forme anonymisée.
