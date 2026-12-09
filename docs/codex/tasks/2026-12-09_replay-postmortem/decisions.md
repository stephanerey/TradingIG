# Décisions

- Le post-mortem réunit, pour chaque décision, les états exacts des trois
  variantes. Les raisons de filtre, de prix et de risque restent liées
  à l’événement qui les a réellement produites. Les frais, prix et délais
  d’une entrée sont affichés lorsqu’une exécution correspondante existe.
- Le spread est l’hypothèse commune de reconstruction du carnet. Les
  retards de publication et de réception dépendent des horodatages
  présents dans l’historique. Une date civile ne devient pas une heure.
- La console permet une consultation sans fichier. L’export CSV est une
  création explicite destinée à l’analyse locale. Il porte sur des champs
  sélectionnés et une empreinte, sans identifiant de compte, clés, article,
  chemin de configuration ou journal brut.
- Pour chaque plafond de positions, l’expérience repart d’un seul capital
  et d’un moteur de risque commun aux trois références. Les sorties connues
  sont traitées avant les entrées au même instant. Une sortie reçue en
  retard garde sa place jusque-là. Les propositions d’ouverture simultanées
  suivent un ordre déterministe fondé sur la référence du marché.
- Le cas de capacité n’utilise aucun abonnement. Il représente des
  bougies M1 fictives alignées et le même coût par variante. Les résultats
  du scénario ne renseignent pas la performance des marchés réels.
