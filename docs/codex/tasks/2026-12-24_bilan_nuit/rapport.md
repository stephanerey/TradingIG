# TradingIG V2 · Pourquoi aucun achat pendant la nuit du 23 au 24 décembre 2026 ?

**Rapport pour revue par GPT** · DÉMO · version `2.0.0+20261223.2` · [code analysé, commit cf5117e](https://github.com/stephanerey/TradingIG/tree/cf5117e7deba7757e565e914ae46bc6265438e22) · branche `docs/gui-v2-prd`.

**Périmètre.** Du 23 décembre à 20 h 55 min 09 s inclus au 24 décembre à 09 h 00 exclu, heure de Paris (UTC+1). Les événements ultérieurs ne sont pas inclus. Le processus a démarré à 20 h 55 min 09 s, le journal de séance à 20 h 55 min 28 s. La version est celle des sources locales installées avant ce lancement. Le champ `plan_blocker` des dossiers reçus confirme la présence du correctif. Le commit fige ces sources après la nuit.

## 1. Conclusion opérationnelle

**Aucun achat, aucune vente et aucune tentative d’envoi V2 retrouvés dans les journaux locaux.** Aucun refus du courtier n’explique ce constat. Les données établissent trois obstacles indépendants.

| Étape | Observation | Conséquence |
|---|---|---|
| Détection | Le Scanner M1 a écrit 188 lignes candidates sur le Nasdaq à 94 instants. Le témoin technique V2 a détecté six cassures à l’achat. | Deux circuits distincts. Aucun ne peut à lui seul ouvrir une position dans le bureau V2. |
| Décision de séance | 8 synthèses appliquées, 32 réponses par marché au total, 30 attentes, 1 demande de niveau, 1 action absente et **0 plan WATCH**. | Aucun plan GPT à armer. Aucune proposition GPT n’a été rejetée pour sa géométrie cette nuit puisqu’aucun plan n’a été produit. |
| Chiffrage | Trois capitaux manquants à chaque relevé et pas de quantité absent des quatre fiches. | Le budget exploitable n’est pas établi. Le témoin échoue cinq fois sur le pas de quantité. |
| Autorisation | 721 relevés sur 721 en **Observation**, aucune activation de séance enregistrée. | Même un ticket admissible serait resté sans transmission. |

Changer uniquement le mode n’aurait créé aucun plan. Corriger uniquement le pas de quantité n’aurait ni établi le budget du compte ni autorisé l’envoi. Cette session sans ordre ne permet pas de mesurer la rentabilité d’une méthode.

## 2. Chronologie de la décision IA

Les 16 appels automatiques indiquent le modèle `gpt-6.3-astra`. Chaque cycle a fait une recherche Web et une synthèse structurée. Les 16 appels ont reçu une réponse et une validation de transport et de structure. Les 48 traces sont trois états par appel, pas 48 facturations. Aucun appel manuel, dépassement de quota, délai dépassé ou sortie tronquée constaté dans cet intervalle. Les huit cycles ont duré en moyenne 84,13 s. Le prix réellement facturé ne figure pas dans ces traces.

Les heures de départ et de fin sont celles des cycles. Les deux colonnes de durée intermédiaires sont les mesures réseau, en secondes. La priorité indique le marché à examiner en premier.

| Date | Départ → fin | Web | Synthèse | Total | Priorité GPT | Résultat |
|---|---|---:|---:|---:|---|---|
| 23 | 20:55:42 → 20:56:56 | 22,80 | 49,52 | 73,50 | Aucune | 3 attentes, pétrole sans action |
| 23 | 21:11:56 → 21:13:28 | 27,41 | 63,05 | 91,53 | Or | 4 attentes |
| 23 | 21:28:28 → 21:29:48 | 24,72 | 54,41 | 80,14 | Or | 4 attentes |
| 23 | 21:44:49 → 21:46:15 | 22,55 | 62,89 | 86,45 | Or | 4 attentes, rejet partiel du climat mondial |
| 24 | 08:00:00 → 08:01:24 | 24,56 | 57,75 | 83,45 | Nasdaq | 4 attentes |
| 24 | 08:17:09 → 08:18:28 | 22,42 | 54,94 | 78,63 | Aucune | 3 attentes, recherche de résistance France 40 |
| 24 | 08:34:18 → 08:35:46 | 25,28 | 61,36 | 87,69 | France 40 | 4 attentes, niveau supérieur toujours absent |
| 24 | 08:51:27 → 08:52:59 | 25,02 | 65,44 | 91,63 | Nasdaq | 4 attentes |

**De 22 h à 8 h, aucune synthèse automatique.** Le prochain cycle théorique après celui de 21 h 46 tombait à 22 h 01. La programmation normale autorise les jours ouvrés de 8 h inclus à 22 h exclu, heure de Paris. Aucune heure prioritaire UTC n’était configurée lors du contrôle. La collecte et le suivi local M5 restent actifs. Aucun plan antérieur n’était armé pour cette plage. Cette coupure est prévue par la programmation, sans preuve de panne OpenAI.

### Interprétation des 32 couples marché et cycle

| Marché | Biais haussier / neutre / absent | Dossiers sans blocage de données initial | Attentes | Demandes de niveau | Sans action |
|---|---:|---:|---:|---:|---:|
| France 40 | 7 / 1 / 0 | 4 sur 8 | 7 | 1 | 0 |
| Or Spot | 3 / 5 / 0 | 4 sur 8 | 8 | 0 | 0 |
| US Tech 100 | 4 / 4 / 0 | 5 sur 8 | 8 | 0 | 0 |
| Pétrole US | 0 / 0 / 8 | 0 sur 8 | 7 | 0 | 1 |
| **Total** | **14 / 10 / 8** | **13 sur 32** | **30** | **1** | **1** |

Il n’y a aucun biais baissier dans les observations validées. Sur les **13 dossiers sans blocage initial**, GPT a choisi 12 attentes et une demande de niveau. Les 19 autres avaient déjà une condition de données non satisfaite. Une cotation fraîche et des bougies complètes ne suffisent donc pas à expliquer le choix de GPT.

- **France 40.** À 08 h 18, demande `NEXT_RESISTANCE` au-delà de 8 392,60 BID. Le calcul local renvoie `NO_LEVEL`. La réponse de 08 h 35 reprend ce résultat et attend une nouvelle structure. À 08 h 52, la dernière M15 exploitable est trop ancienne.
- **Or.** Le soir, GPT juge la résistance trop proche ou le retour sur le niveau insuffisamment confirmé. À 21 h 13 il situe l’obstacle à 3 618,00 après un seuil à 3 614,73. Les quatre dossiers du matin sont bloqués sur H1.
- **Nasdaq.** Le soir, biais haussier à chaque passage. À 20 h 56 le potentiel jusqu’au premier obstacle est jugé insuffisant. Les trois dossiers suivants manquent de fraîcheur. Le matin les quatre dossiers passent le contrôle initial, mais le biais est neutre. GPT cite la résistance proche et l’absence de confirmation M5.
- **Pétrole.** L’échéance demandée ne possède ni paire de prix ni bougies utilisables dans ces dossiers. Une information sur les stocks américains ne fournit pas à elle seule une structure d’entrée.

## 3. Données de marché et calendrier

| Contrat exact | M1 observées dans la collecte de séance 1.1 | M5 / M15 / H1 / H4 transmises au dernier cycle | Premier motif des dossiers bloqués |
|---|---:|---|---|
| France 40 · `IX.D.CAC.IMF.IP` | 705 | 36 / 48 / 125 / 18 | 2 × M15, 2 × H1 |
| Or · `CS.D.CFEGOLD.CEF.IP` | 657 | 36 / 48 / 111 / 18 | 4 × H1 |
| Nasdaq · `IX.D.NASDAQ.IEN.IP` | 723 | 36 / 48 / 126 / 20 | 1 × M15, 2 × H1 |
| Pétrole · `EN.D.CL.FWE3.IP`, APR-27 | 0 | 0 / 0 / 0 / 0 | 8 × paire de prix indisponible |

Les M1 sont des entrées nouvelles, hors préchargement. Les séries adressées à GPT peuvent inclure des séances antérieures. Le dernier dossier n’est pas signalé comme réduit pour manque de place. La présence de 111 heures d’or n’implique pas que la dernière soit assez récente.

- Les archives France 40 contiennent 59 minutes BID sur 60 pour l’heure finissant à 21 h, minute de 20 h 57 absente. La M15 finissant à 08 h 45 en contient 13 sur 15, avec 08 h 38 et 08 h 39 absentes.
- Le Nasdaq signale 59 minutes PRICE sur 60 et une interruption pour l’heure finissant à 21 h.
- L’or a 54 minutes BID sur 60 de 07 h à 08 h. Les ouvertures de 07 h 02 à 07 h 07 sont absentes. Une lacune ne prouve pas une déconnexion IG. Les données conservées ne départagent pas absence de tick, session de marché, abonnement ou incident de collecte.
- Le pétrole APR-27 était déclaré `OFFLINE` dans le relevé de catalogue à la connexion. L’archive compte 657 M1 BID sur `CC.D.CL.UEF.IP`, une autre référence. Elles ne doivent pas être transférées à APR-27. Il faut vérifier le contrat réellement négociable avant de proposer un changement de favori.

Le contrôle s’effectue à la date du dossier, sur la dernière clôture de M5, M15 et H1, avec un âge strictement inférieur à la durée de l’unité. Seul le premier motif est affiché.

### Veille et qualité des preuves

2 430 relevés sur 22 sources. 1 544 disponibles, 369 partiels et 517 indisponibles. À la dernière lecture de chaque source, 14 étaient disponibles, 2 partielles et 6 indisponibles. Il s’agit de relevés répétés et non d’articles distincts.

- Échecs à chaque lecture pour les flux BCE et EIA Today in Energy (228 chacun), GDELT géopolitique (24), calendrier BLS, enquête de la Fed de Philadelphie et calendrier EIA WPSR (12 chacun). Le flux de la Banque du Japon comporte un échec isolé. BEA national et NBS Chine sont partiels.
- Les recherches Tavily Trump et Musk totalisent 12 relevés chacune et 24 crédits journalisés. Aucun élément utile enregistré par ce filtre. Cela ne démontre pas l’absence de publications.
- **Aucun événement local n’a été joint aux 32 lignes de marché.** Les huit listes `dossier.sources` sont vides. Les recherches Web ont fourni 45 références cumulées hors dédoublonnage, limitées ici à l’hôte, au titre et à l’identifiant. Aucune ne porte de date de publication vérifiable.
- 375 observations ont été retenues, dont 32 globales. Aucune observation globale `climate` acceptée, un rejet explicite à 21 h 46 pour source non datée. Aucune suspension `suspend` reçue. Le résumé Web a pu influencer la réponse, mais on ne peut pas attribuer une attente à un veto géopolitique documenté.

La chaîne de recherche conserve des couples URL et titre alors que le contrôle du climat exige une date attestée. Il faut examiner séparément la transmission des événements de veille et la datation des citations Web. Aucune date ne doit être fabriquée à partir de l’heure de collecte.

## 4. Pourquoi le Scanner affichait des occasions sans ouvrir de position

### Scanner M1 historique

Sur sept références, y compris les indices et contrats de comparaison, le journal contient 13 155 évaluations et 1 257 lignes marquées comme ignorées. Dans cet ensemble de 14 412 lignes, le champ de recommandation comporte 12 384 `no_trade`, 1 840 `watch` et 188 `candidate`. Une recommandation du Scanner n’est pas une décision de séance GPT.

| Contrat | Évaluations | Ignorées | Lignes watch | Lignes candidate |
|---|---:|---:|---:|---:|
| France 40 · IMF | 1 806 | 273 | 629 | 0 |
| Or · CEF | 1 845 | 120 | 668 | 0 |
| US Tech 100 · IEN | 2 109 | 60 | 543 | 188 |
| Pétrole · FWE3 | 1 671 | 282 | 0 | 0 |
| Allemagne 40 · IFMM | 1 959 | 168 | 0 | 0 |
| US Tech 100 · IFD | 2 172 | 0 | 0 | 0 |
| Pétrole · UEF | 1 593 | 354 | 0 | 0 |

Les 188 lignes candidates sont toutes sur `IX.D.NASDAQ.IEN.IP`. Elles vont de 21 h 28 à 08 h 22, avec 94 lignes de tendance, 85 de repli et 9 de cassure. À chaque horodatage exact, deux stratégies vont dans le même sens. Après regroupement, **94 instants, dont 49 achats et 45 ventes**. Parmi eux 78 tombent hors plage IA. Pendant la plage IA, on retrouve 13 achats et 3 ventes. En regroupant encore les instants successifs de même sens séparés de 90 secondes au plus, on obtient 69 séquences descriptives, 38 haussières et 31 baissières. Ce regroupement est analytique et ne modifie aucun seuil du logiciel.

L’interface active `session_decisions = True`. La méthode historique `_ideas` retourne alors une liste vide. Le flux de décision passe par les plans de séance. Il n’existe donc aucune équivalence entre « candidat M1 » et « ordre en attente de confirmation ». Rien dans les journaux ne prouve que les 94 instants aient été soumis individuellement à GPT.

### Témoin technique V2

Ce comparateur teste une cassure M5 avec direction H1 et H4 et extrêmes des quatre M15 antérieures. Le journal de santé contient six identifiants de scénario distincts, chacun avec un déclenchement et une suite.

| Heure de Paris | Sens et marché | Issue |
|---|---|---|
| 23 à 21:10:04 | Achat or | Taille non calculable, `size_step` absent |
| 23 à 21:20:04 | Achat or | Même motif |
| 23 à 21:35:04 | Achat or | Même motif |
| 23 à 22:05:04 | Achat or | Même motif |
| 23 à 23:00:04 | Achat or | Expiration sans exécution, constatée à 00:01:05 |
| 24 à 06:25:04 | Achat Nasdaq | Taille non calculable, `size_step` absent |

Ces six signaux ne constituent pas six refus d’IG. Les cinq tentatives de calcul du témoin ont une quantité nulle. L’autre scénario a expiré. Les 30 évaluations de direction de la branche « Avec GPT » portent la mention « données manquantes ». On ne peut pas mesurer le gain apporté par GPT à partir de ces observations.

### Ancien essai Intraday 1.1 en parallèle

Il s’agit d’un autre simulateur. La base locale contient 118 690 entrées de cotation et 2 085 entrées minute, hors 4 706 minutes de préchargement. Les 418 clôtures M5 sont dédoublonnées par couple contrat et clôture.

| Marché | Clôtures M5 | Achats directionnels | Ventes directionnelles | Candidats après filtres |
|---|---:|---:|---:|---:|
| Or | 131 | 35 | 0 | 1 |
| France 40 | 143 | 24 | 0 | 0 |
| Nasdaq | 144 | 23 | 10 | 4 |
| Pétrole | 0 | 0 | 0 | 0 |
| **Total** | **418** | **82** | **10** | **5** |

Sur les 92 signaux directionnels, 56 sont hors zone, 26 hors horaire propre au simulateur et 5 écartés pour spread. Restent cinq candidats, tous hors de la plage de synthèse V2. Vente Nasdaq à 03 h 06, achat or à 06 h 26, achats Nasdaq à 06 h 56, 07 h 06 et 07 h 26.

Les trois variantes en euros affichent 15 calculs incomplets pour ces cinq candidats. La projection 1.1 ne transmet pas toutes les informations financières qu’exige son évaluateur. La correction du seul pas de quantité ne suffirait donc pas pour ces variantes. Sur les variantes théoriques hors conversion en euros, B a enregistré quatre entrées et quatre sorties perdantes, soit environ −4,047 R. D a enregistré trois entrées, deux pertes mesurables pour −2,017 R et une issue inconnue sur interruption du flux. R désigne le mouvement signé rapporté à la distance initiale au stop. La variante GPT reproduit D sans avis couvrant les cinq instants. Les variantes partagent des signaux, il ne faut pas additionner leurs résultats. Cet échantillon ne démontre ni l’avantage ni l’infériorité durable d’une stratégie.

## 5. Compte, contrats et autorité

Le journal V2 contient 37 événements sur la période. Une ouverture de séance, un retour en Observation à 20 h 55 min 28 s, quatre fiches CFD, trente attentes et une demande de niveau. Aucun changement de mode vers Manuel ou Automatique DÉMO, aucun événement de confirmation des capitaux ou d’hypothèses, aucun armement de plan, aucune réservation ou transmission V2. Le registre de protection ne comporte aucune opération ni aucun résultat sur cet intervalle.

De 20 h 55 min 28 s à 08 h 58 min 59 s, l’écart maximal entre deux relevés du compte est de 60,85 s. Les trois références `day_start`, `week_start` et `peak` valent toutes null à chacun des 721 relevés. Le champ `budget.trade` vaut zéro à chacun. Les capitaux observés sont stables, leur montant est omis. Deux relevés signalent aussi un rapprochement incomplet, à 02 h 39 min 26 s et 05 h 36 min 12 s. Cette régularité ne prouve pas une continuité parfaite des flux de marché.

| Fiche DÉMO à la connexion | Minimum | Pas de quantité | Distance publiée | Marge publiée | Valeur par point |
|---|---:|---|---:|---:|---|
| US Tech 100 IEN | 0,20 | Absent | 4,00 | 15 % | 1,00 USD |
| Or CEF | 0,10 | Absent | 1,00 | 7,5 % | 1,00 USD |
| France 40 IMF | 0,50 | Absent | 12,00 | 15 % | 1,00 EUR |
| Pétrole FWE3 APR-27 | 1,00 | Absent | 24,00 | 15 % | 1,00 EUR |

La taille minimale, le pas de quantité et la précision d’affichage du prix sont trois données distinctes. Les valeurs sont des observations de catalogue et ne démontrent pas les règles futures d’IG. La suggestion du capital du jour n’est pas enregistrée comme preuve tant qu’elle n’est pas confirmée. Ces traces ne permettent pas de déterminer ce qui était prérempli à l’écran. Le compte était déjà incomplet avant minuit. L’expiration quotidienne des hypothèses de coût ne suffit pas à expliquer la panne perçue.

## 6. Points à examiner avec GPT

1. **Rendre l’état de préparation immédiatement vérifiable.** Expliquer dès la connexion la différence entre préférence enregistrée et autorisation de séance. Afficher les données absentes par contrat ainsi que les causes d’échec de reconstitution des capitaux. Distinguer dans le journal suggestion disponible, suggestion impossible et confirmation utilisateur. Préserver une autorisation explicite.
2. **Choisir le rôle du Scanner.** Faut-il que les candidats techniques dédoublonnés déclenchent un examen GPT ciblé, ou que GPT soit seul à produire les plans ? Comparer les deux circuits hors ligne sur les mêmes clôtures et prix disponibles à l’instant considéré. Tracer le lien entre signal, dossier IA, réponse, plan et ticket, y compris les abstentions. Ne pas brancher directement les candidats historiques sur le courtier.
3. **Restaurer la qualité des données.** Distinguer les minutes manquantes des fermetures attestées. Évaluer la reprise de séries complètes sur le contrat exact. Vérifier la négociabilité du pétrole à échéance et la source du pas sur les quatre contrats. Aucune valeur inventée ni substitution d’EPIC.
4. **Auditer le transfert de la veille.** Pour chaque synthèse, compter articles observés, retenus, datés, écartés et joints avec le motif. Tester une publication datée pertinente, un événement futur, une correction de source et une période sans information directionnelle. Conserver la séparation entre fait daté et commentaire Web.
5. **Décider explicitement du périmètre nocturne.** Le programme surveille les cours pendant une période de dix heures sans nouvelle synthèse automatique. Comparer les horaires envisagés sur plusieurs séances avec les coûts, le délai de réponse et les périodes sans cotation. Ne tirer aucune conclusion de rentabilité de cette seule nuit.

**Recette proposée avant modification de stratégie.** Rejouer les huit cycles à horloge contrôlée. Reproduire les 19 blocages de données, les 12 attentes restantes et la demande de niveau. Séparément, utiliser un contrat fictif complet et un plan recevable pour produire un ticket simulé. Retirer successivement le pas, chaque référence, la cotation et la confirmation de séance. Vérifier le premier motif, l’absence d’envoi, l’absence de doublon après relance et le maintien de la protection du compte. Aucun assouplissement de seuil n’est nécessaire pour cette vérification.

## 7. Repères de code et portée des preuves

Chemins relatifs à [src/trading_ig_assistant](https://github.com/stephanerey/TradingIG/tree/cf5117e7deba7757e565e914ae46bc6265438e22/src/trading_ig_assistant) dans le commit du code.

| Sujet | Fichiers et lignes |
|---|---|
| Décision V2 et court-circuit de l’ancien Scanner | `ui/shell/decision_v2.py:32-58`, `app/qt_trading_workspace_controller.py:427,566-567` |
| Programmation et urgences | `services/session_preparation.py:157-178`, `app/qt_session_feed.py:200-245`, `app/qt_market_plans_controller.py:600-624,987-1015` |
| Constitution et vérification des plans | `v2/analysis_packet.py:65-124,490-580`, `v2/analysis.py:268-363,456-510,710-731` |
| Sources Web et date | `services/openai_web_research.py:124-139`, `adapters/openai_market_plans.py:327-346`, `adapters/openai_session_packet.py:144-148` |
| Séries, échéance et cotations indicatives | `services/price_minute_archive.py:21`, `app/projections/session_archive.py:240-289`, `services/session_history.py:190-242`, `app/qt_market_stream_controller.py:580-627` |
| Observation, plans et envoi | `v2/dealing.py:130,281-390,564-585`, `v2/runtime.py:813-851,1015-1044`, `ui/shell/decision_v2.py:486-533` |
| Capital, chiffrage et durée des données | `v2/capital.py:241-265`, `v2/references.py:146-230`, `v2/assumptions.py:185-199,219-237`, `v2/runtime.py:417-468,550-610`, `v2/risk.py:110-117,261-290` |
| Comparateurs indépendants | `v2/benchmark.py:197-270,523-641`, `services/intraday_signal.py:195-225`, `app/projections/intraday_money.py:29-92`, `services/intraday_money.py:114-165` |

### Contrôle du code publié

Le contenu du commit de code a été extrait dans un répertoire isolé. Le lanceur `scripts/recette_20261223.py --all`, avec profil temporaire et réseau bloqué, a exécuté **2 873 tests réussis en 259,38 s**. Ruff a validé les sources, les tests et le lanceur. Cette vérification couvre les scénarios automatisés du dépôt. La preuve du fonctionnement de la nuit repose sur les journaux décrits ci-dessous.

### Méthode de contrôle

Bases ouvertes en lecture seule avec `mode=ro` et `PRAGMA query_only=ON`. Bornes UTC semi-ouvertes `[2026-12-23T19:55:09Z, 2026-12-24T08:00:00Z[`. Les horodatages du rapport sont affichés à la seconde, sans arrondir les mesures avant agrégation. Pour les M1 du flux CHART, les dates sont celles de l’ouverture des bougies BID clôturées. Pour le diagnostic de décision, utiliser le dossier déjà transmis à son heure de constitution. Aucune reconstitution à partir de prix postérieurs.

- `journal_events` comporte 17 669 lignes sur la période. Compter les appels à partir de `openai_request_activity.status = started`, vérifier les fins avec `validation = VALID`. Lire les résultats dans `market_plan_cycle` et `market_indicators_v2` et les sources dans `market_watch_poll`.
- Pour le Scanner, prendre les deux événements `technical_analysis_evaluated` et `technical_analysis_skipped`, grouper les candidats par instrument, horodatage et sens. Pour la V2, distinguer `cycle`, `v2_health_events` et `protection_log`. Limiter les relevés de capital au mode exact du compte sans les suffixes des comparateurs. Pour le témoin technique, dédoublonner les décisions par identifiant de scénario.
- Pour Intraday 1.1, distinguer préchargement, collecte, évaluation M5, relecture du prix et variantes. Les nombres de lignes, d’instants et de scénarios ne sont pas interchangeables.
- Le code, les tests et les éléments anonymisés de recette sont publiés. Les bases utilisateur, montants du compte, identifiants, réglages, journaux bruts et archives d’opérations restent sur le poste. Une relecture indépendante de toute la nuit nécessite ces données locales. L’historique distant IG n’a pas été interrogé. Ce rapport ne certifie pas l’absence d’opérations réalisées indépendamment de l’application.

Aucune modification de la stratégie, de l’autorisation ou des paramètres n’a été effectuée pendant cet audit. Aucun ordre ni appel IA payant n’a été émis par les contrôles. La session en cours a été laissée ouverte.
