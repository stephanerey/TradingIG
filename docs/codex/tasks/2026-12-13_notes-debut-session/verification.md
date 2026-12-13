# Vérification du Tableau de bord

- **1 458 tests réussis** sous Windows, dont 1 398 tests unitaires,
  30 tests d’intégration et du streaming sélectionné et 30 tests du
  panneau d’ordres manuel. Les 83 tests ciblés sur le changement
  passent. Ruff, compilation Python et audits SR Method 4.1 réussis.
- Les cinq tests du poste de trading passent aussi avec le moteur
  Qt Windows à 125 %. Ils vérifient le cours de référence et la note
  des trois EPICs suivis, le diagnostic de la veille publique et
  l’isolation des comptes. Les rendus du Tableau de bord avec
  le détail US Tech 100 et des Diagnostics ont été vérifiés à cette échelle.
- Le calcul vérifié sur la base DEMO SQLite ouverte en lecture seule
  donne **75/100 pour l’US Tech 100 et le Pétrole US**, au
  **11 décembre 2026 à 21 h 43, heure de Paris**. La clôture de référence
  est datée par la dernière bougie M1 qualifiée.
- Les tests REST et catalogue utilisent un transport fictif. Ils
  couvrent la réponse partielle, la fiche manquante, le repli exact
  et l’arrêt en cas de quota, ainsi que l’absence de statut de
  négociabilité déduit d’une recherche.
  [Lecture groupée IG](https://labs.ig.com/reference/markets.html)
  [Fiche par EPIC](https://labs.ig.com/reference/markets-epic.html)

La relance de l’application et la reconnexion DEMO restent à faire
pour vérifier les nouvelles fiches de contrat renvoyées par IG.
