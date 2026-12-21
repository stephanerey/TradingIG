# TradingIG · Premier bilan sur flux DÉMO du 21 décembre 2026

**Arrêté au lundi 21 décembre à 14 h 06, heure de Paris.** La simulation Intraday 1.1 a pris et clôturé cinq positions théoriques selon l’hypothèse D. Quatre ont été gagnantes à l’échéance de trois heures. La dernière, une vente sur l’or, a touché le stop après 14 minutes. Bilan de D après spread **+1,432 R**. Aucune de ces positions n’a pu être dimensionnée en euros avec les justificatifs disponibles.

La fenêtre du 19 décembre à 00 h 00 au 21 décembre à 14 h 06 exclu couvre **62 h 06**, dont le week-end. La première minute exploitable a été reçue le lundi à 00 h 02. La dernière a été reçue à 14 h 05. L’échantillon ne couvre qu’une partie du lundi, sur deux marchés ayant produit des candidats. **Aucune séance complète attestée sur les 20 prévues.** On ne peut pas départager les stratégies sur cette durée.

Ce rapport est autonome. Il distingue le programme qui observe les cours de celui qui peut transmettre des ordres. La branche GitHub reçoit uniquement ce rapport. Le code Intraday 1.1 examiné est celui du poste de travail et n’est pas contenu dans le commit précédent `0e4ce6f`. Les identifiants de compte, clés, prompts, journaux bruts et bases privées sont exclus.

## 1. Que s’est-il réellement passé ?

| Circuit | Activité entre les deux bornes | Résultat |
|---|---|---|
| Moteur connecté DÉMO, confirmation M1 | 3 266 décisions, toutes en mode `READ_ONLY` | 0 transmission, 0 confirmation d’ordre dans les journaux locaux |
| Simulation Intraday D, signal M5 et tendance M15 | 34 candidats, 29 fois le contrat déjà occupé | 5 entrées, 5 sorties, 0 ouverte à la coupure |
| Témoin B, même plafond de 180 minutes | 34 candidats, 27 fois le contrat occupé | 7 entrées, 7 sorties, 0 ouverte à la coupure |
| D assisté par GPT | 40 avis reçus sur les quatre contrats, 0 qualifié | 34 décisions et 5 sorties identiques à D |
| Simulation en euros | 34 contrôles par variante D, B et D assisté | 0 ticket admissible, 102 états `missing`, 0 refus attribuable au courtier |
| Ancien module Plans de marché | 1 356 évaluations distinctes des parcours ci-dessus | 0 brouillon de ticket |

Les cinq positions D ne sont donc pas cinq ordres manqués sur IG. L’étude locale ne dispose d’aucun chemin de transmission. Sur le circuit connecté, le mode enregistré détermine que les signaux retenus restent affichés. L’analyse n’établit pas l’origine du réglage de lecture seule. Elle n’interroge ni le compte IG ni les éventuelles opérations réalisées en dehors du logiciel.

## 2. Durée, risque théorique et réentrées

**Protocole figé.** La dernière M5 clôturée sur le contrat exact fixe le sens et la zone. Il faut 24 M15 complètes et consécutives, avec une EMA 9 et une EMA 21 ainsi qu’une pente sur trois bougies compatibles avec le sens. L’attente M1 doit se terminer sans toucher les niveaux d’invalidation ou de cible du signal. Une fois la décision calculée, le premier prix valide postérieur est contrôlé une seule fois. Le BID doit rester dans la zone, le spread être positif et au plus égal au demi-ATR M5. Les deux géométries doivent couvrir le risque par leur gain potentiel.

D place le stop à 1,5 ATR 14 M15 et la cible à 3 ATR 14 M15 du centre de la zone. B utilise l’ATR 14 M5. Le centre est translaté du spread pour une vente. Les achats entrent à l’ASK et sortent au BID, les ventes entrent au BID et sortent à l’ASK. Le plafond est de 180 minutes. Les conventions de Paris fixent la dernière heure d’entrée à 20 h exclues et la coupure à 21 h. Après une sortie, il faut une nouvelle clôture M5 postérieure à la libération du contrat.

**Unité.** 1 R est la distance au stop initial depuis le prix simulé d’entrée. Le résultat vaut le mouvement signé entre les prix exécutables simulés divisé par cette distance. Le spread figure une fois dans les prix. Les sommes de R ne sont ni des euros ni des rendements de compte. Elles omettent les frais non documentés, la conversion, les contraintes de taille et les conditions réelles d’exécution. Les limites franchies sont plafonnées à la cible. Un saut au-delà du stop peut faire perdre plus de 1 R.

| Parcours | Entrées | Gains / pertes | Limites / stops / échéances | Durée médiane | 30 à 180 min | R total | R moyen |
|---|---:|---:|---:|---:|---:|---:|---:|
| D indépendant | 5 | 4 / 1 | 0 / 1 / 4 | 180 min | 4 / 5 | +1,432 | +0,286 |
| B indépendant | 7 | 4 / 3 | 3 / 3 / 1 | 66 min | 6 / 7 | +2,485 | +0,355 |
| D synchronisé | 5 | 4 / 1 | 0 / 1 / 4 | 180 min | 4 / 5 | +1,432 | +0,286 |
| B synchronisé | 5 | 3 / 2 | 2 / 2 / 1 | 142 min | 4 / 5 | +1,814 | +0,363 |

Durées en minutes révolues. Toutes les issues de ces parcours sur cotations sont connues. Les contrôles synchronisés exigent que B et D aient tous deux libéré le même contrat avant de le reprendre. Les lignes ne doivent pas être additionnées entre variantes.

| Marché | B indépendant | D indépendant | B synchronisé | D synchronisé |
|---|---:|---:|---:|---:|
| Or Spot | +2,676 R sur 5 | +0,891 R sur 3 | +2,004 R sur 3 | +0,891 R sur 3 |
| US Tech 100 | −0,191 R sur 2 | +0,541 R sur 2 | −0,191 R sur 2 | +0,541 R sur 2 |
| France 40 et pétrole | aucune entrée | aucune entrée | aucune entrée | aucune entrée |

### Ce qui explique l’écart entre B et D

- B devance D de **1,053 R** en indépendant. Sur les quatre entrées strictement communes à ces parcours, B obtient +0,357 R et D +0,536 R. Les trois autres entrées B apportent +2,128 R et la seule autre entrée D +0,896 R.
- À cinq départs imposés identiques, l’écart tombe à **0,382 R** en faveur de B. Ainsi une part importante de l’écart observé dépend des créneaux de réentrée. Le résultat sur l’or et celui sur le Nasdaq vont en sens opposés.
- Le spread initial médian représente **7,65 % du risque D** et **14,65 % du risque B** en indépendant. C’est une mesure de la sensibilité de la géométrie au spread, déjà inclus dans les résultats. Elle ne s’ajoute pas aux pertes.
- Quatre gagnants de D ont atteint le plafond horaire sans atteindre la cible. Le seul stop a ramené le cumul des sorties de +2,463 à +1,432 R. L’échantillon ne justifie ni un changement de cible ni une hausse du risque.

### Cinq positions D suivies sur les cotations reçues

Toutes les heures des tableaux sont celles du 21 décembre à Paris, à la seconde affichée. Les prix et les R sont arrondis après calcul. « Min / max » mesure les excursions du résultat latent en R sur les cours de liquidation observés entre entrée et sortie, prix d’entrée simultané inclus.

| Marché | Sens | Entrée → sortie | Entrée | Stop | Limite | Sortie | Motif | R | Min / max en R |
|---|---|---|---:|---:|---:|---:|---|---:|---:|
| US Tech 100 | Achat | 06:41:00 → 09:41:01 | 27 967,50 | 27 889,52 | 28 113,86 | 28 002,50 | 180 min | +0,449 | −0,180 / +0,881 |
| Or Spot | Vente | 07:31:00 → 10:31:01 | 3 658,21 | 3 669,98 | 3 637,13 | 3 646,14 | 180 min | +1,025 | −0,054 / +1,508 |
| US Tech 100 | Achat | 09:51:00 → 12:51:00 | 28 005,20 | 27 940,36 | 28 124,98 | 28 011,20 | 180 min | +0,093 | −0,591 / +0,717 |
| Or Spot | Vente | 10:36:00 → 13:36:00 | 3 646,07 | 3 656,33 | 3 628,92 | 3 636,88 | 180 min | +0,896 | −0,563 / +0,952 |
| Or Spot | Vente | 13:46:00 → 14:00:03 | 3 635,19 | 3 644,24 | 3 619,88 | 3 644,52 | Stop dépassé | −1,031 | −1,031 / +0,117 |

La dernière vente a eu une excursion favorable maximale de +0,117 R. Son prix de rachat observé a dépassé le stop d’environ 0,28 point. La liquidation en moins de 30 minutes est conforme au protocole. Les quatre sorties à échéance se produisent sur le premier prix admissible après le plafond.

### Sept positions B indépendantes

| Marché | Sens | Entrée → sortie | Entrée | Stop | Limite | Sortie | Motif | R |
|---|---|---|---:|---:|---:|---:|---|---:|
| US Tech 100 | Achat | 06:41:00 → 09:41:01 | 27 967,50 | 27 926,73 | 28 039,43 | 28 002,50 | 180 min | +0,859 |
| Or Spot | Vente | 07:31:00 → 08:15:18 | 3 658,21 | 3 664,35 | 3 648,39 | 3 648,39 | Limite | +1,600 |
| Or Spot | Vente | 08:36:00 → 09:25:03 | 3 652,94 | 3 658,69 | 3 643,44 | 3 643,44 | Limite | +1,651 |
| Or Spot | Vente | 09:31:00 → 10:41:13 | 3 643,58 | 3 650,06 | 3 634,26 | 3 650,06 | Stop dépassé | −1,001 |
| US Tech 100 | Achat | 09:51:00 → 12:13:20 | 28 005,20 | 27 969,74 | 28 066,21 | 27 968,00 | Stop dépassé | −1,049 |
| Or Spot | Vente | 12:26:00 → 13:32:04 | 3 644,63 | 3 649,92 | 3 636,82 | 3 636,82 | Limite | +1,478 |
| Or Spot | Vente | 13:46:00 → 14:00:01 | 3 635,19 | 3 640,54 | 3 627,27 | 3 640,82 | Stop dépassé | −1,051 |

En synchronisé, B remplace les trois ventes indépendantes de 08 h 36, 09 h 31 et 12 h 26 par celle de 10 h 36 à 3 646,07, stop 3 652,25, limite 3 637,07, sortie à la limite à 13 h 32 pour +1,456 R. Les quatre autres entrées sont inchangées.

## 3. Pourquoi si peu de marchés ont produit des entrées ?

| Contrat exact | M1 reçues | M1 avec au moins 24 M15 | Contrôles M5 | Profondeur insuffisante | Prix examinés | BID hors zone | Candidats | Entrées D |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 · `IX.D.CAC.IMF.IP` | 757 | 6 | 159 | 158 | 1 | 1 | 0 | 0 |
| Or Spot · `CS.D.CFEGOLD.CEF.IP` | 844 | 471 | 168 | 74 | 77 | 62 | 15 | 3 |
| US Tech 100 · `IX.D.NASDAQ.IEN.IP` | 844 | 471 | 168 | 74 | 67 | 48 | 19 | 2 |
| Pétrole US · `EN.D.CL.FWE3.IP` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **Total** | **2 445** | **948** | **495** | **306** | **145** | **111** | **34** | **5** |

Sur les 495 contrôles, 306 manquent de profondeur. Parmi les 189 restants, 15 ne donnent aucun signal directionnel, 13 vont contre M15, 12 n’ont pas de direction M15 confirmée et 4 touchent une borne pendant la minute d’attente. Il reste 145 dossiers prêts à examiner un prix. Ils comprennent 141 suivis de tendance et quatre replis.

**Le premier prix est le principal filtre une fois les données prêtes.** Sur 145 prix examinés, 111 sont hors zone (76,6 %). Le logiciel abandonne alors le signal, même si le cours revient ensuite dans la zone. La médiane entre disponibilité des contrôles et fin de calcul est de 30 ms, puis de 327 ms jusqu’à la réception du prix retenu. La minute d’attente précède ces deux délais. Aucun rejet supplémentaire n’est journalisé pour spread seul à cette étape. Les contrôles sont séquentiels, donc un rejet pour zone ne prouve pas que le spread aurait été admissible.

**France 40.** Sur les 843 emplacements entre la première et la dernière M1, 86 minutes sont absentes, réparties en 52 lacunes internes. La plus longue dure 11 minutes, de 05 h 03 à 05 h 13 incluses. La dernière minute manquante est celle de 07 h 53. Il reste 371 minutes continues dès 07 h 54. Les 24 M15 alignées de 08 h à 14 h deviennent enfin disponibles. Pour le signal d’achat de 14 h 00, la zone était de 8 221,675 à 8 222,525. À 14 h 01 min 00,530 s, le BID de 8 223,60 était déjà au-dessus. Aucune autre entrée possible avant la coupure de l’analyse. Les lacunes sont aussi présentes dans l’archive source. Sans calendrier de séance attesté, une fermeture, l’absence de variation et un défaut de collecte ne peuvent être départagés.

**Pétrole.** La dernière minute PRICE du contrat JAN-27 a été reçue vendredi 18 à 20 h 30 min 00,193 s. Son statut enregistré passe de `TRADEABLE` à `UNIVERSE` à 20 h 30 min 00,739 s. Sur la fenêtre prospective, les 584 horodatages du Scanner et 110 révisions de Plans relevés sur cet instrument indiquent `UNIVERSE`. Le collecteur PRICE réinitialise la série si le statut diffère de `TRADEABLE`. La vue filtre aussi les cotations sous ce statut. Le Scanner peut donc conserver des prix alors qu’Intraday n’a aucune minute admissible. L’archive ne suffit pas à démontrer l’expiration du contrat. Les 845 minutes du contrat de référence `CC.D.CL.UEF.IP` ont été exclues, car il s’agit d’un autre instrument.

**Or et US Tech 100.** Chaque contrat a fourni 844 minutes continues. Les premières 24 M15 sont atteintes à 06 h 15. La profondeur atteint 55 M15 à la coupure. Chacun apporte 381 fenêtres observables de 90 minutes et 291 de 180 minutes. Les fenêtres sont chevauchantes. Elles ne constituent pas autant d’essais indépendants. Les 55 interruptions du journal comprennent les 52 lacunes internes françaises et trois reprises de série après le week-end.

## 4. Le rejeu par bougies et le flux observé conduisent à des entrées différentes

Deux contrôles répondent à des questions distinctes.

1. **Rejouer les événements réellement reçus** redonne exactement les écritures des journaux, sans divergence. Les cinq entrées de D et leurs cinq sorties sont reproductibles.
2. **Remplacer les cotations reçues par les ouvertures M1 reconstituées** conserve les mêmes 145 signaux prêts, mêmes sens, stratégies, zones, ATR et bornes. Le prix reconstitué arrive en médiane 59,365 secondes après le prix retenu en flux. Ce décalage modifie les entrées.

| Résultat au même EPIC et à la même clôture M5 | Nombre |
|---|---:|
| Admis par les deux méthodes, avant occupation | 11 |
| Admis seulement avec le premier prix observé | 23 |
| Admis seulement avec l’ouverture M1 différée | 20 |
| Hors zone dans les deux méthodes | 91 |
| Total | 145 |

Sur 34 candidats du flux et 31 de la reconstruction, 11 coïncident (5 or, 6 US Tech 100). **Aucune des cinq entrées D du flux n’est une entrée D du parcours reconstruit au même instant de signal.** Quatre sortent de la zone à l’ouverture différée. La cinquième reste dans la zone mais le contrat est occupé dans l’autre parcours.

Exemple du premier achat US Tech 100, signal de 06 h 40. La zone vaut 27 961,796 à 27 966,804. Le BID de 27 965,00 observé à 06 h 41 permet l’entrée à l’ASK de 27 967,50. L’ouverture BID reconstituée à 06 h 42 vaut 27 961,60 et échoue au contrôle. La zone se teste sur le BID même quand le prix d’achat est l’ASK.

Sur la même tranche partielle, le rejeu par ouvertures M1 donne D à +1,987 R sur quatre sorties connues et deux censurées par la fin d’archive, B à +3,681 R sur six sorties connues et une censurée. Ce calcul est un contrôle de sensibilité à la source du prix. Pour évaluer le fonctionnement en temps réel, utiliser le journal des événements reçus et conserver les résultats par bougies séparément.

## 5. IA, couverture et quota

**Les requêtes ont abouti. Aucun avis n’a rempli les conditions d’utilisation.** La veille a enregistré 12 523 lectures de sources, dont 7 892 disponibles, 1 957 partielles et 2 674 indisponibles. Ce sont des lectures répétées, sans équivalence avec un nombre d’actualités distinctes ni d’appels au modèle.

- 10 cycles automatiques Plans, 20 requêtes distinctes au modèle `gpt-6.3-astra`, 20 réponses reçues. Les 60 événements d’activité représentent les étapes de ces requêtes. Les recherches web durent en moyenne 20,61 s et les synthèses 32,70 s. Dix recherches ont été validées. Sept synthèses sont valides et trois partielles avec le motif `US_CRUDE_SCENARIO_INVALID`.
- Débuts des cinq cycles du dimanche en heure de Paris, à la minute près — 18 h 00, 19 h 15, 21 h 40, 22 h 19 et 23 h 33. Les cinq cycles du lundi démarrent à 01 h 00, 01 h 15, 01 h 31, 01 h 47 et 02 h 03. Le jour budgétaire de cette version est en UTC.
- Les 40 avis associés aux quatre contrats sont retrouvés dans le journal Intraday avec leurs échéances initiales. Statuts à réception — 25 de force insuffisante, 8 sans avantage directionnel, 5 sans citation requise, 1 non confirmé et 1 non vérifié. Les sept hypothèses conservées dans le circuit Plans ont une autre fonction que les avis directionnels qualifiés.
- L’indication `QUOTA` apparaît le lundi à 02 h 03 min 42 s, après la dixième réservation de la journée UTC. Elle décrit la disponibilité du budget automatique local. Les données ne prouvent ni un refus du fournisseur ni la valeur exacte du plafond configuré à chaque instant.
- La dernière réponse est reçue à 02 h 04 min 34 s. Le dernier avis US Tech 100 expire à 02 h 15 min 01 s. Le premier candidat à 06 h 41 survient environ 4 h 26 après cette expiration. Les 34 candidats portent tous l’indication `QUOTA`.
- Sur les 2 445 observations contrat-minute, 2 264 portent un avis expiré, 180 un avis encore dans le délai mais non qualifié, et une un contrôle en attente. Les 180 se situent toutes pendant la constitution de l’historique. Sur les 948 observations disposant de 24 M15, 947 portent `QUOTA` et une un contrôle en attente. Le quota et la qualité d’un avis sont deux dimensions indépendantes.

**Apport IA non mesurable.** Les 34 décisions de D assisté, les cinq sorties et les 34 contrôles en euros coïncident avec D. Aucun report par l’IA, aucun écart d’occupation ultérieur attribuable à GPT. L’absence de différence ici ne teste pas l’intérêt d’une opposition fraîche et documentée. Les cinq protections calendaires ajoutées pendant la fenêtre concernent janvier 2027. Aucun candidat Intraday n’a été rejeté par une protection événementielle.

## 6. Pourquoi le contrôle financier ne donne aucun ticket

Le parcours financier contrôle ses propres places et son propre portefeuille. D théorique pouvait déjà être occupé alors que la vérification en euros restait possible. Pour D, **34 contrôles sur 34** se sont arrêtés sur des justificatifs incomplets, 19 sur US Tech 100 et 15 sur l’or. Les mêmes absences se retrouvent en B et en D assisté. Aucune place financière n’a été réservée.

| Contrôle | Constat |
|---|---|
| Quantité | Le minimum et la valeur du point apparaissent dans la projection. Le pas de quantité manque. |
| Niveaux autorisés | Les distances minimale et maximale ne sont pas attestées. |
| Coût et risque | La commission n’est pas attestée et le budget fixe en euros n’est pas fourni. Une valeur absente ne vaut pas zéro. |
| Contrat | La projection ne conserve pas d’horodatage de contrat exploitable dans les observations examinées. |
| Portefeuille | La marge, le bilan du jour et les expositions complètes ne sont pas démontrés. |

Les 34 premiers prix arrivent moins de 30 secondes après le contexte pris en compte. Le problème financier ne s’explique donc pas simplement par une attente de prix. La projection locale lit les données disponibles mais ne fournit pas, à elle seule, tous les champs exigés par le calculateur. Un délai supplémentaire de collecte ne peut pas renseigner des champs sans source. Le résultat ne signifie ni « taille minimale trop élevée » ni « rejeté par IG ». Aucun gain ou montant de perte réalisable en euros ne peut être extrapolé des R.

## 7. Le Scanner et les ordres DÉMO suivent un autre parcours

Les 3 266 décisions `demo_decision_v1` correspondent au profil `demo-m1-bid:1`. Toutes portent le mode `READ_ONLY`. Dans ce mode, une décision positive devient `DISPLAY_ONLY`. Le moteur n’obtient ni `PREVIEW` ni `DEMO_ELIGIBLE`. Aucun événement local d’envoi ou de confirmation n’est relevé, y compris pendant la préparation depuis le vendredi à 18 h 32, heure de Paris. Aucun PnL d’ordre ne peut être attribué à cette période.

| Marché | Décisions | Affichages achat / vente | Clôtures distinctes affichées | Attente données | Sans signal | Bloquées | Attente confirmation | Conflit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | 808 | 261 / 92 | 352 | 265 | 71 | 85 | 34 | 0 |
| US Tech 100 | 906 | 381 / 291 | 665 | 26 | 109 | 42 | 57 | 0 |
| Or Spot | 937 | 263 / 418 | 674 | 23 | 100 | 72 | 61 | 0 |
| Pétrole | 615 | 68 / 48 | 116 | 449 | 27 | 11 | 11 | 1 |
| Total | 3 266 | 973 / 849 | 1 807 | 763 | 307 | 210 | 163 | 1 |

La colonne des clôtures distinctes déduplique les 1 822 affichages par instrument et heure de clôture M1. Elle n’est pas à ajouter au nombre d’événements. Sur les 210 blocages, 199 bougies trop anciennes et 10 cotations périmées ou absentes succèdent à un affichage du même instrument et de la même clôture. Seule une conversion de devises périmée sur le Nasdaq n’a pas d’affichage préalable correspondant. On ne peut pas compter 210 occasions perdues.

Le Scanner général a évalué 14 177 lignes de stratégie sur sept contrats et en a ignoré 2 356. Il a produit 387 lignes `candidate`, correspondant à 193 couples distincts contrat et clôture M1, dont 182 US Tech 100 et 11 France 40. Ces 193 couples ont tous été affichés au moins une fois. Le Scanner compte les stratégies individuellement. Les 34 candidats du moteur de tendance M5 proviennent d’un autre calcul.

L’ancien module Plans a enregistré 1 356 évaluations sans brouillon, réparties entre direction inconnue (977), référence non suivie (193), coûts inconnus (169) et marché non négociable (17). Ses 534 fins d’hypothèse ne représentent aucune liquidation de position.

## 8. Priorités proposées pour la revue avec ChatGPT

1. **Rendre la simulation en euros vérifiable de bout en bout.** Identifier pour chaque champ financier sa source, l’instant d’observation et sa validité. Montrer les pièces manquantes avant le premier signal. Valider sur des instantanés complets puis mesurer les tailles rejetées et les expositions. Aucune hypothèse de commission nulle.
2. **Faire coïncider les analyses IA et les périodes où des signaux sont possibles.** Mesurer séparément la disponibilité des 24 M15, la couverture directionnelle qualifiée et le budget consommé. Examiner pourquoi les 40 avis ont été déclassés avant de changer la fréquence ou le budget. Préserver les avis d’origine et leur durée.
3. **Vérifier la continuité et la négociabilité.** Pour le pétrole, établir l’échéance et le contrat exact disponible en DÉMO. Pour France 40, distinguer les absences de transactions, les pauses autorisées et les pertes d’abonnement. Ne jamais recoller des historiques de contrats différents.
4. **Garder les cotations reçues comme référence de l’essai.** Évaluer les réentrées séparément des résultats à départ identique. Pour examiner les 111 passages hors zone, mesurer la trajectoire après le refus en observation séparée, sans modifier rétroactivement les décisions.
5. **Conserver le protocole de durée.** Revoir D et B après 20 séances complètes attestées, avec les issues inconnues et les frais observables. Le classement du lundi est trop fragile pour changer les paramètres. Aucun basculement automatique vers IG.

## 9. Périmètre de vérification

- Bornes exactes de l’analyse en UTC — `[2026-12-18T23:00:00Z, 2026-12-21T13:06:00Z[`. Les horodatages du corps du rapport sont en Europe/Paris, UTC+1. Aucun résultat postérieur à la borne n’a complété une position.
- Bases ouvertes en lecture seule. La session enregistrée dès le 18 à 18 h 44 min 37 s à Paris fournit 6 319 événements de préparation. Le rejeu par ordre de réception utilise ces lignes puis les 305 067 événements de la fenêtre, soit 311 386 entrées de journal. Comparaison des écritures restituées avec les tables locales, y compris la préparation — 21 304 lignes théoriques et 102 monétaires, **zéro différence**.
- Rapprochement des 2 445 paires M1 BID/ASK avec les archives CHART et PRICE correspondantes, même contrat et même disponibilité. Recalcul séparé des prix de liquidation sur les cotations journalisées, du franchissement et du R de chacune des 27 sorties, soit B, D, B synchronisé, D synchronisé et D assisté. Les 27 concordent. Les variantes partagent des signaux et ne constituent pas 27 observations indépendantes. Le journal conserve les prix utiles à la décision et au suivi. Il ne garantit pas de retrouver chaque variation du marché en dehors des positions.
- Les 71 empreintes locales du manifeste 1.1 concordent avec les fichiers présents. Le ZIP 1.0 et les 145 fichiers de référence restent identiques. Les valeurs sont calculées avant arrondi. Aucun accès réseau à IG ou au fournisseur d’IA n’a été nécessaire à l’audit. Aucune préférence, protection ou stratégie modifiée.

### Repères pour relire l’implémentation locale

Chemins relatifs à `src/trading_ig_assistant/`. Les numéros de ligne désignent les fichiers de travail du 21 décembre. Les empreintes sont les 16 premiers caractères des SHA-256 locaux.

| Sujet | Source locale | Empreinte courte |
|---|---|---|
| Signal, tendance, attente et validation | `services/intraday_signal.py` lignes 118 et 195 | `2436dc7959c99367` |
| Horloge, interruptions, premier prix, arbitrage et réservations | `services/intraday_engine.py` lignes 134, 226, 306, 364 et 429 | `4ef3a3768e419822` |
| Rejeu ordonné et journaux distincts | `app/intraday_journal.py` lignes 162 et 202 | `46b9c66a04421299` |
| Justificatifs effectivement disponibles | `app/projections/intraday_money.py` lignes 29 à 91 | `7ba90fd971b5d99a` |
| Contrôle en euros | `services/intraday_money.py` lignes 113 et 147 | `b1b8de3d54c9ea3f` |
| Qualification temporelle et directionnelle de l’avis | `services/intraday_context.py` lignes 34 à 117 | `41111e358ba939ff` |

Autres repères — `app/qt_market_stream_controller.py` ligne 560 pour la collecte PRICE, `ui/shell/intraday_binding.py` lignes 150 à 244 pour les observations, `services/demo_decision.py` lignes 94 à 109 pour la lecture seule, `services/market_plan_advice.py` lignes 108 à 179 pour la qualification initiale et `services/market_news_automation.py` lignes 179 à 194 pour le budget journalier. Le rejeu sur M1 se trouve dans `scripts/replay_intraday_11.py`.

## Annexe · Les 34 candidats du flux avant occupation

L’annexe est destinée à la vérification des réentrées. Horaires de Paris, journée du 21 décembre. Chaque candidat concerne le même contrat pour B, D et le contrôle synchronisé. « Entrée » désigne uniquement une ouverture théorique. « Occupé » en synchronisé signifie qu’au moins l’une des deux places reste réservée. Les prix de l’annexe sont ceux de la première paire validée. Les 34 contrôles en euros ont échoué faute de justificatifs.

| Clôture M5 | Prix reçu | Marché | Sens | BID | ASK | B | D | Synchronisé |
|---|---|---|---|---:|---:|---|---|---|
| 06:40 | 06:41:00.973 | US Tech 100 | Achat | 27965,00 | 27967,50 | Entrée | Entrée | Entrée |
| 07:10 | 07:11:00.434 | US Tech 100 | Achat | 27958,70 | 27961,20 | Occupé | Occupé | Occupé |
| 07:30 | 07:31:00.431 | Or Spot | Vente | 3658,21 | 3659,11 | Entrée | Entrée | Entrée |
| 07:45 | 07:46:00.516 | Or Spot | Vente | 3656,08 | 3657,18 | Occupé | Occupé | Occupé |
| 07:50 | 07:51:00.906 | US Tech 100 | Achat | 27976,00 | 27978,50 | Occupé | Occupé | Occupé |
| 08:05 | 08:06:00.601 | US Tech 100 | Achat | 28000,00 | 28002,50 | Occupé | Occupé | Occupé |
| 08:10 | 08:11:00.359 | Or Spot | Vente | 3650,06 | 3650,96 | Occupé | Occupé | Occupé |
| 08:30 | 08:31:00.622 | US Tech 100 | Achat | 28008,40 | 28010,90 | Occupé | Occupé | Occupé |
| 08:35 | 08:36:00.592 | Or Spot | Vente | 3652,94 | 3653,84 | Entrée | Occupé | Occupé |
| 08:40 | 08:41:00.596 | US Tech 100 | Achat | 28004,20 | 28006,70 | Occupé | Occupé | Occupé |
| 08:50 | 08:51:00.497 | Or Spot | Vente | 3651,50 | 3652,40 | Occupé | Occupé | Occupé |
| 08:50 | 08:51:00.635 | US Tech 100 | Achat | 28002,90 | 28005,40 | Occupé | Occupé | Occupé |
| 08:55 | 08:56:00.930 | US Tech 100 | Achat | 27999,40 | 28001,90 | Occupé | Occupé | Occupé |
| 09:05 | 09:06:00.902 | US Tech 100 | Achat | 28025,20 | 28027,70 | Occupé | Occupé | Occupé |
| 09:10 | 09:11:01.014 | US Tech 100 | Achat | 28023,80 | 28026,30 | Occupé | Occupé | Occupé |
| 09:20 | 09:21:00.657 | Or Spot | Vente | 3644,15 | 3645,05 | Occupé | Occupé | Occupé |
| 09:20 | 09:21:00.720 | US Tech 100 | Achat | 27990,20 | 27992,70 | Occupé | Occupé | Occupé |
| 09:30 | 09:31:00.490 | Or Spot | Vente | 3643,58 | 3644,48 | Entrée | Occupé | Occupé |
| 09:40 | 09:41:00.733 | Or Spot | Vente | 3641,71 | 3642,61 | Occupé | Occupé | Occupé |
| 09:50 | 09:51:00.405 | Or Spot | Vente | 3642,85 | 3643,75 | Occupé | Occupé | Occupé |
| 09:50 | 09:51:00.668 | US Tech 100 | Achat | 28002,70 | 28005,20 | Entrée | Entrée | Entrée |
| 09:55 | 09:56:00.985 | US Tech 100 | Achat | 27989,20 | 27991,70 | Occupé | Occupé | Occupé |
| 10:25 | 10:26:00.686 | US Tech 100 | Achat | 28008,50 | 28011,00 | Occupé | Occupé | Occupé |
| 10:30 | 10:31:00.652 | Or Spot | Vente | 3645,07 | 3646,17 | Occupé | Occupé | Occupé |
| 10:35 | 10:36:00.566 | Or Spot | Vente | 3646,07 | 3646,97 | Occupé | Entrée | Entrée |
| 10:40 | 10:41:00.745 | US Tech 100 | Achat | 28048,70 | 28051,20 | Occupé | Occupé | Occupé |
| 10:55 | 10:56:00.805 | US Tech 100 | Achat | 28029,20 | 28031,70 | Occupé | Occupé | Occupé |
| 11:05 | 11:06:00.876 | US Tech 100 | Achat | 28016,20 | 28018,70 | Occupé | Occupé | Occupé |
| 11:25 | 11:26:00.871 | US Tech 100 | Achat | 28026,30 | 28028,80 | Occupé | Occupé | Occupé |
| 11:35 | 11:36:00.933 | US Tech 100 | Achat | 28010,70 | 28013,20 | Occupé | Occupé | Occupé |
| 12:25 | 12:26:00.677 | Or Spot | Vente | 3644,63 | 3645,53 | Entrée | Occupé | Occupé |
| 12:40 | 12:41:00.452 | Or Spot | Vente | 3643,16 | 3644,06 | Occupé | Occupé | Occupé |
| 13:05 | 13:06:00.371 | Or Spot | Vente | 3638,49 | 3639,39 | Occupé | Occupé | Occupé |
| 13:45 | 13:46:00.388 | Or Spot | Vente | 3635,19 | 3636,09 | Entrée | Entrée | Entrée |
