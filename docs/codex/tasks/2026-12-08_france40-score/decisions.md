# Décisions

- Récupérer la dernière valeur renseignée d’un trimestre clos dans la série
  de PIB français au sein de la veille. Le flux réutilise le transport HTTPS
  Eurostat à volume et délai bornés. Cadence horaire et lecture sans crédit.
- Afficher la conjoncture de fond pour le France 40. Multiplier la variation
  trimestrielle du PIB par 50, arrondir en points et plafonner à ±20 sur
  l’échelle de 100. Le facteur reste utilisable jusqu’au début du 120e jour
  qui suit la fin du trimestre, heure de Paris.
- Conserver la date de version du jeu de données et la réception locale.
  L’API ne donne pas l’heure de publication de l’indicateur. Journaliser les
  versions distinctes par trimestre et appliquer leur date de réception au
  replay, sans les introduire dans le filtre directionnel de court terme.
- Afficher séparément l’état technique selon la connexion et l’état du flux.
  Le compteur de bougies du Scanner renseigne le préchauffage une fois le flux
  actif.
