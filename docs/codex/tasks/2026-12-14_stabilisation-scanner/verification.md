# Vérification

- **1 497 tests réussis** sous Windows, dont 1 437 tests unitaires,
  30 tests d’intégration et du streaming sélectionné et 30 tests du
  panneau d’ordres. La géométrie des pages est vérifiée avec le moteur
  Qt Windows. Les tests de qualification de la veille couvrent les
  données périmées, datées sans heure, incomplètes ou contradictoires.
- Les tests du catalogue couvrent le lot HTTP 500, la priorité aux
  références, un échec individuel isolé et l’arrêt après échecs répétés,
  authentification, quota ou panne de transport.
- Les régressions du flux vérifient une note valide pendant une
  nouvelle réception, la distinction CHART et PRICE, la péremption des
  cotations exactes et l’exclusion des instantanés de reconnexion.
- Le rendu Qt Windows à 125 % conserve exactement les mêmes largeurs
  de Cours, Technique et Actualité avant et après le réaffichage.
  La saisie de zéro et des frais décimaux est vérifiée sur un fichier
  temporaire, avec reprise au prochain calcul.
- Lecture SQLite à **13 h 07 à Paris**. La veille ne fournit de
  preuve directionnelle qualifiée ni de risque calculable pour les
  cinq références à cet instant. Les frais réels sont encore inconnus.
  Les calculs conservent cet état en l’absence de preuves nouvelles.
- Ruff, compilation Python et audits SR Method 4.1 réussis.

La réception des nouvelles fiches IG et les prochaines propositions
restent à vérifier à la suite de la relance de la V2.
