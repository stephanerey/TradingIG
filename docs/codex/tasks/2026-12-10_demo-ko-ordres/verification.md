# Vérification groupée

## Vérification hors ligne

- 1 284 tests réussis, répartis en 1 229 unitaires, 29 tests d’intégration
  et de flux et 26 tests du panneau IG DEMO. Ruff, compilation Python et
  contrôles SR Method 4.1 passent. L’affichage Qt des ordres et de la
  fiche Barrière a été vérifié sous Windows à 100 % et à 125 %.
- Transport HTTP fictif, SQLite temporaire et interface Qt. Cas de
  création STOP/LIMIT, sens BUY/SELL, GTD/GTC, édition, annulation et
  validation du compte à l’envoi.
- Refus d’un seuil déjà franchi, ordre changé entre préparation et
  envoi, stop élargi, liste indisponible, confirmation ambiguë,
  réconciliation et invalidation d’un dialogue en basculant vers LIVE.
- La fiche Barrière distingue le KO, la prime et le stop du CFD.
  Son estimation dépend du contrat exact et de la fraîcheur prouvée.

## Recette authentifiée à regrouper

1. Rouvrir TradingIG après la collecte, sélectionner le compte CFD DEMO
   éligible et vérifier la liste **Positions et ordres → En attente**.
2. Créer un ordre CFD à distance du seuil sur un marché ouvert, avec stop
   et objectif. Vérifier la liste dans TradingIG et dans My IG, modifier
   le seuil et resserrer le stop en conservant l’objectif, puis annuler.
3. Vérifier un déclenchement supervisé et la transition vers positions et
   historique. Si un ordre est déclenché entre la modification et la
   relecture et que le lien reste incertain, examiner le statut et gérer
   la position dans IG DEMO. Relever les identifiants sous forme anonymisée
   pour qualifier la future corrélation.
4. Sur une Barrière du compte DEMO, relever la famille, l’EPIC, le champ
   exact du KO, le prix de la prime horodaté et sa valeur par point.
   Une ouverture applicative dépend du contrat officiel d’écriture pour
   le compte Barrières et Options.
5. Vérifier le retour à IG LIVE en lecture seule. Exécuter le reste de la
   recette marché et réévaluation Scanner.
   [Recette R11](../2026-12-10_suite-r11/verification.md)
