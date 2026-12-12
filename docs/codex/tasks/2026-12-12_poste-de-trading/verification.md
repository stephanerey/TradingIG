# Recette du poste de trading

## Lancement

```powershell
Set-Location 'E:\PLDesign\IG_trading'
.\.venv\Scripts\python.exe -m trading_ig_assistant.main gui --ui v2
```

Le **Tableau de bord** s’ouvre directement. Le mode de passage d’ordres
se configure dans **Paramètres → Automatisation**, pour le compte
connecté. La veille publique se lance par défaut.

## Vérification technique

- **1 415 tests réussis** sous Windows, répartis en 1 355 tests
  unitaires, 30 tests d’intégration et du flux de l’instrument
  sélectionné et 30 tests du panneau manuel.
- Le lancement réel de la GUI V2 est exercé avec une base et une
  configuration temporaires, des coffres mémoire et des transports
  désactivés. Le Tableau de bord et les Paramètres ont aussi été
  inspectés avec données fictives à 100 % et à 125 % sous Qt Windows.
- Ruff, compilation Python, vérification du diff et audits
  SR Method 4.1 passent.

## Recette groupée en séance

1. Se connecter à IG DEMO. Vérifier la tendance, ses preuves et les
   valeurs suivies. La note technique indique son indisponibilité
   pendant le préchauffage des bougies.
2. Choisir **Confirmation manuelle**, puis le nombre maximal
   d’engagements. Refaire le scénario avec un plafond de notionnel
   brut en EUR. Les ordres en attente occupent aussi le plafond.
3. Observer une proposition France 40 dans **Opportunités**.
   Une temporisation indique son motif et son heure de réexamen.
   Après le report, observer le renouvellement du signal. Essayer une
   expiration volontaire et vérifier **Carnet → Non saisies** après relance.
4. Cocher une proposition et vérifier les valeurs et le compte indiqués
   sur la confirmation. Observer le résultat dans **Carnet → Envois IG**,
   puis la position, le stop et la limite. Vérifier le PnL réalisé
   et les statistiques après clôture, quand IG publie la transaction.
5. En mode **Automatique** DEMO, sélectionner les stratégies autorisées,
   examiner une décision et tester **Suspendre les nouveaux ordres**.
   Les commandes d’envoi manuel se retirent de la vue quotidienne.
6. Passer au compte LIVE. Vérifier la séparation des préférences et
   du carnet. L’automatisme LIVE exige une autorisation propre à ce
   compte et une ouverture Scanner DEMO confirmée par IG.
7. Pour les sources payantes, autoriser uniquement celles souhaitées.
   L’accès X demande `TRADINGIG_X_BEARER_TOKEN` et un compte X habilité.
   Dans `Automatisation`, le quota OpenAI vaut zéro tant que l’utilisateur
   choisit de garder ces analyses désactivées.

Les contrôles locaux utilisent un courtier et des fournisseurs fictifs.
Le carnet lit une page de clôtures sur trente jours et signale sa
troncature. Le PnL réalisé provient des transactions IG.
[Réglages et exposition](verification-reglages-exposition.md)
