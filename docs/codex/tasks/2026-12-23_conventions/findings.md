# TradingIG 2.0.0+20261223.2 · Contrôle de la séance DÉMO

## Résultat pour la séance du 23 décembre

La session lancée à 17 h 26 (Paris) était en **Observation**. Les 198 relevés budgétaires disponibles à 20 h 44 min 58 s signalaient l’absence des trois références de capital. Les 12 synthèses reçues comprenaient quatre idées conditionnelles d’achat du Nasdaq. Le contrôle les a écartées avant le calcul du ticket. Même une idée recevable aurait encore eu besoin des données financières et de l’autorisation effective de la séance.

| Réception à Paris | Premier obstacle dans le dossier reçu | Résultat du rejeu |
|---|---|---|
| 18 h 51 min 47 s | Dossier préparé à 18 h 50 min 33 s. Dernière clôture horaire à 17 h. Seulement 57 des 60 minutes PRICE nécessaires à la clôture de 18 h | H1 périmée |
| 19 h 08 min 38 s | Stop et seuil d’invalidation identiques à 27 711,20 | Plan écarté |
| 19 h 25 min 23 s | Stop et seuil d’invalidation identiques à 27 723,20 | Plan écarté |
| 20 h 31 min 28 s | Quatrième condition NOW sur prix ASK, alors que le signal du dossier est en BID | Plan écarté |

Le premier plan présente aussi un stop égal au seuil d’invalidation. Sur le dernier, le stop de 27 748,50 est au-dessus de l’invalidation à 27 744,10 pour un achat. Le tableau indique le premier contrôle en échec. Aucun prix n’a été déplacé et aucun plan historique n’est réactivé.

Le contrôle des archives au moment précis de chaque dossier a retrouvé les clôtures H1 de 17 h, 19 h, 19 h et 20 h respectivement. Aucune série indépendante complète n’a permis d’attester la clôture de 18 h. Les données collectées après chaque décision ont été exclues.

[Voir les quatre refus et les deux tickets de simulation dans les panneaux de TradingIG](plans.png)

## Ce qui change

- La requête indique la base de prix, l’ordre strict des niveaux et la séquence de confirmation. Une borne de prix exécutable appartient au champ `entry`. Le moteur contrôle les preuves, les niveaux et chaque étape à réception.
- Un contrôle commun signale les séries absentes ou périmées avant envoi et au retour. En cas de rejet, **Préparation**, le détail de l’instrument et le journal montrent le motif du nouveau refus. Le prochain dossier autorisé du même contrat peut rappeler un code de refus. Aucun second appel automatique de correction.
- Les observations mondiales doivent citer des sources identifiées, les bougies restent rattachées à leur marché. Sur les douze synthèses, la volatilité globale a cité une bougie non recevable douze fois, l’évolution dix fois, et le climat une source non datée onze fois. Ces rejets partiels sont distincts des refus de plans.
- Une heure manquante peut être retrouvée à partir d’une série complète du même contrat, déjà reçue. Les séries de déclenchement ne sont pas modifiées. Les contrats à échéance continuent d’exiger une preuve de l’échéance.
- En Observation DÉMO, un compte à plat dont le solde, le résultat et la marge vieillissent peut être relu même si le flux actualise encore les capitaux et le disponible. Le capital de début de journée peut être suggéré séparément si l’historique hebdomadaire est incomplet. Le minimum constaté pour le sommet est informatif. Une confirmation reste requise.

## À la relance

1. Vérifier la version dans le titre. Dans **Espace de travail → Préparation**, regarder le **mode effectif**, le budget et les motifs pour chaque contrat.
2. Dans **Risque**, vérifier les trois capitaux sur les relevés. Confirmer les données communes, puis les hypothèses pour chaque contrat exact. Un sommet, des frais ou un pas de quantité non documentés restent à renseigner. Aucune des 63 fiches DÉMO examinées pour les quatre favoris entre le 18 et le 23 décembre ne publiait le pas de quantité. La taille minimale ne permet pas de le déduire.
3. Chaque connexion démarre en **Observation**. Une modification des paramètres nécessite de confirmer à nouveau le mode. Pour observer les tickets sans transmission, choisir **Simulation locale** puis **Appliquer**. Seule une autorisation explicite de la session peut activer les ouvertures DÉMO.

Les essais valident le traitement local des données reçues et de scénarios fictifs. Ils ne mesurent ni la fréquence des futurs avis valides, ni la rentabilité d’une stratégie, ni l’acceptation d’une ouverture par le courtier. Voir [les contrôles et les limites](verification.md).
