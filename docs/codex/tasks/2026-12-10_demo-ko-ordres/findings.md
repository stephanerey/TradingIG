# Constats API IG

- IG distingue les familles de produits `KNOCKOUTS_*` dans les données de
  marché. IG France décrit le choix du KO à l’ouverture d’une Barrière,
  CALL ou PUT, depuis ses interfaces client. La référence publique de
  création OTC ne documente pas de champ KO ni la sélection de son niveau.
  [Types de marché](https://labs.ig.com/reference/markets-epic.html)
  [Création OTC](https://labs.ig.com/reference/positions-otc.html)
  [Barrières IG France](https://www.ig.com/fr/trading-sur-barrieres-et-vanilles/que-sont-les-produits-barrieres-comment-les-trader)
- Les recherches DEMO ont déjà retourné des noms de Barrières France 40.
  Qualifier la soumission demande une preuve reliant le compte
  Barrières et Options, l’EPIC et le niveau exact à un contrat d’écriture IG.
- IG Labs documente les ordres OTC STOP et LIMIT en V2. L’exemple Java d’IG
  fixe le chemin réel `/workingorders` et les méthodes POST, PUT, DELETE.
  [Création](https://labs.ig.com/reference/working-orders-otc.html)
  [Modification et annulation](https://labs.ig.com/reference/working-orders-otc-deal-id.html)
  [Exemple Java officiel](https://github.com/IG-Group/ig-webapi-java-sample/blob/master/ig-webapi-java-client/src/main/java/com/iggroup/webapi/samples/client/RestAPI.java#L2477-L2601)
- Une modification acceptée suivie d’un déclenchement avant la relecture
  peut être indéterminée. La documentation d’activité expose les effets
  de modification et d’exécution, mais la corrélation exacte à la position
  née de l’ordre amendé reste à relever en séance.
  [Confirmations](https://labs.ig.com/reference/confirms-deal-reference.html)
  [Activité](https://labs.ig.com/reference/history-activity.html)
