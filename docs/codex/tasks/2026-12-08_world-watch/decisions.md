# Décisions de mise en œuvre

- La veille est accessible dans **Macro / IA → Veille mondiale**. Elle démarre à
  la demande et s’exécute dans le processus TradingIG. Le bouton d’actualisation
  interroge les sources arrivées à échéance. L’arrêt empêche de lancer la
  requête suivante du cycle.
- Les flux officiels sont lus toutes les cinq minutes, les calendriers toutes
  les heures et GDELT toutes les trente minutes lorsque le fournisseur est
  activé. GDELT recherche sur les six dernières heures. Chaque recherche Tavily
  ciblée revient à échéance au bout d’une heure après la dernière tentative.
- Les recherches Tavily demandent une activation dédiée dans la veille et une
  clé Tavily enregistrée. Chaque recherche réserve un crédit avant l’appel,
  avec réconciliation selon l’usage fourni. Une tentative dont l’usage reste
  incertain conserve sa réservation. Le budget partagé est de 704 crédits par
  mois pour les appels programmés et de 900 crédits au total.
- Les échéances sont collectées de la veille au trentième jour suivant. Les
  horaires attestés sont convertis en UTC. Les dates civiles Eurostat sont
  conservées selon Europe/Luxembourg, avec une identité fondée sur le jour, le
  thème et le titre. L’heure de publication, l’heure de mise à jour et l’heure
  de réception ont chacune leur champ.
- Le journal SQLite existant enregistre le titre, le lien, la source,
  l’attribution, les horodatages et les états de couverture. Il déduplique les
  observations et garde les révisions. La vue restaure les données après
  redémarrage, projette les échéances à venir et affiche les publications
  récentes sur sept jours.
- L’état de chaque source et le retard au-delà de sa cadence restent visibles.
  Une page FOMC future encore indisponible entraîne une couverture partielle.
  Les échecs HTTP et TLS des flux officiels sont signalés comme indisponibles.
  Les appels réseau conservent la validation TLS et restent limités aux hôtes
  officiels fixés.
- Les événements sont associés par thème aux marchés du Scanner pour le suivi
  visuel. Le calcul du sentiment, les règles de temporisation et la comparaison
  des décisions relèvent du lot 3.
