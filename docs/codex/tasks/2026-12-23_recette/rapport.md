# TradingIG V2 · Recette du 23 décembre 2026

**Décision de recette** — Le chemin allant d’un plan conditionnel à une position protégée et rapprochée fonctionne sur transports fictifs à l’achat et à la vente. La séance historique n’a produit aucun plan. Elle n’aurait de toute façon pas permis d’ouvrir une position par V2. La production spontanée d’un plan utile par le modèle reste à constater.

**Version livrée sur copie** — `2.0.0+20261223.1`, commit local `d8863a632e4e729f3cb13fd70a3fccdf3cbc17c1`. [Protocole, empreintes et tests](verification.md) · [Capture sur compte fictif](preparation.png) · [Trace des onze scénarios](trace_watch.json) · [Audit historique](audit.json) · [Trois dossiers Nasdaq](nasdaq.json) · [France 40](france40.json) · [Réexamen fictif](trace_niveau.json).

L’instance existante et son profil sont restés intacts. Aucun envoi à IG ou OpenAI pendant les essais, aucun armement d’une instance connectée. Aucun changement de seuil, de stratégie, de fréquence, de créneau ou de plafond pour obtenir un résultat. Le mot « envoi » dans les tests désigne exclusivement le transport en mémoire.

## 1. Ce qui a empêché une ouverture le 22 et le 23

Périmètre fixe du 22 décembre à 21 h 21 min 06 s au 23 décembre à 9 h 15 exclues, heure de Paris (UTC+1). Les traces jointes utilisent UTC. Les évolutions postérieures sont hors décompte. Les écritures de simulation et celles du compte sont séparées.

| Condition | Mesure enregistrée | Conséquence |
|---|---|---|
| Génération du plan | 8 cycles, 16 réponses, 32 champs de plan nuls avant validation | Aucun WATCH à surveiller. Le parseur n’a éliminé aucun plan rempli. |
| Autorisation effective | 709 relevés sur 709 en Observation, aucune transition de mode retrouvée | Aucune autorisation d’ouverture V2 observée, même avec la préférence automatique. |
| Capacité financière | 709 budgets indisponibles avec motif de référence absente, 2 également non rapprochés | Le zéro technique du budget ne prouve aucun épuisement du risque. |
| Dimensionnement du témoin | 3 cassures Nasdaq, 3 refus sur le pas de quantité, aucune réservation | L’existence d’une cassure ne permet de conclure ni à un ticket possible ni à un résultat financier. |

Ces conditions sont indépendantes. Renseigner un pas de quantité n’aurait pas fait apparaître un plan dans les réponses. Accorder l’autorisation n’aurait pas fourni les références manquantes. Les deux portefeuilles virtuels écrivent séparément 14 relevés chacun et ne possèdent aucune autorité sur le compte.

### Les références de capital, tranche par tranche

| Heure de Paris | Relevés Observation | Ce qui est établi | Reconstruction la plus étayée |
|---|---:|---|---|
| 22, de 21 h 23 au changement de date | 158 | Motif groupé à chaque relevé, dont 2 rapprochements incomplets | Début du 22, début de semaine et sommet non renseignés. Le détail du 22 est le moins certain. |
| 23, de minuit à 8 h | 477 | Même motif, aucune ouverture, valorisations maintenues pendant la pause IA | Début du 23 inconnu, semaine et sommet toujours absents. |
| 23, de 8 h à 9 h 15 | 74 | Même motif pendant cinq synthèses | Aucune réintroduction des trois références retrouvée. |

Le journal de santé de la version chargée ne nomme aucune des trois clés individuellement. Les relevés vont de 21 h 23 min 10 s à 9 h 14 min 13 s. Le journal de cycles contient 23 attentes dans la fenêtre et aucune hypothèse de capital ou de contrat. L’état de protection conservé ne contient ni `day_start`, ni `week_start`, ni `peak`. Les marqueurs calendaires `day` et `week` ne sont pas des montants. Aucune opération de flux ou confirmation antérieure exploitable ne vient compléter ces valeurs. Le maximum de valorisations locales ne garantit pas la couverture de toute la vie du compte.

Le croisement de la source des paramètres, des écritures de protection et de l’absence de confirmation appuie la reconstruction des trois absences. L’état courant a pu remplacer un état plus ancien. Il n’existe pas de photographie nominative pour chacun des 709 instants. **Le motif seul établit au moins une absence à chaque relevé. Il est impossible d’attester une tentative d’activation refusée ou annulée sur cette version.**

## 2. Essai complet sur transports fictifs

Chaque scénario de [test_v2_recette_watch.py](../../../../tests/integration/test_v2_recette_watch.py) crée son propre état. Le banc fournit les données de marché et une enveloppe de réponse à la frontière HTTP, puis vérifie la lecture des preuves, la révision à l’écran, les clôtures M5 issues des données M1, la paire BID/ASK suivante et le contrôle de compte. Le ticket passe par le calculateur V2, la réservation et l’adaptateur DÉMO. Le double du courtier répond à la requête sérialisée, à la confirmation et aux relectures des positions et du carnet. La position et les deux protections doivent être retrouvées. La reconnexion avec la même analyse ne doit créer aucun doublon.

Capital fictif 3 200,00 €, budget 16,00 €, taille minimale et pas 0,5, valeur 1,00 € par point par contrat. Glissement aller-retour 1 point, autres frais nuls hors spread. Plan armé dans le banc avant les clôtures BID 8 316 et 8 318, résistance 8 315, plafond ASK 8 320, stop BID 8 290 et cible BID 8 380. Les résultats sont des estimations au ticket, sans gain réalisé.

| Scénario indépendant | Contrôle observable | POST fictifs |
|---|---|---:|
| Achat BID 8 317,50 / ASK 8 319,00 | Quantité 0,5, net 30,00 €, risque 15,00 €, ratio 2. Stop et limite confirmés. | 1 |
| Vente symétrique | Entrée BID 8 319,00, stop ASK 8 348, cible ASK 8 258, quantité 0,5, net 30,00 €, risque 15,00 €, ratio 2. | 1 |
| BID 8 318,50 / ASK 8 320,00 | Plafond technique respecté mais net 29,50 €, risque 15,50 €, ratio 59/31 inférieur à 2. Attendre un prix admissible dans la validité du plan. | 0 |
| Ticket admissible en Observation | Ticket visible et identique à l’achat. Capacité d’envoi nulle. | 0 |
| Sommet absent, autorisation fictive valide | Sommet nommé, budget inconnu. Vérifier la référence. | 0 |
| WAIT | Attendre une nouvelle analyse autorisée. | 0 |
| REQUEST_LEVEL | Examen informatif. Demande non codée signalée, cas codé testé à part. | 0 |
| Avis expiré | Nouvelle analyse requise. | 0 |
| M5 incomplète | 1/2, deuxième clôture encore nécessaire. | 0 |
| Prix périmé | Nouvelle paire simultanée attendue. | 0 |
| Bougie citée inconnue | Plan écarté, preuve vérifiable requise. | 0 |

Calcul de l’achat à 8 319. Le brut mesuré depuis le BID est de (8 380 − 8 317,50) × 0,5 = 31,25 €. Spread et glissement représentent (1,50 + 1) × 0,5 = 1,25 €. Le risque vaut (8 319 − 8 290 + 1) × 0,5 = 15,00 €. Le spread déjà inclus dans le prix d’entrée ne doit pas être retranché deux fois. À 8 320, le ratio imposé devient insuffisant, malgré un risque encore inférieur au budget.

Dans les deux cas admissibles, la trace montre chaque étape de la réservation à la protection et au rapprochement, une position protégée après reconnexion en Observation et **une seule écriture par scénario**. Aucune reprise d’entrée par le Scanner historique. Les cas négatifs ne réservent rien. L’injection démontre le traitement d’une réponse conforme. Elle ne mesure ni la propension de GPT à proposer WATCH ni la qualité financière d’un tel conseil.

## 3. Analyse des synthèses enregistrées

Les 8 cycles automatiques utilisent `gpt-6.3-astra`. Le journal enregistre 8 réponses de recherche classées VALID et 8 réponses structurées classées PARTIAL. La fin de cycle est marquée `validated` car une partie de la réponse a été conservée. L’activité réseau, la validité d’un champ, celle d’une action et l’armement d’un plan sont quatre événements distincts.

| Jour | Départ Paris | Fin du cycle | Durée en s | Observations retenues | Anomalies |
|---|---|---|---:|---:|---:|
| 22 | 21:23:53,85 | 21:25:43,33 | 109,468 | 54 | 12 |
| 22 | 21:40:43,01 | 21:42:23,63 | 100,610 | 53 | 11 |
| 22 | 21:57:23,57 | 21:59:01,81 | 98,219 | 52 | 12 |
| 23 | 08:00:00,68 | 08:01:55,15 | 114,453 | 54 | 13 |
| 23 | 08:17:09,94 | 08:18:58,83 | 108,875 | 52 | 11 |
| 23 | 08:34:18,88 | 08:36:04,49 | 105,609 | 45 | 22 |
| 23 | 08:51:28,08 | 08:53:16,23 | 108,140 | 48 | 18 |
| 23 | 09:08:36,94 | 09:10:11,12 | 94,188 | 44 | 17 |

Au total, 402 observations retenues. Sur 32 actions proposées, 25 WAIT et 7 REQUEST_LEVEL avant validation, puis 23 WAIT et une REQUEST_LEVEL admissibles. Les 8 autres sont rejetées sur le pétrole. Les **32 plans sont déjà nuls dans les réponses structurées enregistrées**. Les [116 anomalies](erreurs.json) touchent des champs distincts ou plusieurs preuves d’un champ, elles ne représentent pas 116 opportunités.

| Cause | Nombre | Impact à la validation |
|---|---:|---|
| Source inconnue | 90 | Référence absente ou identifiant non admis dans cette partie du dossier. Inclut les huit actions pétrole. |
| Bougie inconnue | 13 | La bougie ne peut pas justifier le champ. |
| Source non datée | 7 | Fraîcheur non vérifiable. |
| Source requise | 2 | Preuve obligatoire absente. |
| Prévision sans résultat | 2 | Aucune surprise publiée à attester. |
| Doublon contradictoire | 1 | Valeurs incompatibles. |
| Format ou date | 1 | Champ inutilisable. |

Répartition par portée — pétrole 73, global 28, France 40 et or 6 chacun, Nasdaq 3. Les sources disponibles ont suffi à faire accepter les actions des trois marchés disposant de séries. Elles ne suffisent pas à reconstituer la motivation interne du modèle.

### Contenu réellement disponible et horloge

L’événement `market_indicators_v2` conserve le paquet décodé transmis en entrée, la réponse structurée décodée avant le filtre des champs, les observations retenues et les erreurs. Les enregistrements `openai_request_activity` décrivent le transport et la validation. Le stockage de cette version ne permet pas de relire chaque octet du corps HTTP, les en-têtes ou le texte intégral de l’enveloppe réseau après coup. La reconstruction des consignes et du schéma repose sur la version du prompt `tradingig:2.0` et le code disponible. La copie ajoute les tailles et empreintes SHA-256 des corps sérialisés quand il s’agit d’octets, sans stocker d’en-têtes ou de secrets.

Les heures dans les identifiants sont celles de l’ouverture UTC. Le contrôle a additionné la résolution à chaque identifiant et comparé la clôture nominale à la date du dossier. 2 985 H1, 467 H4, 1 152 M15 et 864 M5 ont été contrôlées, soit **5 468 occurrences, zéro clôture future**. La répétition d’une bougie dans plusieurs dossiers compte plusieurs fois. Les trous et les cours trop anciens restent possibles. [L’extrait d’audit](audit.json) donne pour chaque série les premiers et derniers identifiants, la dernière clôture, le nombre de zones et les discontinuités. Il ne contient pas les historiques privés complets.

| Marché | H4 / H1 par dossier le soir | H4 / H1 le matin | M15 / M5 | Zones | Lacunes comptées soir → matin |
|---|---|---|---|---:|---|
| France 40 | 18 / 140 | 15 / 118 puis 119 H1 | 48 / 36 | 16 | 283 → 315 |
| Or Spot | 20 / 124 | 18 / 111 puis 112 H1 | 48 / 36 | 16 | 14 → 13 |
| US Tech 100 | 26 / 140 | 22 / 125 puis 126 H1 | 48 / 36 | 16 | 13 → 15 |
| Pétrole APR-27 | 0 / 0 | 0 / 0 | 0 / 0 | 0 | 1 plage sans historique |

À 8 h, l’or et le Nasdaq ont une H4 ouverte à 03:00Z et une H1 ouverte à 06:00Z, toutes deux terminées à 07:00Z. L’or présente 8 coupures H4 et 13 H1, le Nasdaq 5 et 19. Sur France 40 les dernières H4 et H1 sont ouvertes le 22 à 15:00Z et 23:00Z, avec 15 et 42 coupures. La dernière M15 connue est alors celle du 23 à 00:00Z. La présence de séries ne garantit donc pas leur continuité, même avec une M5 récente.

Les quatre intervalles matinaux entre départs valent environ 1 029,26, 1 028,93, 1 029,21 et 1 028,85 secondes. La planification courante répartit les comparaisons restantes sur le temps restant avant 22 h à Paris. Avec un plafond de 100 requêtes, 2 utilisées par le premier cycle et 2 par comparaison, 49 comparaisons restent pour près de 14 h, soit environ 1 028,56 s chacune. La borne de rafraîchissement après réponse et les autres contraintes restent applicables. L’heure réellement prévue n’était pas conservée en .2. Le calcul explique le rythme observé sans certifier le motif individuel de chaque départ.

Le suivi local M5 et la veille sont indépendants du droit d’ouverture et de la génération IA. Les 477 observations de nuit montrent la continuité du suivi de compte. Elles ne garantissent pas la présence de chaque tick de marché. La version livrée enregistre motif, échéance, début, fin, durée et prochaine vérification. La [trace de réexamen](trace_niveau.json) montre zéro appel supplémentaire pour dix actualisations et un événement indépendant traité à l’échéance autorisée, avec réutilisation de la recherche. Les créneaux existants et la réserve de budget restent inchangés.

### Pourquoi aucune surveillance conditionnelle

Le schéma permet un plan nul. L’ancien texte distinguait déjà les clôtures futures de CLOSE et la confirmation préalable exigée pour NOW. Aucune obligation générale de cassure préalable n’a été démontrée. La formulation a été précisée pour préparer WATCH **avant** le mouvement quand les preuves, la cible, la borne d’entrée, l’invalidation, le stop et la suite des conditions sont défendables. Les règles de preuve H4, H1, M15, de validation M5 et d’économie du ticket restent inchangées. WAIT reste justifié si des éléments manquent. Un identifiant de contrat seul ne peut plus être suggéré comme preuve d’une action de marché dans les instructions.

## 4. France 40, de la question au prochain dossier

**Dossier de 8 h 00 min 27 s, réponse à 8 h 01 min 54,736 s.** L’action retenue est REQUEST_LEVEL, valable jusqu’à 8 h 10. Le champ de calcul demande en texte libre la première résistance BID au-dessus de 8 318,60. Les références `week_high:H1@20261222T0800Z` et `previous_high:H1@20261222T0800Z` coïncident. Le maximum des bougies fournies est 8 318,60. Aucune zone de résistance attestée ne dépasse cette borne. Le dossier n’a pas de paire exécutable de séance et sa M15 est ancienne. Le texte seul ne suffit pas à définir un plan.

**Défaut confirmé.** Le dossier suivant ne retransmettait dans `previous` que l’action, le biais, le risque, le scénario et la tendance. Il n’existe pas de preuve du calcul demandé ni de son retour au modèle dans la séance. Pour le [rejeu historique explicatif](france40.json), l’opérateur NEXT_RESISTANCE a été sélectionné explicitement sur l’ancre citée. Le résultat au premier instant est NO_LEVEL, à réexaminer après nouvelle clôture et apparition d’une zone. Aucune interprétation automatique des phrases historiques.

**Dossier de 8 h 17 min 38 s, réponse à 8 h 18 min 58,476 s.** La M5 `M5@20261223T0710Z` et la M15 `M15@20261223T0700Z` ont clôturé à 8 h 15 à 8 329,60. La zone `upper_rejection:M5@20261223T0710Z` s’étend désormais de 8 330,30 à 8 334,00. BID 8 328,50 et ASK 8 331,00, spread 2,50. La première borne est déjà 0,70 point sous l’ASK. Le haut de la zone est 3 points plus haut. Une défense ultérieure de 8 318,60 aurait exigé une entrée nouvelle, une invalidation, un stop et des frais établis pour pouvoir évaluer le ratio. La seule confirmation future de la défense ne suffisait pas. **Le WAIT demeure WAIT.**

Désormais la demande codée NEXT_RESISTANCE ou NEXT_SUPPORT exige une seule preuve. Le résultat, l’absence ou l’impossibilité sont visibles et journalisés. Le prochain dossier autorisé reprend le résultat, marque une éventuelle expiration et refait le calcul sur ses preuves présentes pour le même contrat, la même échéance et la même base. La déduplication n’ajoute aucun appel. Dans le scénario fictif indépendant, la résistance est 8 380. Elle n’est pas un niveau historique de la séance.

## 5. US Tech 100 · trois cassures, aucune taille défendable

L’EPIC étudié est `IX.D.NASDAQ.IEN.IP`. L’extrait [catalogue](audit.json) montre la lecture groupée v2 à 21:23:09,982 et la fiche détaillée v3 à 21:23:10,112 le 22. Le contrat est coté en USD, par contrat, 1,00 USD par point, minimum 0,2. Pas de prix 0,1. Distance minimale normale 4 points. Le champ `dealSizeIncrement` est absent dans les deux projections et le pas manque aussi dans les termes des cotations enregistrées.

Le filtre d’archivage conserve ce champ s’il est fourni sous la forme reconnue (`services/cfd_catalogue_evidence.py:58`). Le lecteur de marché le cherche dans les règles et le propage (`adapters/ig_manual_demo.py:1062,1109`). La session compose les termes du ticket à partir de la fiche du contrat ou d’une attestation vérifiée (`v2/runtime.py:577`). Aucune perte de ce champ n’est démontrée entre le catalogue archivé et le calcul. Une réponse HTTP intégrale n’a pas été conservée. Il est donc impossible d’attribuer avec certitude l’absence à IG, à une variante de schéma ou à une étape préalable au filtrage. La [documentation IG des marchés](https://labs.ig.com/reference/markets-epic.html) distingue la taille minimale et les distances. Ni la précision des cours, ni `minStepDistance`, ni un minimum de 0,2 n’établissent le pas de quantité.

La copie sait mémoriser une référence de fiche datée, pour un compte et un contrat exacts, valable jusqu’au jour inclus indiqué. Le pas IG publié est prioritaire. Une ancienne valeur sans justificatif n’est pas promue en preuve. Sans attestation, le résultat reste **taille incalculable**. Aucune tentative d’ordre n’a servi de sonde.

### Rejeu chronologique

Le [test historique](../../../../tests/integration/test_receipt_history.py) réinjecte 219 événements de bougies et 5 événements de cotation dans le témoin technique indépendant. Les trois déclenchements et les trois instants de refus coïncident avec les journaux d’origine. Une cotation simultanée au déclenchement ne peut pas exécuter le ticket. Le calcul utilise une paire strictement postérieure. Les heures suivantes sont à Paris. Les valeurs non arrondies figurent dans [nasdaq.json](nasdaq.json).

| Détection | Dernière M15 utilisée | Résistance et clôture M5 BID | Stop et cible techniques | Cotation ultérieure BID / ASK | Taille, net, perte, ratio | Avis à la détection |
|---|---|---|---|---|---|---|
| 08:05:04,620 | 08:00 | 27 411,50 → 27 421,30 | 27 356,20 / 27 616,60 | 08:05:04,980 · 27 422,70 / 27 425,20 | Tous indéterminés · pas absent | WAIT expiré de 4,620 s |
| 08:20:04,433 | 08:15 | 27 462,70 → 27 489,80 | 27 356,20 / 27 890,60 | 08:20:04,711 · 27 494,60 / 27 497,10 | Tous indéterminés · pas absent | WAIT valide, aucun plan |
| 08:45:04,844 | 08:30 | 27 545,90 → 27 560,10 | 27 356,20 / 28 171,80 | 08:45:05,202 · 27 560,60 / 27 563,10 | Tous indéterminés · pas absent | WAIT expiré de 4,844 s |

| Réception des observations appliquées | Fin de cycle | Disponibilité effective dans le témoin | Échéance exclusive | Âge depuis disponibilité |
|---|---|---|---|---:|
| 08:01:54,735793 | 08:01:55,150453 | 08:01:55,410539 | 08:05:00 | 189,209 s |
| 08:18:58,475847 | 08:18:58,830139 | 08:18:58,908167 | 08:25:00 | 65,525 s |
| 08:36:04,085340 | 08:36:04,494623 | 08:36:04,607564 | 08:45:00 | 540,236 s |

L’heure de réception est celle des observations de la réponse marquée appliquée. La fin de cycle est horodatée séparément. La colonne disponibilité correspond à l’écriture de l’avis dans le témoin (`acceptation_utc` dans le JSON). Le temps CPU exact du validateur n’est pas enregistré. Les fenêtres glissantes de quatre M15 se recouvrent, avec trois résistances distinctes. La M15 qui finit en même temps que la M5 de 8 h 45 est exclue.

Les trois spreads valent 2,50 points. Des taux de change sont présents. Les termes transmis au calcul ne qualifient pas non plus les distances effectivement retenues, la marge, les commissions, le glissement, le financement, la conversion et les autres frais. Une distance minimale figurant dans le catalogue ne renseigne pas l’ensemble de ces hypothèses. Le premier refus est `size_step`. La valeur zéro enregistrée pour la taille traduit le refus de calculer. Le témoin appelle le même calcul de ticket que le bureau, avec ses propres capitaux et réservations. Un WAIT ne l’empêche pas d’évaluer son scénario technique. Les niveaux du tableau sont des reconstructions techniques, sans position ouverte. **Aucune perte évitée ou plus-value manquée ne peut être comptabilisée.**

## 6. Couverture, pétrole, Allemagne et incident de journalisation

| Favori DÉMO | Lecture catalogue observée | Minimum / distance normale | Point | Préparation restante |
|---|---|---|---|---|
| France 40 · IX.D.CAC.IMF.IP | TRADEABLE, sans échéance | 0,5 / 4 pts | 1,00 EUR | Pas non attesté. À 8 h, pas de paire exécutable dans le dossier. À 8 h 18, WAIT et contraintes du ticket à vérifier. |
| Or · CS.D.CFEGOLD.CEF.IP | TRADEABLE, sans échéance | 0,1 / 1 pt | 1,00 USD | Pas non attesté, conversion et conditions à vérifier. Huit WAIT retenus. |
| Nasdaq · IX.D.NASDAQ.IEN.IP | TRADEABLE, sans échéance | 0,2 / 4 pts | 1,00 USD | Change observé sur les trois calculs. Pas absent et hypothèses non confirmées. |
| Pétrole · EN.D.CL.FWE3.IP | OFFLINE au relevé initial, APR-27 | 1 / 24 pts | 1,00 EUR | Pas non attesté. Aucun historique de séance exploitable pour cette échéance. |

Les états du catalogue ne décrivent que l’instant de lecture. Pour chaque favori il faut encore vérifier cours frais, négociabilité, échéance, distances du stop et de la limite, quantité et pas, point et devise, conversion si nécessaire, coûts, marge, exposition et disponibilité. La quantité finale, le risque et le ratio exigent un plan et un prix exécutable.

**Pétrole.** À 21 h 23 min 09,996 s, le contrat APR-27 est hors ligne dans la réponse groupée. Les huit dossiers ont des prix indicatifs dans les contrats, mais ni paire de séance exploitable ni bougie sur le contrat demandé. Les diagnostics indiquent une divergence de devise ou échéance PRICE, aucune clôture REST H1 ou M5 vérifiée, une preuve APR-27 limitée à partir du 22 à 18 h 46 UTC. Aucun accusé durable d’abonnement ni historique complet des transitions de statut n’établit une coupure continue. La réception de prix indicatifs ne le prouve pas davantage.

Indépendamment de la couverture, les 6 demandes de niveau et 2 attentes pétrole citent pour preuve le seul EPIC dans un champ de marché. Les huit actions sont rejetées pour source inconnue. La consigne précise désormais les références admises. Une meilleure citation ne crée aucune série de prix. Aucune bougie ni cotation n’est reprise d’une autre échéance. Sur une séance future, vérifier ensemble statut horodaté, abonnement exact, première paire BID/ASK puis premières clôtures de ce contrat avant de conclure à un défaut du flux.

**Allemagne 40.** Le DAX apparaît dans le Scanner élargi. Il est absent des quatre favoris constatés sur le profil DÉMO et des huit dossiers de séance. Son absence n’établit pas une panne. La capture des essais comporte cinq instruments fictifs pour vérifier l’affichage.

**Incident du 22 à 21 h 31 min 37 s.** Le journal remonte une erreur générique `TechnicalResearchJournalError`. La cause imbriquée et le code du moteur de stockage n’ont pas été conservés. Le journal contient 21 événements `technical_analysis_skipped` par minute de 21 h 29 à 21 h 33 inclus. Cela exclut un arrêt complet de ce flux pendant ces minutes. Ni la perte isolée d’une écriture ni une contention SQLite ne sont attestées. La copie journalise désormais une catégorie et, s’il est disponible, un code SQLite, sans reproduire les messages potentiellement sensibles. La cause historique reste indéterminée.

## 7. Utiliser la préparation sans confondre préférence, plan et autorisation

![Préparation hors ligne sur profil fictif](preparation.png)

La capture montre 16,00 € de plafond théorique, une capacité financière inconnue et 0,00 € mobilisable en Observation. Elle provient du test à 3 200,00 €. Ce n’est pas une capture du compte utilisateur.

1. **Espace de travail → Préparation.** Lire dans le même écran la préférence, le mode de séance et sa dernière transition, la plage et l’échéance IA, la veille, le suivi M5, le budget et les causes indépendantes. Les qualificatifs « Inconnue », « Épuisée » et « Disponible » ne sont pas interchangeables. Le montant mobilisable demeure soumis aux contraintes du ticket.
2. **Risque → Confirmer les capitaux du compte.** Comparer les références proposées aux relevés horodatés. Les valeurs de compte et les journaux déjà rapprochés sont réutilisés. Lorsque le compte est à plat et les données complètes, le solde et l’historique vérifié peuvent fournir une proposition de début de jour et de semaine, à confirmer. Un historique incomplet, une position de nuit ou un flux non rapproché empêche de certifier la reconstruction concernée.
3. **Si la DÉMO a un historique incomplet**, retrouver le capital à l’ouverture du jour et de la semaine dans les relevés, les résultats réalisés et latents aux bornes, le plus haut du capital depuis l’origine et les dépôts ou retraits. Rapprocher les flux séparément. Le plus haut déjà observé sert de plancher de contrôle. Ne jamais substituer le solde du jour à un sommet inconnu, réduire le sommet pour effacer une perte ou supprimer l’historique. Si la preuve reste insuffisante, laisser l’état inconnu et continuer l’observation.
4. **Préparation → Vérifier dans Risque.** Pour chaque contrat, vérifier les données proposées par le catalogue, les coûts et la couverture. Documenter le pas uniquement s’il manque chez IG, avec la référence publique d’une fiche applicable au contrat et sa validité. Les montants nuls requièrent une justification. Enregistrer les hypothèses uniquement après contrôle.
5. **Session DÉMO ultérieure et volontaire.** Une préférence automatique sauvegardée ne vaut pas autorisation de séance. La boîte de confirmation montre les causes restant à résoudre. L’application consigne demande, annulation, refus, succès et retour en Observation. Modifier les références ou les hypothèses impose de confirmer de nouveau. Un redémarrage ou une reconnexion ne réarme pas les entrées. Aucun de ces gestes n’a été effectué sur une instance connectée pendant cette recette.

### À la frontière de date

Les vérifications couvrent 23 h 59, minuit et 8 h à Paris, avec passage de semaine, panne de lecture et redémarrage. L’ancre du jour et les estimations d’entrée expirent à minuit. L’ancre hebdomadaire demeure jusqu’au lundi suivant. Le lundi, il faut une preuve du nouveau départ hebdomadaire. Le sommet corrigé des flux, les suspensions applicables et le suivi des protections ouvertes ne sont pas effacés par le passage à minuit. Le pas documenté conserve sa propre date limite et sa portée. Une actualisation du cours ne change pas la date de collecte de la fiche du contrat.

Le chargement relit les paramètres antérieurs sans changer le schéma SQLite. Un pas ancien non documenté reste à confirmer. La version a été démarrée dans une fenêtre Qt hors écran avec profil vierge, profil migré avec favori et profil migré sans favori. Dans le dernier cas, la dépendance au premier favori empêchait le suivi du compte. La correction maintient le rapprochement V2 même sans marché sélectionné. Les profils migrés ont chacun effectué deux connexions fictives en Observation. Les préférences et limites étaient conservées après relecture du fichier de test.

## 8. Ce qui reste à observer lors d’une prochaine séance

- Comparer la version effectivement chargée à la version testée. L’instance du 22 décembre n’a pas été remplacée.
- Vérifier les sources des références et le renouvellement des données au changement de jour. Sur les quatre favoris réels, relever les valeurs inconnues, dont le pas et les conditions du pétrole exact.
- Contrôler qu’un prochain dossier expose la réponse à une demande de niveau et son échéance. Seule une future réponse spontanée permettra de juger la production effective de WATCH par le modèle.
- Pour chaque décision, relire la référence, la raison d’attente ou d’abandon, la prochaine condition et le contrôle du ticket si un plan existe. L’absence de trade peut être cohérente. Un ordre forcé ne constitue pas un critère d’acceptation.

Cette livraison est une recette locale vérifiée. Les preuves hors ligne ne garantissent pas la disponibilité d’un marché, l’exécution réelle, la rentabilité d’une stratégie ou l’émission spontanée d’un plan.
