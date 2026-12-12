# Constats

- Le Scanner détecte les candidats suivant des bougies clôturées. Le
  nouveau parcours conserve un identifiant par épisode, l’historique
  des décisions, la dernière fenêtre d’attente et le compte opaque.
- Les données de transaction IG donnent un PnL individuel et une
  référence. L’association à une proposition exige des références
  exactes et uniques. Les résultats sans association restent visibles
  dans les statistiques du compte. [Transactions IG](https://labs.ig.com/reference/history-transactions.html)
- Le PnL latent individuel est estimé pour le pilote avec le bid ou
  l’offer exploitable à la sortie et un cours frais. Les valeurs
  restantes disposent du PnL global affiché par le compte lorsque IG
  l’atteste. [Positions ouvertes IG](https://labs.ig.com/reference/positions.html)
- La couverture du Scanner et l’autorisation d’exécution sont deux
  preuves distinctes. Les autres marchés couverts peuvent apparaître
  comme opportunités, et leur envoi attend la qualification du contrat.
  [Contrat d’ouverture OTC](https://labs.ig.com/reference/positions-otc.html)
