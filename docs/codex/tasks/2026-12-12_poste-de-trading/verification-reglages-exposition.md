# Réglages, exposition et exécution du pilote

## Préférences et périmètre

Le compte IG connecté fournit la portée exacte des réglages d’ordres. La
persistance emploie la référence opaque du compte et son environnement.
Deux comptes partageant le même identifiant dans DEMO et LIVE restent
distincts. Les nouvelles préférences démarrent en lecture seule pour les
ordres. L’autorisation OpenAI s’exprime en nombre de requêtes par jour UTC,
partagé entre comptes. Les appels Tavily et X ont des opt-ins indépendants.

Le plafond au choix compte positions ouvertes et ordres en attente. En
mode montant, la somme inclut l’exposition brute du nouvel ordre et des
engagements déjà attestés. Pour le mini-France 40 du pilote, la formule
est quantité × valeur du point × le plus élevé du niveau d’entrée ou
du cours vérifié disponible. Le montant mesure l’exposition, distincte
de la couverture immobilisée chez IG. La version pilote exige le
compte EUR et les termes du contrat attestés.
[Valeur du point du mini-France 40](https://www.ig.com/fr/apprendre-a-trader/trader-indices) · [Calcul de la couverture IG](https://www.ig.com/fr/couvertures-cfd)

## Vérification hors ligne

- **261 tests ciblés** passent. Ils couvrent les préférences et la
  configuration existante, le formulaire des profils, le transport
  fictif IG et le service qui prépare, envoie et réconcilie le pilote.
- Le test de préparation retient la même cotation pour les trois
  valeurs indicatives du ticket. Les tests de soumission remontent
  le rejet au dernier contrôle pour les ordres concurrents, le
  notionnel devenu trop élevé, le signal devenu invalide et
  l’élargissement du spread.
- Le même identifiant Scanner renvoyé après réouverture de la base
  conserve un unique envoi. Un ordre conditionnel confirmé peut
  être réconcilié après exécution immédiate en présence d’autres
  positions ou ordres, à partir de sa référence et de son identité
  broker.
- L’historique des clôtures relit une page bornée des transactions
  IG. Les lignes EUR et le format localisé `ORDRE / E` conservent
  leurs montants individuels, identités, dates et quantités signées.
  Les mouvements de trésorerie restent écartés. La troncature est
  signalée pour que la synthèse puisse distinguer un historique
  partiel. [Transactions IG v2](https://labs.ig.com/reference/history-transactions.html)
- L’onglet Automatisation a été rendu et inspecté sous Qt Windows
  à 100 % et 125 %, en français et anglais, avec un compte fictif.
  Ruff et la vérification du diff passent.

La campagne emploie des comptes synthétiques, des transports fictifs
et des configurations ou bases temporaires.
