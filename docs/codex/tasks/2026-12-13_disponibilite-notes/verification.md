# Vérification du Tableau de bord

- **1 444 tests réussis** sous Windows, dont 1 384 tests unitaires,
  30 tests d’intégration et du streaming sélectionné et 30 tests du
  panneau d’ordres manuel. Ruff, compilation Python et audits
  SR Method 4.1 réussis.
- Résultat du journal local vérifié en SQLite lecture seule. La note
  du France 40 du 11 décembre vaut **75/100 à 21 h 42, heure de Paris**.
- La simulation Qt Windows à 125 % reprend les trois EPICs des captures.
  Elle vérifie les noms du catalogue, le score archivé avec sa
  provenance, la cotation indicative, les variations de référence
  distinctes et l’état des cinq marchés quand les opportunités
  sont vides.
- Un test de connexion reconstitue le catalogue à partir d’une
  lecture groupée fictive. Le relevé marque la fermeture là où IG
  l’annonce et ne fournit aucun prix valide au ticket d’ordre.
  [Statuts de marché IG](https://labs.ig.com/reference/markets.html)

À la recette, relancer la GUI V2, reconnecter le compte DEMO et
ouvrir le Tableau de bord. Vérifier la réapparition des références,
le motif par marché et le détail horodaté de la note d’archive.
La validation des nouveaux prix et bougies reste à faire en séance.
