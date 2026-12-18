# Rejeu local du 17 décembre et comparaison de trois résolutions

## Protocole arrêté avant le calcul des sorties

Ces expériences servent à mesurer les limites de l’archive. Elles ne changent ni les paramètres du Scanner ni les conditions d’autorisation des ordres. Les cas historiques, le rapprochement des Plans et le test de sensibilité des durées sont trois populations distinctes. Les résultats d’une population ne remplacent jamais une preuve absente dans une autre.

### Cas historiques et plans

- Deux témoins avant la généralisation. Recalcul des stratégies BID France 40 sur les seules bougies M1 clôturées et reçues avant chaque évaluation de 22 h 52 et 22 h 53 à Paris. Vérification du classement avec les composantes d’époque. Distinguer heure de clôture et réception de la bougie, horodatage du signal et évaluation. Côté IEN, exécuter la fixture antérieure inchangée et lire séparément les champs et notes archivés sur sa fenêtre.
- Journée du 17 décembre à Paris, du 16 à 23 h UTC inclus au 17 à 23 h UTC exclu. Révisions techniques par compte pseudonymisé, marché, EPIC et identifiant de plan. Parcourir aussi les révisions antérieures pour identifier les reports. Compter une activation lors d’un passage d’un état différent à ACTIVE, une réactivation à chaque retour après sortie. Des révisions ACTIVE consécutives ne créent aucun épisode supplémentaire. Ne publier aucun identifiant de compte, de session ou de plan. Ne pas traiter les favoris du soir comme une configuration attestée toute la journée.
- À la première activation, n’utiliser que l’instantané joint et les preuves déjà disponibles dans sa portée. Vérifier la chronologie, le risque événementiel, le contexte et les contrôles de simulation applicables. Une condition enregistrée qui interdit la simulation est un blocage identifié. L’absence de preuve de suivi, de conditions de contrat, de prix exact ou de portefeuille n’implique pas que le compte y aurait échoué. En pareil cas, signaler la preuve historique insuffisante. Aucune hypothèse de tarif, de capital, de taille, de change ou de suivi à partir du catalogue actuel. Ne conclure à une simulation possible qu’avec un brouillon attesté ou intégralement reproductible.

### Comparaison expérimentale des durées

1. **Données.** Archives DEMO disponibles du 8 décembre au 17 décembre inclus à Paris. Séparer chaque compte et EPIC. Retenir la première version clôturée des M1 BID et ASK appariées, OHLC cohérents, prix positifs et non croisés, reçues avant la fin de fenêtre et avant la clôture M1 suivante. Ne jamais combler de trou. Afficher la couverture et les contrats sans paires. Aucune transposition d’IFD à IEN ni d’UEF à FWE3.
2. **Témoin et variantes.** Conserver séparément les décisions M1 historisées du Scanner. Pour isoler la résolution, rejouer les trois stratégies techniques du profil existant sans modifier leurs paramètres sur les clôtures BID M1, M5 et M15. Regrouper les M1 complètes par multiples UTC stricts, reprendre le préchauffage de 24 barres après toute interruption. Comparer à la fois la disponibilité propre à chaque grille et les seules clôtures où les trois grilles sont prêtes. Aucun candidat forcé, aucun contexte, classement global ni avis IA inventé. Il s’agit d’une étude technique de trajectoires, indépendante du classement historique.
3. **Épisode.** Par contrat et grille, regrouper les stratégies prêtes de même sens à la même clôture. Un conflit de sens ou de niveaux interdit l’entrée. Le premier signal conserve ses niveaux et sa validité originale de cinq minutes, même en M5 et M15. Une seule hypothèse à la fois par série. Pendant sa validité ou la détention d’une position, compter séparément les signaux recouvrants sans rallonger la fenêtre.
4. **Entrée.** Appliquer la même règle de confirmation ensuite sur les trois grilles. Première nouvelle clôture M1 BID en zone, strictement supérieure à la précédente à l’achat ou inférieure à la vente, reçue après la décision. Première ouverture M1 strictement postérieure à la réception de cette confirmation, impérativement avant expiration. Ne pas réutiliser le cours qui vient de confirmer. Le BID de référence doit encore être dans la zone. Annuler si l’invalidation ou la cible BID a déjà été observée sur une barre intermédiaire. Pas de seconde tentative. Ne pas traverser minuit à Paris, un trou ou la fin d’archive.
5. **Prix et coûts.** Achat à l’ASK, revente au BID. Vente au BID, rachat à l’ASK. Les niveaux techniques sont sur le BID. Pour la vente, traduire les deux seuils de sortie en ASK en ajoutant une fois le spread d’entrée, puis utiliser réellement les barres ASK pour les tester. Le spread est déjà inclus dans les prix exécutables. Hypothèses de stress communes, sans valeur de tarif IG, par côté et en points, commission égale à 5 % du spread d’entrée et glissement défavorable égal à 10 % du même spread. Si le spread initial est nul ou le résultat net visé non positif, refuser la mesure. Aucun financement modélisé sur cette courte durée intrajournalière. Les frais réels, la conversion et les tailles autorisées demeurent inconnus.
6. **Taille.** Une seule unité monétaire fictive de risque initial à l’invalidation, coûts inclus, soit une exposition par point de 1 divisée par la distance exécutable au stop augmentée de tous les frais et du glissement. La taille est continue et théorique. Aucun montant en euros ni aucune quantité IG n’en découlent.
7. **Sorties.** Dès la barre d’entrée, tester les seuils de protection et d’objectif sur le bon côté de cotation. En cas de saut défavorable à l’ouverture, sortir au prix d’ouverture. Un saut favorable n’améliore pas la limite. Si les deux seuils sont touchés dans une minute sans ordre connu, compter une ambiguïté et retenir le stop. À défaut, liquider à la clôture de la quinzième M1, entrée comprise, ou de la dernière minute du jour de Paris si elle survient avant. En cas de rupture ou de fin d’archive avant la sortie, censurer la position sans inventer de prix de liquidation ni compter un gain nul.
8. **Mesures.** Par EPIC et résolution, présenter les épisodes, non-entrées par cause, entrées sans sortie observable, sorties et ambiguïtés. Espérance empirique nette par opération clôturée et moyenne par journée de Paris couverte par au moins une évaluation prête, journées sans entrée comprises. Exclure du calcul par journée les séances avec une position censurée et en donner le nombre. Perte cumulée maximale depuis un sommet de la série des résultats nets réalisés, départ à zéro, hors censures. Données sélectionnées, courtes, dépendantes et sans test hors échantillon. Conclusions sur la rentabilité ou sur une meilleure résolution exclues. Réutiliser la commande sur une fenêtre ultérieure pour une observation prospective à règles constantes, en simulation locale uniquement.

## Résultats sur les archives locales

### Contrôles en deux temps

| Contrôle | Constat archivé | Rejeu et limite de preuve |
|---|---|---|
| France 40, 22 h 52 min 03 s à Paris | Vente sur repli et tendance, classement 72,06, surveillance | ATR 14 M1 recalculé **1,000857921909844290650837399**. Clôture BID 8 067,60. Depuis la borne basse de la zone à 8 067,499914, gain brut 1,901630 point. Au rachat, 4,00 points de spread constant et 0,00 point de commission aller-retour tracée donnent **−2,098370 points** avant glissement. Économiquement inéligible. |
| France 40, 22 h 53 min 04 s | Trois stratégies prêtes sans direction | Clôture BID 8 068,50. Pas de zone ni de cible à chiffrer. |
| US Tech 100 IEN du 17, 16 h 27 min 12 s à 20 h 45 à Paris | **0 candidat sur 262**, 262 coûts incomplets | La fixture antérieure donne **102 classements candidats, 160 en surveillance et 57 minutes candidates**. Elle fournit une fiche CFD et un taux de change fictifs. Aucun de ces compteurs ne désigne une transaction. |

Pour le France 40, la bougie ouverte à 22 h 51 se termine à 22 h 52 min 00 s. Le signal est daté de cette clôture. La réception BID est archivée à 22 h 52 min 00,073449 s et l’évaluation à 22 h 52 min 03,075683 s. Pour la bougie ouverte à 22 h 52, ces heures sont respectivement 22 h 53 min 00 s, 22 h 53 min 00,074413 s et 22 h 53 min 04,044012 s. L’heure de chaque tick de prix reste inconnue. Les deux tables utilisent des pseudonymes distincts. Le rejeu exige une seule série DEMO sur cette plage, puis vérifie la correspondance des niveaux et des décisions. Il ne prouve pas l’identité civile de leur propriétaire.

Sur les 262 signaux IEN, la devise USD est présente dans le journal. Le premier champ du contrat non démontré est le type IG (`product.instrument_type` nul). L’échéance est également absente. La trace ne permet pas de dire si la cause initiale était une valeur divergente, une réponse incomplète ou une perte pendant la projection. Une preuve de conversion effectivement utilisable manque. Rien ne permet d’attribuer l’absence de coût à un échec précis de la demande de paire. Les [deux contrôles complets](cases.json) conservent les observations séparées des hypothèses.

### Rapprochement des premiers passages actifs

| Référence du plan | Favori du soir | Plans distincts | Simulation démontrable | Blocage identifié | Preuve insuffisante | Réactivations ultérieures |
|---|---|---:|---:|---:|---:|---:|
| France 40 IMF | IMF | 12 | 0 | 9 | 3 | 70 |
| Allemagne 40 IFMM | Aucun identifié | 6 | 0 | 3 | 3 | 24 |
| Or Spot CEF | CEF | 21 | 0 | 18 | 3 | 193 |
| US Tech 100 IFD | IEN | 13 | 0 | 5 | 8 | 210 |
| Pétrole UEF | FWE3 | 4 | 0 | 4 | 0 | 142 |
| **Ensemble** | | **56** | **0** | **39** | **17** | **639** |

La requête indépendante de contrôle avec `LAG` par compte, marché et plan trouve `CONDITIONAL` juste avant chacune des 695 révisions actives. Les 639 retours peuvent être espacés de quelques fractions de seconde. Ils ne constituent pas autant d’occasions indépendantes. Les blocages et les preuves manquantes du tableau portent exclusivement sur la première activation de chaque plan.

- **22** cas avec une veille sans direction qualifiée (`WATCH_DIRECTION_UNKNOWN`), dont 11 sur l’or, 4 sur le France 40, 4 sur le Nasdaq IFD, 2 sur l’Allemagne et 1 sur le pétrole.
- **7** cas avec statut de marché `EDITS_ONLY` sur l’or.
- **7** cas avec risque événementiel non qualifié, 4 sur le France 40 et 3 sur le pétrole.
- **3** cas avec structure M5 insuffisante, un sur chacun des trois indices.
- **17** cas atteignent le contrôle du contrat. Les instantanés de version 1 ne prouvent ni le statut de favori exact à l’instant considéré, ni l’ensemble des conditions contractuelles et des coûts, ni le portefeuille de simulation associé. Les références IFD et UEF ne fournissent aucune preuve directe pour IEN et FWE3.

Le [détail anonymisé](activations.json) identifie les plans par numéro d’ordre local au rapport. Il conserve les heures, les deux cours, la référence et les états de contexte observés pour chaque entrée dans l’état actif. Les horodatages du journal sont vérifiés avec les heures de réception. Le contrôle `simulate_plan` lit les niveaux et l’ATR M5 de l’instantané, la dernière M1 déjà reçue dans la portée exacte du compte et la confirmation de déclenchement d’origine. La liste de contrats est laissée vide lorsque l’archive ne la contient pas. Arriver à ce contrôle signifie « preuve manquante », sans conclure que le contrat était réellement absent des favoris. Le contrôle positif synthétique évalue aussi la même fonction avec des conditions complètes et un portefeuille fictif.

Le décompte séparé des **639 retours** donne 493 blocages identifiables et 146 preuves historiques insuffisantes. Ces derniers comprennent une fois l’absence de M1 clôturée assez récente dans l’archive. Ces résultats ne sont pas ajoutés aux 56 premiers passages.

### Comparaison des durées et des sorties

**Aux 1 388 instants communs, les espérances nettes observées sont négatives sur les trois durées.** Pour chaque durée, on totalise les opérations clôturées des cinq séries puis on divise le résultat par leur nombre. Les montants sont des unités de risque initial standardisées. Les courbes par instrument restent indépendantes, sans compensation des pertes d’une série par les gains d’une autre.

| Périmètre | Unité | Épisodes | Sans entrée | Entrées | Sorties observées | Censures | Net / sortie |
|---|---|---:|---:|---:|---:|---:|---:|
| Clôtures communes | M1 | 1 219 | 1 203 | 16 | 16 | 0 | −0,4461 |
| Clôtures communes | M5 | 1 189 | 1 093 | 96 | 92 | 4 | −0,2498 |
| Clôtures communes | M15 | 1 092 | 888 | 204 | 197 | 7 | −0,1544 |
| Toutes les clôtures disponibles | M1 | 8 196 | 8 084 | 112 | 110 | 2 | −0,3923 |
| Toutes les clôtures disponibles | M5 | 4 898 | 4 437 | 461 | 449 | 12 | −0,1891 |
| Toutes les clôtures disponibles | M15 | 1 092 | 888 | 204 | 197 | 7 | −0,1544 |

Dans le périmètre complet, **aucune minute avec stop et limite touchés simultanément** n’a été observée sur les positions simulées. Les tests synthétiques couvrent cette ambiguïté à l’achat comme à la vente. En M1, 72 sorties sur 110 se font sur stop, 29 sur limite et 9 à la durée maximale. En M5, on compte respectivement 134, 25 et 290 sorties. En M15, 20, 1 et 176 sorties. La durée maximale fixée à 15 minutes pèse donc particulièrement sur les horizons longs. Changer sa valeur après lecture des résultats introduirait un biais.

Les causes de non-entrée diffèrent. En M1, les niveaux sont déjà touchés avant l’entrée dans 4 207 épisodes, la confirmation manque dans 2 842 et le cours sort de la zone à l’ouverture retenue dans 839. En M5 et M15, la première cause est l’absence de confirmation M1 à temps, respectivement 2 891 et 596 épisodes sans confirmation, auxquels s’ajoutent 220 et 50 confirmations trop tardives. Les autres motifs et chaque journée complète figurent dans [le relevé du rejeu](timeframes.json).

#### Couverture

| Référence | Couples BID / ASK | Tardifs | Incohérents | M1 retenues | Séries continues |
|---|---:|---:|---:|---:|---:|
| France 40 | 9 365 | 4 | 0 | 9 361 | 204 |
| Allemagne 40 | 9 566 | 4 | 2 | 9 560 | 60 |
| Or Spot | 9 312 | 4 | 0 | 9 308 | 25 |
| Nasdaq IFD | 9 731 | 4 | 1 | 9 726 | 26 |
| Pétrole UEF | 9 251 | 4 | 0 | 9 247 | 33 |
| **Total** | **47 225** | **20** | **3** | **47 202** | |

Le diagnostic précédent utilisait uniquement la clôture ASK. La modélisation des entrées exige aussi son ouverture. Trois ouvertures BID dépassent l’ASK correspondant, le 9 à 23 h UTC sur IFD et les 11 et 17 à 8 h UTC sur IFMM. Leur exclusion réinitialise la continuité et explique des décomptes de barres prêtes inférieurs à ceux du diagnostic. Le dénominateur est le nombre de paires archivées, pas le nombre de minutes où le marché aurait dû être ouvert.

**Aucune paire M1 IEN ou FWE3** dans cette fenêtre. Les résultats IFD et UEF ne qualifient donc ni les opérations, ni les frais, ni la conversion monétaire des deux favoris concernés. Le témoin historique M1 DEMO conserve 29 992 évaluations directionnelles du 8 au 17, 396 en surveillance, 29 596 sans transaction et aucune candidature. Ce total sur dix dates diffère du seul 17 décembre. Les entrées techniques expérimentales ne sont jamais réinjectées dans le classement du Scanner.

Les tableaux ci-dessous donnent le recul maximal de la courbe des résultats réalisés depuis un sommet. La colonne « Jours » compte les journées de Paris où au moins une évaluation était prête et où aucune entrée n’est censurée. Les opérations clôturées d’une journée partiellement censurée restent dans la mesure par sortie. Les données manquantes empêchent de connaître le recul réel complet.

#### Sur les seules clôtures communes aux trois résolutions

| Référence | Unité | Clôtures prêtes | ATR médian | Épisodes | Sans entrée | Sorties | Censures | Jours | Net / sortie | Net / jour | Recul maximal |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | M1 | 148 | 2,818 | 127 | 125 | 2 | 0 | 7 | -0,160 | -0,046 | 1,000 |
| France 40 | M5 | 148 | 7,312 | 124 | 115 | 9 | 0 | 7 | -0,566 | -0,727 | 5,091 |
| France 40 | M15 | 148 | 13,957 | 115 | 88 | 25 | 2 | 5 | -0,270 | -0,822 | 6,761 |
| Allemagne 40 | M1 | 227 | 9,923 | 201 | 199 | 2 | 0 | 7 | -1,000 | -0,286 | 2,000 |
| Allemagne 40 | M5 | 227 | 25,039 | 196 | 178 | 16 | 2 | 5 | -0,448 | -0,597 | 7,450 |
| Allemagne 40 | M15 | 227 | 42,946 | 181 | 151 | 29 | 1 | 6 | -0,103 | -0,085 | 5,350 |
| Nasdaq IFD | M1 | 384 | 14,387 | 342 | 337 | 5 | 0 | 7 | -0,392 | -0,280 | 4,000 |
| Nasdaq IFD | M5 | 384 | 33,798 | 319 | 289 | 30 | 0 | 7 | -0,158 | -0,677 | 7,153 |
| Nasdaq IFD | M15 | 384 | 67,872 | 299 | 237 | 61 | 1 | 6 | -0,155 | -1,579 | 9,472 |
| Or Spot | M1 | 317 | 2,014 | 282 | 278 | 4 | 0 | 7 | 0,035 | 0,020 | 1,113 |
| Or Spot | M5 | 317 | 4,832 | 277 | 259 | 18 | 0 | 7 | 0,092 | 0,236 | 2,083 |
| Or Spot | M15 | 317 | 8,875 | 246 | 201 | 44 | 1 | 6 | -0,105 | -0,934 | 6,209 |
| Pétrole UEF | M1 | 312 | 6,749 | 267 | 264 | 3 | 0 | 7 | -1,000 | -0,429 | 3,000 |
| Pétrole UEF | M5 | 312 | 15,686 | 273 | 252 | 19 | 2 | 5 | -0,402 | -1,025 | 8,780 |
| Pétrole UEF | M15 | 312 | 26,065 | 251 | 211 | 38 | 2 | 5 | -0,174 | -0,818 | 8,887 |

#### Sur toutes les clôtures disponibles de chaque résolution

| Référence | Unité | Clôtures prêtes | ATR médian | Épisodes | Sans entrée | Sorties | Censures | Jours | Net / sortie | Net / jour | Recul maximal |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | M1 | 7345 | 2,657 | 1426 | 1415 | 11 | 0 | 8 | -0,477 | -0,657 | 5,252 |
| France 40 | M5 | 980 | 7,187 | 731 | 663 | 66 | 2 | 5 | -0,271 | -2,589 | 18,852 |
| France 40 | M15 | 148 | 13,957 | 115 | 88 | 25 | 2 | 5 | -0,270 | -0,822 | 6,761 |
| Allemagne 40 | M1 | 8722 | 8,392 | 1675 | 1658 | 16 | 1 | 7 | -0,184 | -0,615 | 5,000 |
| Allemagne 40 | M5 | 1307 | 22,361 | 981 | 897 | 80 | 4 | 4 | -0,213 | -3,714 | 19,077 |
| Allemagne 40 | M15 | 227 | 42,946 | 181 | 151 | 29 | 1 | 6 | -0,103 | -0,085 | 5,350 |
| Nasdaq IFD | M1 | 9258 | 15,041 | 1776 | 1753 | 23 | 0 | 8 | 0,089 | 0,256 | 4,450 |
| Nasdaq IFD | M5 | 1558 | 36,013 | 1104 | 991 | 111 | 2 | 6 | -0,111 | -1,972 | 14,864 |
| Nasdaq IFD | M15 | 384 | 67,872 | 299 | 237 | 61 | 1 | 6 | -0,155 | -1,579 | 9,472 |
| Or Spot | M1 | 8803 | 2,115 | 1680 | 1647 | 32 | 1 | 7 | -0,506 | -1,416 | 17,148 |
| Or Spot | M5 | 1427 | 5,096 | 1054 | 954 | 98 | 2 | 5 | -0,096 | -0,048 | 13,773 |
| Or Spot | M15 | 317 | 8,875 | 246 | 201 | 44 | 1 | 6 | -0,105 | -0,934 | 6,209 |
| Pétrole UEF | M1 | 8621 | 6,062 | 1639 | 1611 | 28 | 0 | 8 | -0,744 | -2,602 | 20,819 |
| Pétrole UEF | M5 | 1394 | 14,492 | 1028 | 932 | 94 | 2 | 5 | -0,300 | -3,577 | 28,168 |
| Pétrole UEF | M15 | 312 | 26,065 | 251 | 211 | 38 | 2 | 5 | -0,174 | -0,818 | 8,887 |

### Interprétation et suite

Sur les mêmes 148 clôtures du France 40, les ATR médians passent de 2,818 points à 7,312 puis 13,957. La résolution change donc réellement la structure et les niveaux. Une hausse du nombre d’entrées simulées ne suffit pas à démontrer leur intérêt. Les tailles réelles, les coûts du contrat, le délai d’exécution et la profondeur du carnet ne sont pas reconstitués. L’ouverture de barre représente un prix hypothétique disponible à cet instant. Les hauts et bas d’une M1 non encore reçue à l’entrée ne servent jamais à supprimer rétroactivement une opération. Les barres manquantes bornent la couverture.

La conclusion pour les contrats réels reste **inconclusive**. La commande accepte des bornes de dates de Paris afin de rejouer une période ultérieure, collectée par l’application dans ses archives existantes. La collecte n’a pas été relancée, aucun abonnement et aucun réglage n’ont été changés. Vérifier la présence de paires exactes IEN et FWE3 avant de leur attribuer une étude de sorties. Conserver ces règles pour la prochaine période hors échantillon.

### Fichiers et vérification

Depuis la racine du dépôt, ces commandes PowerShell lisent SQLite en mode lecture seule. Les trois premières impriment les données anonymisées du rapport. Les redirections enregistrent uniquement les preuves du dossier de tâche. La comparaison complète a pris environ cinq minutes sur le poste de test.

```powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
$dossier = "docs/codex/tasks/2026-12-18_analyse-simulation"
.\.venv\Scripts\python.exe -B -m scripts.replay_analysis_cases | Set-Content -Encoding utf8 "$dossier/cases.json"
.\.venv\Scripts\python.exe -B -m scripts.replay_plan_activations | Set-Content -Encoding utf8 "$dossier/activations.json"
.\.venv\Scripts\python.exe -B -m scripts.replay_timeframes | Set-Content -Encoding utf8 "$dossier/timeframes.json"
.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/test_historical_timeframe_comparison.py tests/unit/test_replay_analysis_archives.py tests/unit/test_market_plan_journal.py tests/unit/test_market_plan_service.py tests/unit/test_market_plan_simulation.py --tb=short
.\.venv\Scripts\python.exe -B -m ruff check --no-cache scripts/replay_analysis_cases.py scripts/replay_plan_activations.py scripts/replay_timeframes.py src/trading_ig_assistant/services/historical_timeframe_comparison.py tests/unit/test_historical_timeframe_comparison.py tests/unit/test_replay_analysis_archives.py
```

Les trois commandes de rejeu ont terminé avec le code 0. Le moteur pur de comparaison se trouve dans `services/historical_timeframe_comparison.py`. Les tests spécifiques contrôlent notamment le sens des prix, le calcul indépendant des trois résolutions, les délais de réception, le traitement des trous, la taille et la perte en cas de saut, le double contact, les reprises de plans, le refus d’informations futures et l’intégrité des preuves anonymisées. Le contrôle positif synthétique produit un véritable brouillon local depuis les bougies, la structure, le retour sur le niveau et une offre fictive complète. Il ne valide pas les conditions historiques ou actuelles du courtier.

**Vérifications exécutées** — 64 tests passés avec les suites Plans et simulation, dont 15 consacrés au rejeu. Ruff ne signale aucune anomalie dans les six fichiers Python ajoutés. Aucun accès IG ou IA, aucune écriture dans les bases de l’application.

## Collecte prospective distincte pour IEN et FWE3

Le rejeu du 8 au 17 décembre inclus confirme **zéro minute PRICE archivée** pour ces deux contrats. Le résultat historique reste **inconclusif**. Le fichier [price.json](price.json) sépare le constat sur l’archive et le contrôle de fonctionnement sur données synthétiques.

Au prochain démarrage par l’utilisateur, le contrôleur du flux enregistre en DEMO uniquement les paires déjà reçues pour les favoris `IX.D.NASDAQ.IEN.IP` et `EN.D.CL.FWE3.IP`. Aucun abonnement ni appel supplémentaire. La session, le compte, la génération, l’EPIC et la devise doivent correspondre à la cotation en mémoire, avec un statut négociable. Le runtime exclut les instantanés, les retards déclarés, les champs partiels, les paires inversées et les horodatages absents, futurs ou trop anciens. L’absence de marqueur de retard ne certifie pas un flux temps réel. Cette série locale décrit les ticks observés, sans garantie d’exhaustivité, de tarification ou de possibilité d’exécution.

- La première minute de chaque série est écartée. Une paire valide de la minute immédiatement suivante confirme la clôture. L’heure de réception de cette paire devient la première date de disponibilité de la bougie. Le dernier intervalle en cours reste exclu. Les minutes manquantes ne sont jamais remplies.
- Une interruption du flux, un changement de compte, de session, de devise ou d’échéance, le retrait du favori ou un trou arrêtent la continuité. La collecte conserve les quatre prix BID et ASK, les dates du premier et dernier tick, leur nombre, la devise et l’échéance connue. Chaque observation est isolée par compte pseudonymisé et série locale.
- L’écriture asynchrone utilise le journal existant et l’événement `demo_price_m1`. Aucune minute PRICE n’entre dans les séries CHART de `market_candles`. Aucun amorçage de la voie d’exécution, aucune modification des profils, des permissions ou des seuils. Les plans affichés en session continuent d’utiliser les données de leur session.
- Le script ci-dessous lit uniquement les événements PRICE en mode SQLite lecture seule. La date de fin est exclusive, en heure de Paris. Les résultats restent séparés par compte, série, EPIC, devise et échéance. La simulation utilise les mêmes règles et hypothèses de risque normalisé que l’étude précédente. L’ouverture hypothétique correspond à la première paire observée de la minute retenue. Un maximum ou un minimum peut manquer si le flux n’a pas retransmis tous les ticks. Les résultats ne doivent pas être fusionnés avec les bougies CHART.

### Preuve reproductible hors ligne

Sur flux fictif, le test traverse les signaux Qt du contrôleur, le runtime, la file d’écriture, une base SQLite temporaire puis le rejeu en lecture seule. Quatre minutes reçues par favori produisent deux minutes fermées par contrat, soit **4 minutes et 10 paires**. L’échéance du pétrole est `JAN-27` et sa devise EUR, celle de l’IEN est USD. La référence IFD reçue en parallèle n’entre pas dans le résultat. La table CHART reste vide. La même vérification couvre le refus en LIVE, les cotations non suivies, les messages partiels ou retardés, les changements de série et le rejet d’un événement étranger par la file.

Un deuxième contrôle injecte 392 paires synthétiques sur IEN, à raison d’une observation par minute. Les 390 minutes retenues donnent respectivement 367, 54 et 2 observations prêtes en M1, M5 et M15 dont deux clôtures communes. Les ATR médians distincts valent 1,738, 8,813 et 21,848. Les 50, 45 et 2 épisodes demeurent sans entrée. Ce contrôle vérifie la chaîne de calcul et n’établit aucune performance.

```powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -B -m scripts.replay_price_minutes --from-paris 2026-12-08 --until-paris 2026-12-18
.\.venv\Scripts\python.exe -B -m pytest -q -s tests/unit/test_demo_price_minute_archive.py -k long_price_run
.\.venv\Scripts\python.exe -B -m pytest -q --tb=short tests/unit/test_demo_price_minute_archive.py tests/unit/test_gui_v2_selected_market_stream.py tests/unit/test_qt_technical_journal.py tests/unit/test_workspace_cfd_price_scope.py tests/unit/test_cfd_catalogue_evidence.py tests/unit/test_historical_timeframe_comparison.py tests/unit/test_replay_analysis_archives.py tests/unit/test_market_plan_journal.py tests/unit/test_market_plan_service.py tests/unit/test_market_plan_simulation.py
.\.venv\Scripts\python.exe -B -m ruff check --no-cache src/trading_ig_assistant/app/qt_technical_journal.py src/trading_ig_assistant/app/qt_market_stream_controller.py src/trading_ig_assistant/services/price_minute_archive.py scripts/replay_price_minutes.py src/trading_ig_assistant/ui/shell/main_window_v2.py tests/unit/test_demo_price_minute_archive.py scripts/replay_analysis_cases.py scripts/replay_plan_activations.py scripts/replay_timeframes.py src/trading_ig_assistant/services/historical_timeframe_comparison.py tests/unit/test_historical_timeframe_comparison.py tests/unit/test_replay_analysis_archives.py
```

La vérification élargie a réussi avec **172 tests**, dont six pour la collecte et son rejeu. Ruff ne signale aucune anomalie dans les fichiers contrôlés. L’application du client n’a pas été relancée. L’écriture de nouvelles minutes sur flux réel reste donc à observer lors d’une prochaine session DEMO.
