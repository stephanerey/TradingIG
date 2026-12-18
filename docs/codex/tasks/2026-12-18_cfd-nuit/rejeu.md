# Quatre favoris DÉMO pendant la nuit du 18 décembre 2026

**L’or a reçu des cotations et produit deux plans d’achat distincts.** Le journal conserve huit passages de ces deux plans en état actif. Les huit évaluations locales ont refusé le même contrat avec le motif `CFD_UNVERIFIED`. Le Scanner M1 a continué son propre calcul sur 23 minutes. La mention « Scanner bloqué » indique ici un coût impossible à classer.

Le [fichier de résultats](rejeu.json) distingue les événements réellement enregistrés et les contrôles hypothétiques. La plage est comprise entre **01 h 14 min 27 s incluse et 01 h 38 min 00 s exclue à Paris**, soit 00 h 14 min 27 s à 00 h 38 min 00 s UTC. Les trois résultats séparés sont le diagnostic historique, le classement du Scanner sous hypothèses et la réévaluation des activations des Plans.

## 1. Observations du journal avant correction

Chaque évaluation du Scanner correspond à une stratégie. Plusieurs stratégies peuvent s’exprimer sur la même minute. La colonne « Préchauffage » compte séparément les contrôles sautés pour historique insuffisant. La dernière colonne compte les bougies M1 consécutives retenues lors du dernier contrôle, y compris les bougies d’avant la session lorsque leur continuité a été conservée.

| Contrat suivi | Évaluations | Achats | Ventes | Sans direction | Minutes directionnelles | Préchauffage | M1 consécutives |
|---|---:|---:|---:|---:|---:|---:|---:|
| France 40 IMF | 9 | 3 | 0 | 6 | 3 | 54 | 19 |
| US Tech 100 IEN | 6 | 0 | 1 | 5 | 1 | 60 | 23 |
| Or Spot CEF | 69 | 1 | 23 | 45 | 21 | 0 | 96 |
| Pétrole FWE3 | 6 | 0 | 1 | 5 | 1 | 60 | 23 |
| **Total** | **90** | **4** | **25** | **61** | **26 couples contrat-minute** | **174** | |

Les 29 évaluations directionnelles utilisent toutes `NEWS_NEUTRAL` comme contexte effectif du Scanner. Aucun candidat n’a été enregistré. Deux achats France 40 sont classés en surveillance. Les 27 autres décisions directionnelles portent `no_trade`. À elle seule, une direction technique n’indique ni l’état des Plans ni la capacité à calculer un ticket.

- **France 40, `IX.D.CAC.IMF.IP`**. La devise EUR et le tarif ont été qualifiés. Le spread enregistré est de 4 points. Le troisième achat est marqué par une discontinuité de données. La minute ouverte à 01 h 17 à Paris manque dans les bougies BID de la fenêtre. La série reprend ensuite à 01 h 18. Le premier instantané REST de 01 h 14 indiquait `OFFLINE`. Il ne décrit pas l’état de toute la session.
- **Nasdaq, `IX.D.NASDAQ.IEN.IP`**. Les deux lectures du catalogue présentent une seule devise USD avec `isDefault=false`, un point d’indice, une valeur de point de 1 et une taille minimale de 0,2. Les erreurs enregistrées sont `CFD_CURRENCY_UNVERIFIED` et `CFD_FX_INCOMPATIBLE`. On dispose séparément de 22 minutes PRICE et 9 559 observations de cotations appariées.
- **Or, `CS.D.CFEGOLD.CEF.IP`**. Les deux fiches donnent `CURRENCIES`, `CONTRACTS`, une seule devise USD avec `isDefault=false`, `onePipMeans="1"`, `valueOfOnePip="1.00"`, échelle 1 et taille minimale de 0,1. Les 69 calculs relèvent les deux erreurs du Nasdaq plus `CFD_COMMISSION_CURRENCIES`. La réception de 23 bougies BID est confirmée. Sur les 24 signaux directionnels, le spread retenu vaut 1,10 point dans 23 cas et 0,90 dans un cas.
- **Pétrole, `EN.D.CL.FWE3.IP`**. L’échéance est `JAN-27`, l’unité `1 cent per barrel`, l’échelle 1, la devise EUR, le minimum 1. Les motifs enregistrés sont `CFD_PRICE_UNIT_UNVERIFIED`, `CFD_POINT_VALUE_MISSING` et `CFD_COMMISSION_DATED`. L’archive séparée comporte 22 minutes PRICE et 172 observations appariées.

Les bougies des références IFD ou UEF ne sont jamais transférées à IEN ou FWE3. PRICE et CHART sont deux sources distinctes. Les bougies PRICE de la première minute partielle et de la minute encore en cours sont exclues par le collecteur.

### Ce qui manque pour conclure sur le change

Le catalogue contient un instantané REST EUR/USD reçu à 01 h 14 min 44 s à Paris, avec un BID de 1,07242, un ASK de 1,07255, cinq décimales et un facteur de 10 000. Le multiplicateur de pip coexistait donc avec des cours déjà décimaux. Le correctif distingue cette convention pour la paire vérifiée en DÉMO. La base ne conserve dans cette fenêtre **aucune minute PRICE EUR/USD** et aucun taux qualifié dans les 90 évaluations. L’absence d’archive n’établit pas l’absence de réception réseau. Aucun prix REST n’a remplacé une cotation de change simultanée.

L’examen des fiches corrigé reconnaît les quatre devises natives et une valeur de point de 1,00 par unité dans chaque devise. Pour IEN et CEF, la vérification d’un contrat directement en EUR continue d’échouer. Seul le contrat USD exact est utilisé pour le contrôle en portefeuille EUR.

## 2. Contrôle du classement du Scanner

Le [script de rejeu](../../../../scripts/replay_demo_night.py) reconstitue chaque signal directionnel à partir de ses niveaux, scores, poids, veto et heures archivés. Il vérifie d’abord les **29 classements d’origine** avec `SetupScoringService`. Il recalcule ensuite uniquement la composante de coût avec le contrat issu de la dernière fiche publique déjà reçue, le barème résolu par le code DÉMO et le spread simultané enregistré. Les seuils restent ceux du projet.

Ce second passage est **hypothétique**. Faute de disposer systématiquement des deux ticks d’origine, le test utilise le bord prudent de la zone BID et le spread enregistré pour vérifier le minimum de notionnel. Pour les deux contrats USD, le test injecte uniquement une paire EUR/USD fictive de **1,034 / 1,035**, issue de la recette préexistante. Le validateur de l’échelle s’appuie sur la fiche EUR/USD archivée. Le taux fictif est traité séparément à chaque instant d’évaluation.

| Contrat | Classement initial des signaux directionnels | Classement du contrôle | Coût estimé / gain brut dans le contrôle |
|---|---|---|---:|
| France 40 | Deux surveillances, un refus | Identique, 63,24 deux fois et 51,47 avec veto | 155,73 à 183,15 % |
| Nasdaq IEN | Une vente sans note | Surveillance à 60,29 | 11,37 % |
| Or CEF | 24 décisions sans note | 18 surveillances à 63,24 et 6 à 72,06 | 30,76 à 38,92 % |
| Pétrole FWE3 | Une vente sans note | Refus à 54,41 | 177,48 % |

Le changement permet de classer les signaux dans ce contrôle. **Aucun ne franchit 75/100.** Il n’y a aucun ajout de candidat ou de contexte directionnel. La comparaison ne permet pas de reconstituer un taux historique absent ni de conclure à un résultat financier.

## 3. Contrôle indépendant des huit activations Or Spot

Les huit instantanés ont une veille `WATCH_CALM`, un risque événementiel bas et un statut `TRADEABLE`. Chacun est rapproché de la révision active, de la dernière bougie M1 clôturée disponible, du contrat suivi et du couple BID/ASK effectivement observé. Les niveaux de la structure M5, le sens et l’instant de confirmation proviennent du journal. Les deux plans sont des achats. Ils sont indépendants des signaux M1 du tableau précédent.

| Entrées de la simulation | Résultat pour les huit épisodes |
|---|---|
| Application au moment des faits | Huit refus `CFD_UNVERIFIED`, zéro brouillon |
| Nouveau code et seules données archivées | Huit `PORTFOLIO_UNKNOWN`. Le capital hypothétique de l’époque n’est pas dans l’archive. |
| Portefeuille fictif et hypothèses de frais, sans PRICE EUR/USD | Huit `CURRENCY_MISMATCH` |
| Portefeuille et change fictifs, sans estimation du glissement et du financement | Huit `TRADING_COSTS_UNKNOWN` |
| Portefeuille, change et estimations fictifs réunis | Huit `SIMULATION_READY`, soit deux plans distincts et six réactivations |

Le dernier contrôle réutilise les valeurs de [la recette des cinq marchés](../../../../tests/integration/test_market_plans_five.py) et [du test de change](../../../../tests/unit/test_workspace_cfd_price_scope.py). Chaque simulation est indépendante, sur un portefeuille fictif vierge de 10 000,00 EUR. Le glissement supposé est de 0,10 point par côté, le financement de 0,25 USD par unité et le change de 1,034 / 1,035. Le code calcule les frais de conversion et le tarif de ce CFD. La quantité est le minimum observé de 0,1. Les prix de l’or sont ceux des activations. L’entrée simulée inclut le glissement sur l’ASK. Les sorties se font au BID.

| Heure de Paris | Origine et épisode | BID / ASK constatés | Entrée fictive | Perte estimée EUR | Gain estimé EUR |
|---|---|---:|---:|---:|---:|
| 01 h 16 min 31 s | IA 1 | 3 688,19 / 3 689,29 | 3 689,39 | 0,62 | 0,78 |
| 01 h 16 min 46 s | IA 2 | 3 688,17 / 3 689,77 | 3 689,87 | 0,67 | 0,73 |
| 01 h 18 min 00 s | IA 3 | 3 688,20 / 3 689,30 | 3 689,40 | 0,62 | 0,78 |
| 01 h 31 min 15 s | Technique 1 | 3 687,14 / 3 688,24 | 3 688,34 | 0,52 | 0,88 |
| 01 h 31 min 43 s | Technique 2 | 3 687,14 / 3 688,24 | 3 688,34 | 0,52 | 0,88 |
| 01 h 32 min 03 s | Technique 3 | 3 687,98 / 3 689,08 | 3 689,18 | 0,60 | 0,80 |
| 01 h 32 min 20 s | Technique 4 | 3 687,91 / 3 689,01 | 3 689,11 | 0,59 | 0,81 |
| 01 h 32 min 24 s | Technique 5 | 3 687,98 / 3 689,08 | 3 689,18 | 0,60 | 0,80 |

Le stop des deux plans s’affiche à 3 683,38, la cible à 3 697,88. Ces montants restent conditionnels et ne se cumulent pas. Chaque ligne vérifie un brouillon local autonome à l’instant de son activation. Aucun résultat de clôture n’est déduit. Le test n’établit aucune admissibilité au courtage. Il n’y a aucune activation journalisée des trois autres favoris pendant la fenêtre.

## Reproduction hors connexion

Depuis la racine du dépôt sous PowerShell, le script ouvre exclusivement la base existante en lecture seule et émet les données anonymisées sur la sortie standard. Les tests fonctionnent également sans base utilisateur à partir d’exemples isolés et de la preuve du présent dossier. Les identifiants de plans, de comptes, de sessions, les requêtes des fournisseurs et les réponses brutes sont exclus du rapport.

```powershell
$env:PYTHONPATH = "$PWD\src"
$env:PYTHONUTF8 = "1"
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
.\.venv\Scripts\python.exe -B -m scripts.replay_demo_night
.\.venv\Scripts\python.exe -B scripts/verify_daily_workspace.py --worker tests/unit/test_replay_demo_night.py
.\.venv\Scripts\python.exe -B -m ruff check --no-cache scripts/replay_demo_night.py tests/unit/test_replay_demo_night.py
```

Le rejeu a terminé avec le code 0. Les trois tests ciblés ont réussi sans tentative réseau Python. Ruff n’a relevé aucune anomalie dans les deux fichiers Python. Le premier essai a permis de corriger un défaut de tri lexicographique des secondes UTC entières face aux fractions de seconde. La fenêtre inclut désormais les fractions de la seconde initiale et exclut celles de la seconde finale. Le script n’ouvre aucune connexion IG ou IA et ne modifie aucun réglage.

Les observations du Scanner et celles des Plans sont pseudonymisées séparément. Le contrôle vérifie un périmètre DÉMO unique dans chaque famille, le lien entre le journal des Plans et les bougies, puis le même contrat suivi dans la plage demandée. Il ne cherche pas à identifier le titulaire du compte. Une autre session devra attester la réception et l’échelle effectives du change PRICE.
