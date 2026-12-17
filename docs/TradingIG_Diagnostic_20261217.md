# TradingIG — Diagnostic du 17 décembre 2026 à 22 h 53

**Le premier blocage observé est dans la sélection du Scanner, avant la création du ticket.** Le 17 décembre à Paris, 9 221 signaux d’achat ou de vente ont été enregistrés. Pour 8 874 d’entre eux, le Scanner ne pouvait pas calculer son classement. Les 347 autres ont tous obtenu moins de 75/100. Le journal contient **zéro candidat, zéro proposition et zéro tentative d’ordre IG** ce jour-là.

| Question | Ce que les traces permettent de conclure |
|---|---|
| Pourquoi les avis IA sont-ils vides ? | La colonne lit la synthèse des Plans. La seule synthèse validée, manuelle à 14 h 38, a produit trois attentes et deux refus au prix courant. Sa fenêtre d’affichage était passée. La veille automatique a consommé le solde du plafond partagé à 14 h 45 selon le réglage observé. |
| Comment le France 40 peut-il avoir 100 et ne rien proposer ? | À 22 h 52 min 03 s, 100 est la note technique et 72,06 le classement pondéré. Le spread de 4,00 points dépasse le gain brut de 1,901630 point. À 22 h 53 min 04 s, les trois stratégies sont sans direction. Les cinq valeurs rapportées à l’écran ne forment pas une évaluation unique. |
| Les favoris ont-ils réellement été analysés ? | Du début de la fenêtre du soir à la reprise suivante, les quatre favoris totalisent 421 signaux directionnels. Les 313 signaux hors France 40 ont tous un coût non qualifié. Les 108 du France 40 ont un classement inférieur au seuil. Les trois références supplémentaires apportent 304 signaux, tous sans coût complet. |
| Pourquoi des plans actifs sans proposition ? | 56 plans techniques distincts sont passés à l’état actif dans la journée. Le contrôleur d’ouverture automatique ne lit pas ces plans. Il attend un candidat du Scanner. |
| IG a-t-il refusé les ordres ? | Aucune tentative locale ce jour-là. Les vérifications finales de capacité et de risque d’un ticket ne sont pas atteintes par ce chemin. Aucun diagnostic à distance du compte IG n’est déduit de cette absence. |

**Périmètre des preuves.** Le travail local a d’abord été sauvegardé et publié sur la branche `docs/gui-v2-prd` dans le commit `a875955b06946e434378c5c35ce1b15544ad9e25`. Les références de code ci-dessous visent cette révision. La base ne conserve pas l’empreinte du code chargé en mémoire à chaque session. Des versions et formats de journal différents se sont succédé le 17. Les calculs enregistrés priment pour décrire le passé, le code sauvegardé sert à expliquer le fonctionnement examiné.

Le fichier `TradingIG_Diagnostic_20261217.py` n’a pas été trouvé dans le projet ni dans les emplacements locaux de dépôt et de téléchargement examinés. L’analyse équivalente a donc été menée directement sur SQLite en lecture seule et sur les journaux locaux, avec recalculs hors ligne. **Aucun ordre ni appel IG ou IA n’a été lancé par le diagnostic.** Aucune modification de stratégie, de seuil, de préférence ni de donnée du compte. Les appels antérieurs décrits ici sont ceux de TradingIG.

Le relevé s’arrête au 18 décembre à 00 h 00 à Paris, borne exclue. Cela couvre tout l’historique disponible au terme de la journée étudiée. Le journal contient 139 276 événements entre le 8 décembre à 12 h 19 et le 17 à 23 h 59 à Paris, dont 43 720 le 17. Les bougies LIVE les plus anciennes remontent au 8 à 12 h 07. Les bougies DEMO commencent le 8 à 15 h 32. Les identifiants de contrat sont conservés pour permettre la vérification. Les comptes, références de requêtes, soldes, identifiants personnels, chemins locaux et contenus bruts de transport sont omis.

**Lecture du rapport.** [1. IA et veille](#ia) · [2. France 40](#france40) · [3. Statistiques et résolutions](#statistiques) · [4. Architecture](#architecture) · [5. Reproduction et limites](#reproduction)

<a id="ia"></a>

## 1. IA et veille du 17 décembre 2026

**Une seule analyse des cinq marchés a abouti.** Lancée manuellement depuis TradingIG, elle a produit trois décisions d’attente et deux refus au prix courant. Aucun scénario IA n’a été retenu comme plan exploitable. Les neuf demandes automatiques de veille avaient un autre objet, la qualification de titres d’actualité pour un marché donné.

Toutes les heures ci-dessous sont celles de Paris (UTC+1). La fenêtre couvre le 17 décembre de minuit à minuit, soit du 16 à 23 h UTC inclus au 17 à 23 h UTC exclu. Les journaux locaux ont été relus en lecture seule. La journée couvre plusieurs sessions et deux formats de journalisation.

### 1.1. Pourquoi la colonne « Avis IA » reste vide

**Cette colonne affiche le résultat des Plans de marché pour le marché sélectionné.** L’écran cherche la ligne du marché et lit `plan.opinion` dans [`ui/pages/daily_workspace.py:268-301`](../src/trading_ig_assistant/ui/pages/daily_workspace.py#L268-L301). Le présentateur prend ses scénarios dans `controller.analysis.plans`, puis calcule l’avis dans [`ui/pages/market_plans_presenter.py:190-207,295-306,543,605`](../src/trading_ig_assistant/ui/pages/market_plans_presenter.py#L190-L207). Sans ligne, sans analyse ou sans scénario, il affiche un tiret. Une attente ou un refus encore visible donnerait au contraire « Attendre » ou « Écarté au prix ». Une réponse de classification des titres, une recherche Web seule ou un plan technique actif ne remplit jamais ce champ.

La synthèse manuelle de 14 h 38 pouvait donc fournir cinq avis temporaires, même sans plan retenu. Sans hypothèse conservée, le contrôleur efface l’analyse une fois les 15 minutes écoulées, ou plus tôt en cas de réinitialisation de session. Voir [`app/qt_market_plans_controller.py:375-377,678-684,716-733`](../src/trading_ig_assistant/app/qt_market_plans_controller.py#L375-L377). **Entre 21 h 04 et 23 h 32 min 48 s, les 497 lectures de sources et les 192 révisions de plans techniques ne s’accompagnent d’aucune nouvelle demande OpenAI ni synthèse IA.** Le compteur automatique n’avait plus les deux unités requises pour relancer les Plans selon le réglage disponible. Le journal ne détaille pas chaque passage du minuteur. Il établit l’absence de nouveau résultat à afficher.

### 1.2. Ce qui s’est passé à 22 h 53

- De 22 h 53 min 00 s à 22 h 53 min 04 s, le Scanner a produit 18 évaluations sur six contrats. Toutes étaient sans direction et classées sans transaction.
- À 22 h 53 min 05 s, la lecture du flux Census a relevé quatre éléments, dont deux marqués utiles pour le US Tech 100. Ce compteur mesure la pertinence pour le marché. Il ne prouve ni le sens d’un mouvement ni une demande d’analyse IA.
- À 22 h 53 min 37 s puis 22 h 53 min 58 s, les recherches Tavily sur Trump puis Musk ont abouti. Chacune a consommé un crédit et retourné zéro élément recensé. Les traces du journal texte concordent avec les compteurs SQLite.
- Aucun début ni retour d’appel OpenAI, aucune synthèse Plans à cette minute. La dernière synthèse reçue remontait à 14 h 38. La tentative suivante de recherche pour les Plans, à 23 h 33, n’a obtenu aucune réponse.

### 1.3. Les 14 tentatives OpenAI enregistrées par TradingIG

Les 34 écritures d’activité correspondent à 14 débuts de requête, 14 issues de transport et 6 compléments de validation. L’appariement interne par tentative donne 12 réponses réseau et 2 échecs. Une réponse réseau peut être incomplète. Les durées marquées ≈ sont calculées sur les horodatages du format ancien. Les autres sont les durées mesurées du transport, arrondies à la milliseconde.

| Début | Fin | Déclenchement et objet | Durée (s) | Résultat observé |
|---|---|---|---:|---|
| 00:50:53 | 00:50:56 | Veille automatique, or | ≈ 3,752 | Réponse, validation non tracée |
| 01:00:13 | 01:00:15 | Veille automatique, or | ≈ 2,500 | Réponse, validation non tracée |
| 08:03:08 | 08:03:13 | Veille automatique, or | ≈ 4,777 | Réponse, validation non tracée |
| 08:42:47 | 08:43:47 | Plans, recherche Web, origine non tracée | ≈ 60,097 | Échec réseau, cause précise inconnue |
| 08:51:42 | 08:51:45 | Veille automatique, France 40 | ≈ 2,071 | Réponse, validation non tracée |
| 11:01:09 | 11:01:13 | Veille automatique, France 40 | ≈ 4,680 | Réponse, validation non tracée |
| 11:06:24 | 11:06:27 | Veille automatique, Allemagne 40 | ≈ 2,643 | Réponse, validation non tracée |
| 13:03:09 | 13:03:13 | Veille automatique, or | ≈ 4,674 | Réponse, validation non tracée |
| 13:50:51 | 13:50:54 | Veille automatique, or | 3,359 | Réponse validée |
| 13:52:38 | 13:54:22 | Plans manuel, recherche Web | 104,125 | Réponse incomplète, limite de sortie atteinte |
| 14:35:57 | 14:37:41 | Plans manuel, recherche Web | 103,672 | Réponse validée |
| 14:37:41 | 14:38:17 | Même cycle, synthèse structurée | 36,140 | Réponse validée, cinq scénarios |
| 14:45:47 | 14:45:49 | Veille automatique, France 40 | 1,984 | Réponse validée |
| 23:33:11 | 23:35:01 | Plans manuel, recherche Web | 110,110 | Délai de 110 s dépassé, aucune réponse |

**Veille.** Le modèle enregistré est `gpt-6-luna`. Cinq demandes portent sur l’or, trois sur le France 40 et une sur l’Allemagne 40. Aucun appel de veille propre au pétrole ou au US Tech 100 n’est enregistré. Le code actuel fournit jusqu’à six titres avec leur source, catégorie, portée et dates, avec un plafond de 600 jetons de sortie. Une validation technique ne garantit aucune orientation exploitable. La validité est limitée à une heure depuis la préparation, parfois moins selon les publications.

**Plans.** Le modèle enregistré est `gpt-6.3-astra`. Chacune des quatre recherches Web visait les cinq marchés. Seule la recherche de 14 h 35 a été suivie d’une synthèse. Le code de recherche demande les facteurs financiers, macroéconomiques et géopolitiques récents, haussiers et baissiers, les échéances, risques et sources. Il impose la recherche Web avec au plus quatre appels d’outil et 6 000 jetons de sortie. La synthèse suivante envoie un dossier actualisé, le résumé des recherches et les sources à un schéma JSON strict. Son plafond dans le code est aussi de 6 000 jetons. Ces limites ne mesurent pas la consommation réelle. L’échec de 13 h 54 correspond à cette catégorie de limite, distincte du budget quotidien et du délai réseau.

**Transport et validation.** Les cinq réponses du format récent comportent une référence du fournisseur, écartée de ce rapport. Quatre reçoivent la validation `VALID` et une `OUTPUT_LIMIT`. Le sixième essai récent finit en `TIMEOUT`. Les plafonds de transport enregistrés sont de 30 s pour les deux classifications récentes, 110 s pour les trois recherches récentes et 60 s pour la synthèse. Sept réponses de l’ancien format restent sans statut de validation. Les 14 débuts de transport ne permettent pas d’affirmer que les 14 requêtes ont été traitées par le fournisseur. Les deux sans réponse restent indéterminées de ce point de vue.

**Limites de la preuve.** « Manuel » désigne le lancement du cycle depuis TradingIG. Le logiciel compose le dossier et les consignes. Aucune saisie libre par l’utilisateur n’est établie. Les requêtes faites directement dans ChatGPT ou un autre outil externe sont hors champ. Le journal d’activité conserve les métadonnées. Il ne permet de reconstituer ni les corps complets du transport, ni les jetons facturés, ni le tarif effectif. Aucun résultat de contexte global n’est daté de la journée dans `market_ai_analyses` et `historical_market_contexts`. La synthèse Plans est enregistrée séparément.

### 1.4. Budget automatique et tentatives sans envoi

Le réglage local observé en fin de journée est de **10 unités par jour UTC** pour la veille et les Plans automatiques réunis. Les deux fonctions sont activées à cet instant. L’historique exhaustif des réglages n’est pas journalisé. La reconstruction ci-dessous applique ce plafond aux réservations observées.

| Heure de Paris | Événement | Cumul du 17 UTC |
|---|---|---:|
| 00:50 | Une réservation relevant du 16 UTC | 0 |
| 01:00 à 08:03 | Deux réservations de veille | 2 |
| 08:42 | Deux unités réservées au même instant, une seule requête Web observée, aucune restitution enregistrée | 4 |
| 08:51 à 13:50 | Cinq réservations de veille | 9 |
| 13:52:20 | Cycle automatique Plans interrompu après 0,312 s, zéro envoi | 9 |
| 14:45:47 | Dernière unité pour la veille France 40 | 10 |

Il y a donc 11 unités sur la journée de Paris, dont 10 imputées au 17 UTC. À 13 h 52, une seule unité restait disponible pour deux requêtes nécessaires. Le délai partagé de cinq minutes depuis 13 h 50 n’était pas non plus écoulé. La fonction de budget teste d’abord la capacité restante. Le cycle atteste zéro envoi, sans consigner le motif interne exact. À 08 h 42, les deux réservations coïncident avec la recherche Web mais le format ancien ne prouve pas l’origine du lancement. La version examinée prévoit la restitution des phases non utilisées. Aucune restitution n’apparaît ce jour-là. Le [constat antérieur sur la version 1.0.0](codex/tasks/2026-12-17_plans-v2/findings.md#L7-L13) décrit une réservation commune aux deux modes et un délai de 60 s. La durée de 08 h 42 est compatible avec ce délai, sans prouver qu’il a été la cause de l’échec.

Les cycles manuels de l’application ne passent pas par la réservation automatique. Cela explique que la tentative manuelle de 23 h 33 ait pu démarrer après épuisement du budget automatique. Le renouvellement quotidien suivant tombe le 18 à 01 h 00 à Paris. Les quatre bilans de cycle disponibles couvrent le cycle automatique sans envoi, puis trois cycles manuels de 104,219 s, 139,937 s et 110,156 s. Aucun bilan de cycle n’est disponible pour 08 h 42.

**Collecte hors OpenAI.** Les 4 837 lectures de sources de la journée se répartissent en 3 523 disponibles, 758 partielles et 556 indisponibles. Il s’agit d’opérations de collecte répétées, pas de 4 837 actualités uniques.

**Tavily dispose de son propre budget.** Sur la journée locale, 24 lectures Trump et 24 lectures Musk ont consommé 48 crédits. Les compteurs de collecte totalisent deux éléments Trump et six Musk, aucun marqué utile. Ce sont des observations cumulées qui peuvent se répéter. Aucune lecture du connecteur direct X n’est enregistrée. Le compteur local de recherche externe indique 46 crédits pour le 17 UTC et 249 sur le mois en cours. Les deux lectures antérieures à 01 h à Paris expliquent l’écart journalier. Le budget mensuel prévu par le code est de 704 crédits, avec un plafond de 900.

### 1.5. Pourquoi les cinq scénarios de 14 h 38 ne sont pas devenus des plans

Le dossier a été actualisé à 14:37:41 après la recherche Web. Les cinq marchés étaient indiqués négociables, avec des cotations non différées âgées de 0,08 à 0,40 s à cet instant. La réponse structurée est arrivée environ 36 s plus tard. Le cycle complet prend 139,937 s pour une limite de 180 s. Le dossier final est enregistré comme reçu à temps. Il contient 25 références, soit 19 URL et 8 hôtes distincts. Trois références distinctes sont mobilisées dans les champs de preuve des scénarios.

| Marché | Biais | Horizon | Décision du modèle | Bougies M5 / H1 du dossier |
|---|---|---:|---|---:|
| France 40 | Haussier | 12 min | Attendre, événement prévu | 69 / 5 |
| Allemagne 40 | Haussier | 12 min | Attendre, événement prévu | 96 / 7 |
| Or au comptant | Haussier | 2 min | Écarter au prix observé | 174 / 13 |
| Pétrole US | Baissier | 7 min | Attendre | 164 / 13 |
| US Tech 100 | Baissier | 12 min | Écarter au prix observé | 178 / 14 |

Le US Tech 100 est désigné prioritaire pour l’analyse. Sa décision reste un refus au prix observé. Les données H1 étaient signalées insuffisantes sur les quatre autres marchés. **Les cinq motifs de non-conversion enregistrés sont exactement les trois attentes et les deux refus au prix.** Le convertisseur s’arrête sur ces décisions avant les contrôles de déclenchement et de géométrie. Aucune hypothèse IA n’a donc été créée puis perdue par expiration. Sans hypothèse conservée, le code retire la priorité et l’analyse après 15 minutes, soit vers 14 h 53 min 17 s si la session reste ouverte.

Sur la journée, **3 331** révisions de plans sont toutes d’origine technique. Les **181** expirations enregistrées concernent cette activité locale. Sur **9 221** évaluations directionnelles du Scanner, **1 457** portent la trace d’une veille neutre DEMO et **aucune** ne porte de preuve de note d’actualité directionnelle. Les Plans consultatifs et le Scanner ont deux voies distinctes. Une recommandation Plans ne crée pas directement un ordre. La création d’une proposition à partir du Scanner exige un signal classé candidat.

### 1.6. Repères pour vérifier dans le code

Chemins relatifs à `src/trading_ig_assistant/`, lignes de la version examinée.

| Point contrôlé | Fichiers et lignes |
|---|---|
| Nature des appels, distinction envoi, réponse, validation, contenu persisté | [`ui/shell/main_window_v2.py:1167-1181`](../src/trading_ig_assistant/ui/shell/main_window_v2.py#L1167-L1181), [`services/openai_activity.py:139-203,264-298`](../src/trading_ig_assistant/services/openai_activity.py#L139-L203) |
| Choix du marché de veille, durée de validité et données transmises | [`app/qt_market_watch_controller.py:167-215`](../src/trading_ig_assistant/app/qt_market_watch_controller.py#L167-L215), [`services/market_news_analysis.py:35-41,231-248,362-380`](../src/trading_ig_assistant/services/market_news_analysis.py#L35-L41) |
| Budget UTC, délai et restitution | [`services/market_news_automation.py:20-24,53-67,116-146,158-184`](../src/trading_ig_assistant/services/market_news_automation.py#L20-L24), [`domain/trading_preferences.py:20-27`](../src/trading_ig_assistant/domain/trading_preferences.py#L20-L27), [`app/qt_market_plans_controller.py:254-291,400-407`](../src/trading_ig_assistant/app/qt_market_plans_controller.py#L254-L291) |
| Recherches Web, dossier actualisé et chronométrage | [`services/openai_web_research.py:55-75,100-104`](../src/trading_ig_assistant/services/openai_web_research.py#L55-L75), [`adapters/openai_market_plans.py:150-176,189-220,245-263,299-305`](../src/trading_ig_assistant/adapters/openai_market_plans.py#L150-L176), [`app/qt_market_plans_controller.py:1048-1104,1110-1191`](../src/trading_ig_assistant/app/qt_market_plans_controller.py#L1048-L1104) |
| Décisions convertibles et expiration | [`app/projections/market_plan_recommendation.py:46-69`](../src/trading_ig_assistant/app/projections/market_plan_recommendation.py#L46-L69), [`app/qt_market_plans_controller.py:85-87,716-733,1148-1165`](../src/trading_ig_assistant/app/qt_market_plans_controller.py#L85-L87) |
| Veille neutre et seuil d’entrée dans les propositions | [`app/qt_scanner_session_controller.py:571-604`](../src/trading_ig_assistant/app/qt_scanner_session_controller.py#L571-L604), [`app/qt_trading_workspace_controller.py:543-560`](../src/trading_ig_assistant/app/qt_trading_workspace_controller.py#L543-L560) |
| Sources sociales et budget indépendant | [`services/market_watch_service.py:393-422`](../src/trading_ig_assistant/services/market_watch_service.py#L393-L422), [`adapters/market_watch_discovery.py:61-78,118-156`](../src/trading_ig_assistant/adapters/market_watch_discovery.py#L61-L78), [`services/research_quota_service.py:26-32,64-85,126-144`](../src/trading_ig_assistant/services/research_quota_service.py#L26-L32) |

<a id="france40"></a>

## 2. France 40 au comptant, 17 décembre 2026 à 22 h 53 à Paris

**Le Scanner a bien détecté des ventes avant et après 22 h 53. Aucune n’a atteint le seuil de candidature.** À 22 h 52, deux stratégies concordaient à 72,06/100. Le spread de 4,00 points représentait 210,35 % du gain brut visé. À 22 h 53 min 04 s, après la clôture M1 suivante, les trois stratégies avaient perdu leur direction. En parallèle, les deux plans de marché attendaient encore un retour sur leur propre niveau. Le journal local ne montre aucune tentative d’envoi à IG dans cette séquence.

### 2.1. Ce que voit le Scanner, minute par minute

Le contrat est le CFD France 40 au comptant `IX.D.CAC.IMF.IP` en DEMO, libellé en EUR. Les heures du tableau sont celles des évaluations à Paris, soit UTC + 1 h. Les trois prix sont les clôtures archivées de la minute **précédente**, dans l’ordre vente (BID), milieu (MID), achat (ASK). Seul le BID sert au calcul technique. L’ATR 14 mesure ici l’amplitude lissée de bougies d’une minute, en points.

| Évaluation | BID / MID / ASK | ATR 14 M1 | Signaux directionnels | Classement | Coût / gain brut |
|---|---|---:|---|---:|---:|
| 22:50:02 | 8 067,60 / 8 069,60 / 8 071,60 | 0,9868 | Vente tendance | 63,24 | 213,34 % |
| 22:51:02 | 8 067,90 / 8 069,90 / 8 071,90 | 1,0163 | Vente tendance | 63,24 | 207,15 % |
| 22:52:03 | 8 067,60 / 8 069,60 / 8 071,60 | 1,0009 | Vente repli et tendance | 72,06 | 210,35 % |
| **22:53:04** | **8 068,50 / 8 070,50 / 8 072,50** | **1,0365** | **Aucun** | — | — |
| 22:54:01 | 8 067,80 / 8 069,80 / 8 071,80 | 1,0125 | Vente repli | 63,24 | 207,93 % |
| 22:55:01 | 8 067,60 / 8 069,60 / 8 071,60 | 0,9830 | Vente repli | 63,24 | 214,16 % |
| 22:56:04 | 8 067,10 / 8 069,10 / 8 071,10 | 0,9628 | Vente repli et tendance | 72,06 | 218,66 % |
| 22:57:02 | 8 066,10 / 8 068,10 / 8 070,10 | 0,9797 | Vente tendance | 63,24 | 214,88 % |
| 22:58:01 | 8 064,90 / 8 066,90 / 8 068,90 | 1,0098 | Aucun, tendance trop étendue | — | — |
| 22:59:01 | 8 063,60 / 8 065,60 / 8 067,60 | 1,0376 | Vente cassure | 63,24 | 202,89 % |

Sur les 30 évaluations, 10 signaux de vente répartis sur 8 minutes sont classés en surveillance (`watch`), les 20 autres sont sans direction (`flat`, `no_trade`). Les deux signaux vendeurs de 22 h 52 décrivent la même géométrie. Le tri du Scanner départage les ex æquo par identifiant de signal, ce qui donne ici la priorité au repli (`pullback`). Il n’en résulte pas deux propositions.

### 2.2. Pourquoi l’état change à 22 h 53

Les deux signaux de vente horodatés 22 h 52 ont une échéance nominale à 22 h 57. Leur classement peut donc encore être visible comme dernière évaluation pendant les premières secondes de 22 h 53. **Une durée de validité de cinq minutes ne fige pas la recommandation pendant cinq minutes.** La nouvelle évaluation journalisée à 22 h 53 min 04,044 s porte sur 109 bougies M1 consécutives clôturées. Elle exclut la bougie qui vient de commencer. Les trois stratégies sont prêtes et concluent chacune à une absence de signal.

| Stratégie | Vérification à la clôture BID 8 068,50 | Motif journalisé |
|---|---|---|
| Suivi de tendance | EMA 9 à 8 067,4916 sous l’EMA 21 à 8 067,8822, mais pente de l’EMA 21 positive de 0,0455 sur trois bougies. Les deux critères divergent. | `TREND_NOT_ALIGNED` |
| Repli | RSI 14 à 51,71 et écart à l’EMA 9 de 0,973 ATR. La clôture remonte de 8 067,60 à 8 068,50 au-dessus de l’EMA 21, alors que l’EMA rapide reste en dessous. | `TREND_OR_STRUCTURE_INVALID` |
| Cassure | Support à 8 065,10, résistance à 8 070,00 et marge de 0,25 ATR, soit 0,2591 point. Il faudrait une clôture au plus à 8 064,8409 ou au moins à 8 070,2591. | `NO_CONFIRMED_BREAKOUT` |

Les deux cours demandés sont archivés à 22 h 53 min 00,074 s pour le BID et 22 h 53 min 00,084 s pour l’ASK. L’évaluation précédente était enregistrée à 22 h 52 min 03,076 s. La nouvelle arrive environ quatre secondes après l’archivage des prix. Le tableau de l’espace de travail lit les prix du produit séparément du texte technique dans [`ui/pages/daily_workspace.py:268-301`](../src/trading_ig_assistant/ui/pages/daily_workspace.py#L268-L301). Cette séparation rend plausible la coexistence transitoire d’un nouveau prix et de l’ancienne évaluation. Le prix a pu se répéter à d’autres instants.

La bougie **étiquetée 22 h 53** ne sera connue en entier qu’à 22 h 54. Sa clôture BID à 8 067,80 redonne alors une vente sur repli. La chronologie du journal ne permet pas de dater à la milliseconde le rafraîchissement de l’écran. Un ancien état affiché ne constitue pas à lui seul une preuve de blocage de l’interface.

### 2.3. Ce que vaut la vente de 22 h 52

Le profil journalisé `scanner-preview-v1-unvalidated` fixe la zone à ±0,10 ATR autour de la clôture, l’invalidation à 1 ATR et l’objectif à 2 ATR. Pour une vente, le Scanner évalue le cas prudent à la borne **basse** de la zone BID. L’ATR 14 enregistré à 22 h 52 vaut `1.000857921909844290650837399` point. Pour un BID de clôture B et cet ATR A, les bornes sont B ± 0,10 A, l’invalidation B + A et la cible B − 2 A. Le gain prudent vaut donc 1,90 A. Le rapport enregistré est `100 × 4 / (1.90 × A) = 210.3458554714198125907511283` %, arrondi à 210,35 %. À 22 h 53 le nouvel ATR est `1.036510927487712555604349014`, sans vente confirmée à laquelle appliquer la formule.

| Élément | Valeur |
|---|---:|
| Zone d’entrée BID | 8 067,499914 à 8 067,700086 |
| Invalidation technique BID | 8 068,600858 |
| Objectif technique BID | 8 065,598284 |
| Risque brut depuis la borne basse | 1,100944 point |
| Gain brut depuis la borne basse | 1,901630 point |
| Rapport gain / risque brut | 1,7273 |
| Spread et commission aller-retour retenus | 4,00 + 0,00 points |
| Gain à l’objectif après ce coût | **−2,098370 points** |
| Perte à l’invalidation avec ce coût | **−5,100944 points** |

Le prix « Vente » du graphique est le BID auquel on pourrait vendre. Le prix « Achat » est l’ASK auquel on pourrait racheter. Le MID est leur moyenne. Ces trois cours ne constituent pas la zone d’entrée. Si le spread restait à 4,00 points, lorsque le BID toucherait l’objectif, le rachat se ferait à un ASK de 8 069,598284. Depuis la borne basse, le résultat resterait donc négatif. Même à la borne haute, le gain brut de 2,101802 points ne couvrirait pas le spread. À 22 h 53, le dernier BID clôturé à 8 068,50 est déjà 0,799914 point au-dessus de l’ancienne zone. Le plus haut de la bougie clôturée à 22 h 53, 8 069,10, dépasse aussi l’invalidation technique. Le journal ne dit pas qu’un stop a été placé.

La valeur journalisée est de **1,00 € par point par unité**. Pour une quantité hypothétique `q`, le gain brut serait de **1,90 × q €**, le coût de **4,00 × q €**, le solde à l’objectif de **−2,10 × q €** et le résultat à l’invalidation de **−5,10 × q €**. Les coefficients sont arrondis pour la lecture. Aucun ticket ne prouve de quantité, de risque en pourcentage du portefeuille ni de résultat réalisé. Cette estimation conserve les niveaux graphiques BID et un spread constant, hors glissement. Un éventuel ticket aurait dû recontrôler le cours exécutable, les distances, les arrondis et les règles du contrat.

La baisse visible ensuite ne prouve pas qu’une vente aurait été gagnante. Le BID clôture à 8 064,90 à 22 h 58, sous la cible technique, mais l’ASK clôture encore à 8 068,90. Le mouvement vient après le dépassement de l’invalidation et après l’échéance nominale de 22 h 57. Les bougies ne restituent pas chaque cotation ni un prix de remplissage.

### 2.4. D’où viennent les scores et l’absence de ticket

| Composante | Poids actif en présence d’une vente | Deux stratégies alignées à 22 h 52 | Une seule à 22 h 54 |
|---|---:|---:|---:|
| Technique | 30 | 100 | 75 |
| Contexte de veille neutre | 0 | 50 | 50 |
| Gain / risque brut | 20 | 50 | 50 |
| Risque de marché normal | 15 | 75 | 75 |
| Coût d’exécution | 10 | 0 | 0 |
| Qualité des données | 10 | 100 | 100 |

À 22 h 52, la technique apporte 35,2941 points, le rapport gain / risque 11,7647, le risque de marché 13,2353 et la qualité 11,7647. Le contexte et le coût apportent chacun zéro point. Le total est arrondi une seule fois après la sommation.

La veille qualifiée de neutre (`NEWS_NEUTRAL`) retire les 15 points de pondération du contexte. Le dénominateur est donc 85. À 22 h 52, le calcul donne (3 000 + 1 000 + 1 125 + 0 + 1 000) / 85 = **72,06**. À 22 h 54 il donne 5 375 / 85 = **63,24**. Ces classements sont sous le seuil de candidature de 75,00 et au-dessus du seuil de surveillance de 60,00 relevés dans la configuration. Les décisions `watch` sont conservées dans le journal. Le coût supérieur à 20 % du gain brut vaut zéro sur sa composante, sans veto indépendant. Le contexte neutre n’a donc pas bloqué ces ventes.

À 22 h 53, la technique vaut 50, la qualité 100 et le risque de marché 75. Leurs poids sont 30, 10 et 15. Le contexte, le rapport gain / risque et le coût n’ont pas de note, avec des poids de 15, 20 et 10. Il n’existe plus d’entrée ni de cible pour calculer le rendement et le coût relatif. La neutralisation de l’actualité ne s’applique pas aux signaux sans direction. Le classement reste absent et la décision est `no_trade`. Le spread est pourtant bien renseigné. La voie automatique du bureau ne transforme que les états `candidate` en idées à instruire, puis applique d’autres contrôles. Aucune des ventes recensées ne franchit cette première étape.

### 2.5. Les plans de marché au même instant

Les dernières révisions enregistrées avant 22 h 53 remontent à 22 h 50 min 09 s. Les plans sont techniques, conditionnels, sans déclencheur confirmé, contrat proposé ni calcul économique validé. Leur structure repose sur 21 bougies **M5** complètes, avec un ATR 14 de 4,063513 points. Ce chiffre est distinct de l’ATR M1 du Scanner.

| Plan de rebond | Zone BID | Niveau à retester en M1 | Invalidation BID | Cible BID |
|---|---|---:|---:|---:|
| Achat | 8 066,10 à 8 067,115878 | 8 066,10 | 8 062,036487 | 8 082,10 |
| Vente | 8 081,084122 à 8 082,10 | 8 082,10 | 8 086,163513 | 8 066,10 |

Pour l’achat, une bougie M1 postérieure à la création doit toucher le support puis clôturer au-dessus. La vente requiert le symétrique sur la résistance. Le cours doit également être dans la zone. Le plus bas BID des trois minutes achevées depuis la création est de 8 066,80 et le plus haut de 8 069,10. Aucun des deux niveaux n’est retesté. Même une incursion dans la zone d’achat ne suffit pas. Le motif reste `AWAIT_M1_CONFIRMATION`.

À 22 h 55 min 11 s, la structure d’achat change. À 22 h 56 min 58 s, le BID touche 8 066,10 avec un ASK de 8 070,10. Le plan de vente est écarté pour cible atteinte sans entrée (`MOVE_CONSUMED`). Ce résultat de suivi n’atteste aucun gain.

### 2.6. Contrôles de reproductibilité

Les contrôles ont été réalisés sur les archives locales en lecture seule (`mode=ro`, `PRAGMA query_only=ON`), sans connexion au courtier. Pour retrouver les résultats, sélectionner dans `journal_events` les événements `technical_analysis_evaluated` de `IX.D.CAC.IMF.IP` et les `market_plan_revision` de `FRANCE_40` du 17 décembre entre 21 h 50 UTC inclus et 22 h 00 UTC exclu pour le tableau. La vérification des événements suivants s’étend jusqu’à 22 h 55 UTC exclu. La dernière évaluation France 40 de cette fenêtre est à 21 h 59 min 01 s UTC. La dernière M1 archivée porte l’étiquette 21 h 59 UTC. Le journal des plans indique ensuite une référence indisponible à 22 h 02 UTC, sans prouver la cause de l’arrêt des cotations.

Dans `market_candles`, 116 M1 BID clôturées de 20 h 04 à 21 h 59 UTC inclus ont permis un recalcul indépendant en arithmétique décimale. Pour chaque évaluation, ne retenir que les bougies déjà terminées, puis recalculer les EMA, le RSI et l’ATR de Wilder sur le segment continu. Les valeurs d’indicateurs présentes dans les signaux ont été retrouvées, ainsi que les niveaux et les scores des dix ventes. L’agrégation des 105 M1 de 20 h 05 à 21 h 49 UTC en 21 M5 restitue les deux niveaux et l’ATR M5 des plans de 22 h 50.

Les références suivantes correspondent au commit `a875955` dans `src/trading_ig_assistant/`.

- [`services/scanner_preview_service.py` lignes 78 à 92](../src/trading_ig_assistant/services/scanner_preview_service.py#L78-L92) et 115 à 141, [`services/indicator_service.py` lignes 161 à 172](../src/trading_ig_assistant/services/indicator_service.py#L161-L172), 213 à 229 et 286 à 305, pour les bougies et les indicateurs.
- [`services/technical_strategy_service.py` lignes 153 à 170](../src/trading_ig_assistant/services/technical_strategy_service.py#L153-L170), 268 à 287, 418 à 461 et 602 à 630, pour les règles et la géométrie du signal.
- [`services/scanner_component_service.py` lignes 87 à 103](../src/trading_ig_assistant/services/scanner_component_service.py#L87-L103), 124 à 208, 326 à 343, 447 à 452, 491 à 500 et 536 à 551, puis [`services/setup_scoring_service.py` lignes 91 à 130](../src/trading_ig_assistant/services/setup_scoring_service.py#L91-L130), pour la pondération et les décisions.
- [`app/projections/scanner_projection.py` lignes 384](../src/trading_ig_assistant/app/projections/scanner_projection.py#L384) et 428 à 445, [`app/projections/scanner_observation.py` lignes 150 à 187](../src/trading_ig_assistant/app/projections/scanner_observation.py#L150-L187) et [`app/qt_trading_workspace_controller.py` lignes 558 à 560](../src/trading_ig_assistant/app/qt_trading_workspace_controller.py#L558-L560), pour la sélection et la transmission au bureau.
- [`services/market_plan_service.py` lignes 150 à 178](../src/trading_ig_assistant/services/market_plan_service.py#L150-L178), 296 à 316 et 368 à 432 pour les plans, puis lignes 443 à 464 pour les prix de sortie. [`services/manual_demo_execution.py` lignes 759 à 789](../src/trading_ig_assistant/services/manual_demo_execution.py#L759-L789) décrit les vérifications distinctes du ticket.

<a id="statistiques"></a>

## 3. Statistiques du Scanner et comparaison des résolutions

### 3.1. Ce qui a bloqué pendant la session du soir

La fenêtre de diagnostic est **21 h 04 à 23 h 32 min 48 s**, heure de Paris, borne finale exclue. Elle isole la séquence qui contient 22 h 53, avant la reprise suivante. Les bornes sont temporelles, sans hypothèse sur l’identité d’un processus. La première évaluation prête de cet intervalle est journalisée à 21 h 25 min 00 s. On compte 420 entrées non prêtes et 2 085 prêtes dans cet intervalle, dont 1 360 sans direction. Les **725 signaux directionnels** de cette fenêtre se répartissent en 155 achats et 570 ventes. Parmi eux, 274 obtiennent 100 en technique. Sur les 725, le risque de marché a toujours une note et la veille est qualifiée de neutre dans 620 cas. **617 classements restent impossibles faute de coût vérifié.** Les 108 classements complets appartiennent au France 40. Dans les 617 dossiers incomplets, 512 manquent uniquement de la note de coût et 105 manquent aussi d’une note de contexte. Les 725 signaux se regroupent en 588 couples minute et sens par contrat, ou 206 séquences par stratégie selon la définition de la section 3.2.

| Contrat | Achats | Ventes | Tech. 100 | Neutres | Coût manquant | Contexte manquant | Veto* | Surveillés | Candidats |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | 11 | 97 | 44 | 108 | 0 | 0 | 1 | 107 | 0 |
| Allemagne 40 | 7 | 98 | 42 | 0 | 105 | 105 | 1 | 0 | 0 |
| Or Spot | 18 | 78 | 30 | 96 | 96 | 0 | 0 | 0 | 0 |
| US Tech 100 · IFD | 31 | 98 | 46 | 129 | 129 | 0 | 1 | 0 | 0 |
| US Tech 100 · IEN | 31 | 97 | 46 | 128 | 128 | 0 | 0 | 0 | 0 |
| Pétrole · UEF | 23 | 47 | 34 | 70 | 70 | 0 | 1 | 0 | 0 |
| Pétrole · FWE3 | 34 | 55 | 32 | 89 | 89 | 0 | 0 | 0 | 0 |

\* Le veto d’une composante peut coexister avec des données manquantes. Les colonnes de contrôle se recoupent.

- **France 40.** 63 notes à 63,24 et 44 à 72,06 aboutissent à 107 surveillances. L’unique autre note, 42,65 à 21 h 25 min 12 s, cumule confirmation incomplète et discontinuité des données, avec veto. Pour chacun des 108 signaux, le coût dépasse 50 % du gain brut. Il en dépasse 100 % dans 52 cas. La médiane est 93,64 %. Le barème donne donc zéro pour les coûts dans les 108 cas.
- **Or et US Tech 100 IEN.** Les 96 et 128 signaux portent simultanément `CFD_CURRENCY_UNVERIFIED` et `CFD_FX_PAIR_UNVERIFIED`. Le produit journalisé indique USD. Pour l’or, il distingue la classe analytique `commodities` du type d’instrument `CURRENCIES`. Ce dernier ne figure pas directement dans les deux classes du tarif publié par le logiciel. La qualification effective d’une fiche complète reste à vérifier. Le code exige en plus des conditions d’exécution vérifiées et une conversion exploitable. Le catalogue tente la devise du compte puis la devise native. En l’absence de conditions qualifiées, le recours à `fx_lookup_currency` ne couvre que l’erreur d’unité de prix, pas celle de devise. La seule présence du libellé USD ne suffit donc pas à demander le flux de change par ce chemin. Le contenu brut de la fiche du courtier à cet instant n’est pas archivé dans le signal. Une cause précise telle que plusieurs devises par défaut reste une hypothèse.
- **Pétrole FWE3.** Les 89 signaux portent `CFD_PRICE_UNIT_UNVERIFIED` et `CFD_POINT_VALUE_MISSING`. Le spread existe, mais la relation entre unité de cotation et valeur d’un point n’est pas certifiée. La fiche est en EUR, échéance `JAN-27`. Même avec une unité validée, cette échéance sort de la règle de commission publiée, limitée dans le code aux échéances `-` et `DFB`.
- **Allemagne 40, pétrole UEF, US Tech 100 IFD.** Respectivement 105, 70 et 129 signaux portent `CFD_COMMISSION_UNVERIFIED`. Pour l’Allemagne, le contexte manque aussi dans les 105 cas. Le code ne déduit pas la gratuité d’un spread connu. Il exige un tarif configuré ou les preuves d’éligibilité du contrat exact suivi. Le motif ne permet pas à lui seul d’identifier la condition absente.

Les contrôles sont dans [`app/projections/catalogue.py:196-213,257-274`](../src/trading_ig_assistant/app/projections/catalogue.py#L196-L213), [`adapters/ig_manual_demo.py:993-1011,1053-1108`](../src/trading_ig_assistant/adapters/ig_manual_demo.py#L993-L1011), [`app/runtime/trading_runtime.py:332-364,419-435`](../src/trading_ig_assistant/app/runtime/trading_runtime.py#L332-L364), [`app/qt_scanner_session_controller.py:480-553`](../src/trading_ig_assistant/app/qt_scanner_session_controller.py#L480-L553) et [`services/cfd_commission.py:12-18,36-68`](../src/trading_ig_assistant/services/cfd_commission.py#L12-L18). Ce constat décrit les exigences du logiciel, sans conclusion sur le tarif réel du courtier.

**À la minute demandée**, six contrats ont chacun trois évaluations sans direction. Le pétrole UEF n’a pas d’évaluation à cette minute. Sa dernière M1 archivée porte l’étiquette 22 h 29, alors que le FWE3 a été évalué à 22 h 53 min 02 s. Les problèmes de coût expliquent l’élimination de signaux directionnels pendant la session. Ils ne transforment pas les 18 résultats sans direction de cette minute en signaux refusés.

### 3.2. Historique intégral et réévaluations

Du 8 au 17 décembre inclus, le rapprochement entre `journal_events` et `strategy_evaluations` donne **92 709 clés identiques**, aucune clé en surplus d’un côté et aucun doublon de signal dans les événements évalués ou ignorés. Sur 84 173 évaluations prêtes, 54 181 sont sans direction et **29 992** ont un sens, dont 15 431 achats et 14 561 ventes. Les 8 536 autres entrées ne sont pas prêtes. Les 54 entrées LIVE correspondent à deux options US Tech 100, 27 chacune, toutes non prêtes. Tous les signaux directionnels disponibles proviennent de DEMO.

L’unité principale est le triplet environnement, compte et `signal_id`. L’identifiant du signal combine stratégie, contrat et heure de génération. Le journal ignore une nouvelle écriture de la même clé. Il est donc impossible de compter les rafraîchissements en mémoire qui n’ont rien écrit, ou de récupérer les éventuels changements de coûts du même signal après sa première écriture. Une nouvelle minute crée une nouvelle clé, même si le mouvement se poursuit.

Trois comptages complémentaires évitent de confondre signaux et occasions indépendantes.

1. Le regroupement des stratégies par contrat, heure de génération et sens donne **24 541** occurrences. Les 5 451 signaux supplémentaires au niveau des stratégies se rapportent à une même minute de même sens sur le même contrat.
2. En regroupant aussi les variantes d’un même marché à heure et sens identiques, il reste **22 384** occurrences. Les deux contrats US Tech 100 coïncident 1 164 fois et les deux pétroles 993 fois. Ils conservent leurs prix et leurs contraintes propres.
3. En réunissant les minutes strictement consécutives du même contrat, même stratégie et même sens, on compte **8 358 séquences**. Ce décompte descriptif repart après une minute manquante. Il ne modifie aucune décision du programme.

| Marché | Signaux | Minutes et sens | Achats | Ventes | Sans trade | Surveillés | Candidats | Contexte absent | Risque absent | Coût absent |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | 7 578 | 6 278 | 3 369 | 4 209 | 7 182 | 396 | 0 | 7 181 | 6 709 | 4 284 |
| Allemagne 40 | 4 717 | 3 900 | 2 405 | 2 312 | 4 717 | 0 | 0 | 4 717 | 3 842 | 4 717 |
| Or Spot | 4 947 | 3 987 | 2 547 | 2 400 | 4 947 | 0 | 0 | 4 851 | 4 431 | 4 947 |
| US Tech 100 | 6 600 | 4 235 | 3 607 | 2 993 | 6 600 | 0 | 0 | 5 752 | 5 486 | 6 600 |
| Pétrole US | 6 150 | 3 984 | 3 503 | 2 647 | 6 150 | 0 | 0 | 5 984 | 5 469 | 6 150 |

« Surveillés » correspond à la décision `watch` du Scanner. Les trois dernières colonnes se recoupent. Le détail par contrat ci-dessous distingue les variantes. Une séquence est comptée séparément pour chaque stratégie.

| Marché | EPIC | Non prêts | Sans sens | Tendance | Repli | Cassure | Signaux | Minutes et sens | Séquences | Tech. 100 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | `IX.D.CAC.IMF.IP` | 5 044 | 13 961 | 5 694 | 1 216 | 668 | 7 578 | 6 278 | 2 086 | 2 599 |
| Allemagne 40 | `IX.D.DAX.IFMM.IP` | 954 | 8 879 | 3 478 | 783 | 456 | 4 717 | 3 900 | 1 335 | 1 633 |
| Or Spot | `CS.D.CFEGOLD.CEF.IP` | 558 | 8 610 | 3 662 | 939 | 346 | 4 947 | 3 987 | 1 389 | 1 919 |
| US Tech 100 · IFD | `IX.D.NASDAQ.IFD.IP` | 453 | 9 200 | 3 840 | 940 | 414 | 5 194 | 4 227 | 1 444 | 1 932 |
| US Tech 100 · IEN | `IX.D.NASDAQ.IEN.IP` | 411 | 2 581 | 1 064 | 218 | 124 | 1 406 | 1 172 | 377 | 468 |
| Pétrole · UEF | `CC.D.CL.UEF.IP` | 690 | 8 500 | 3 581 | 946 | 314 | 4 841 | 3 894 | 1 345 | 1 893 |
| Pétrole · FWE3 | `EN.D.CL.FWE3.IP` | 372 | 2 450 | 981 | 224 | 104 | 1 309 | 1 083 | 382 | 452 |

Les deux options LIVE non prêtes ne figurent pas dans ce détail. Les 29 992 signaux directionnels ont la même résolution M1, une seule combinaison de profils résolus et la même géométrie enregistrée. Ce constat ne garantit pas que les données annexes ni les versions de l’application étaient identiques toute la période.

Sources du décompte et de la déduplication dans [`services/technical_strategy_service.py:656-657`](../src/trading_ig_assistant/services/technical_strategy_service.py#L656-L657), [`services/technical_research_journal.py:159-204,230-295`](../src/trading_ig_assistant/services/technical_research_journal.py#L159-L204) et [`persistence/repositories.py:478-489,1184-1216`](../src/trading_ig_assistant/persistence/repositories.py#L478-L489).

### 3.3. Rejets, données absentes et veto

Les six premières colonnes de motifs et la colonne « Surveillés » sont **exclusives**. C signifie contexte manquant, R risque de marché non évalué, F coût d’exécution non calculé. La colonne « Veto seul » suppose les six notes présentes. Les deux dernières colonnes indiquent tous les veto techniques de qualité ou de risque, y compris ceux masqués par une donnée absente.

| Contrat | C + R + F | C + R | C + F | C seul | F seul | Veto seul | Surveillés | Qualité* | Risque critique* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | 4 284 | 2 425 | 0 | 472 | 0 | 1 | 396 | 3 699 | 49 |
| Allemagne 40 | 3 842 | 0 | 875 | 0 | 0 | 0 | 0 | 23 | 50 |
| Or Spot | 4 431 | 0 | 420 | 0 | 96 | 0 | 0 | 12 | 0 |
| US Tech 100 · IFD | 4 603 | 0 | 154 | 0 | 437 | 0 | 0 | 10 | 0 |
| US Tech 100 · IEN | 883 | 0 | 112 | 0 | 411 | 0 | 0 | 0 | 0 |
| Pétrole · UEF | 4 510 | 0 | 257 | 0 | 74 | 0 | 0 | 12 | 0 |
| Pétrole · FWE3 | 959 | 0 | 258 | 0 | 92 | 0 | 0 | 1 | 0 |
| Total | 23 512 | 2 425 | 2 076 | 472 | 1 110 | 1 | 396 | 3 757 | 99 |

Sur **29 595** classements incomplets, 28 485 manquent de contexte, 25 937 de risque de marché et 26 698 de coût. Le code vérifie les absences avant les veto. Il y a donc 3 856 signaux avec veto de composante, mais un seul motif final `COMPONENT_VETO` sur dossier complet. Il reste 396 surveillances. **Zéro candidat** sur la période, même parmi les 10 896 signaux notés 100 en technique. Huit signaux étaient déjà à échéance lors de leur inscription, quatre sur l’or et quatre sur le pétrole UEF. Ils restent comptés dans l’historique, sans prétendre qu’ils étaient exécutables.

À part, le journal signale 2 727 transitions vers un produit configuré absent, 2 728 retours de disponibilité et 1 239 échecs `STALE_HISTORY` liés à l’ancienneté de l’historique. Ces derniers se répartissent entre or (472), pétrole UEF (460), France 40 (275), Allemagne 40 (17) et US Tech 100 IFD (15). Le dernier remonte au 17 à 07 h 15 min 04 s. Ces événements ne sont ni des signaux ni des refus d’ordres.

**Journée du 17 uniquement.** Le total de 9 221 signaux se réduit à 7 589 occurrences contrat, minute et sens ou à 2 608 séquences par stratégie. Les 2 721 entrées non prêtes et les 16 990 sans direction sont exclues de ce tableau.

| Contrat | Signaux | Achats | Ventes | C abs. | R abs. | F abs. | Sans trade | Surveillés | Candidats |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | 949 | 448 | 501 | 602 | 436 | 0 | 603 | 346 | 0 |
| Allemagne 40 | 1 294 | 713 | 581 | 1 294 | 784 | 1 294 | 1 294 | 0 | 0 |
| Or Spot | 1 422 | 802 | 620 | 1 326 | 906 | 1 422 | 1 422 | 0 | 0 |
| US Tech 100 · IFD | 1 476 | 904 | 572 | 1 039 | 885 | 1 476 | 1 476 | 0 | 0 |
| US Tech 100 · IEN | 1 406 | 890 | 516 | 995 | 883 | 1 406 | 1 406 | 0 | 0 |
| Pétrole · UEF | 1 365 | 793 | 572 | 1 291 | 1 034 | 1 365 | 1 365 | 0 | 0 |
| Pétrole · FWE3 | 1 309 | 766 | 543 | 1 217 | 959 | 1 309 | 1 309 | 0 | 0 |

La distinction entre données manquantes, veto et seuils est codée dans [`services/setup_scoring_service.py:90-132`](../src/trading_ig_assistant/services/setup_scoring_service.py#L90-L132). Les notes de coût et de qualité sont définies dans [`services/scanner_component_service.py:171-257`](../src/trading_ig_assistant/services/scanner_component_service.py#L171-L257).

### 3.4. Distribution du coût rapporté au gain brut

Le dénominateur est la distance entre l’objectif et la borne prudente de la zone. La composante de coût contient un rapport non arrondi dans `execution_cost_percent`. Les valeurs ci-dessous sont en pourcentage du gain brut. Les quantiles sont calculés par interpolation linéaire au rang (n − 1) × p dans la série triée, avant présentation à deux décimales. Les deux dernières colonnes sont des effectifs.

**Coût complet au sens du Scanner.** Seul le France 40 dispose de cette mesure. Les 3 294 entrées comportent une commission par unité et par sens de zéro en EUR. Les 3 294 rapports concordent avec 100 × spread / gain brut à moins de 0,001 point de pourcentage. La valeur de point est explicitement inscrite dans 519 de ces traces, pas dans les 2 775 autres. Le coût considéré ici ne couvre pas tous les aléas d’une exécution.

| France 40 | n | Min | P10 | P25 | P50 | P75 | P90 | Max | > 20 % | > 100 % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Historique | 3 294 | 11,91 | 16,32 | 21,72 | 35,30 | 72,30 | 125,66 | 294,54 | 2 669 | 535 |
| Dont score complet | 397 | 15,04 | 22,45 | 37,30 | 69,59 | 85,28 | 127,80 | 218,66 | 371 | 52 |
| Dont surveillés | 396 | 15,04 | 22,45 | 37,13 | 69,58 | 85,32 | 127,80 | 218,66 | 370 | 52 |
| 17 décembre | 949 | 13,39 | 17,62 | 21,76 | 29,03 | 78,64 | 127,23 | 218,66 | 776 | 130 |
| Session du soir | 108 | 51,77 | 63,91 | 69,55 | 93,64 | 153,70 | 206,46 | 218,66 | 108 | 52 |

Les lignes sont des sous-ensembles qui se recoupent. Parmi les 3 294 mesures, aucune n’est à 10 % ou moins, 625 sont au-dessus de 10 % et au plus à 20 %, 2 669 dépassent 20 %. Parmi les 397 classements complets, 371 dépassent 20 %. Dans la session du soir, la meilleure note observée de 72,06 correspond à un coût déjà pénalisé au maximum par le barème. Un coût de 210,35 % et un coût de 51,77 % donnent donc tous deux zéro à cette composante.

**Spread seul, observé à l’évaluation.** Pour chaque signal disposant de `product_spread`, le calcul suivant mesure la part du gain brut absorbée par le seul écart de cotation. C’est une comparaison des distances en points, sans supposer de commission gratuite, d’unité monétaire vérifiée ou de conversion disponible. Le nombre de coûts complets est nul sur chacune des six lignes autres que France 40.

| Contrat | n | Absents | Spread médian en points | Min % | P10 % | P25 % | P50 % | P75 % | P90 % | Max % | > 20 % | > 100 % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | 7 503 | 75 | 2,50 | 10,67 | 16,05 | 22,46 | 34,24 | 69,81 | 111,04 | 294,54 | 6 100 | 980 |
| Allemagne 40 | 4 717 | 0 | 2,00 | 4,98 | 7,84 | 10,38 | 18,65 | 47,91 | 86,55 | 222,19 | 2 249 | 241 |
| Or Spot | 4 787 | 160 | 0,90 | 10,34 | 18,25 | 22,26 | 27,43 | 32,58 | 37,42 | 194,05 | 4 045 | 2 |
| US Tech 100 · IFD | 5 194 | 0 | 2,00 | 1,38 | 3,28 | 5,33 | 8,55 | 12,83 | 23,85 | 52,50 | 740 | 0 |
| US Tech 100 · IEN | 1 294 | 112 | 2,50 | 3,52 | 5,68 | 7,07 | 10,78 | 13,65 | 15,65 | 58,07 | 35 | 0 |
| Pétrole · UEF | 4 841 | 0 | 4,80 | 0,00 | 29,17 | 34,10 | 41,06 | 51,41 | 81,83 | 139,01 | 4 840 | 175 |
| Pétrole · FWE3 | 1 309 | 0 | 6,00 | 0,00 | 41,08 | 48,86 | 57,03 | 81,50 | 126,37 | 198,19 | 1 284 | 257 |

Les 29 645 mesures de spread excluent 347 absences. Les valeurs explicitement nulles du pétrole (1 sur UEF, 25 sur FWE3) sont conservées comme enregistrées. Leur caractère négociable est inconnu. Pour les deux familles à plusieurs contrats, voici également la distribution par famille, chaque signal de contrat gardant son propre spread. Un même instant peut ici peser plusieurs fois.

| Famille | n | Min | P10 | P25 | P50 | P75 | P90 | Max | > 20 % | > 100 % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| US Tech 100 | 6 488 | 1,38 | 3,55 | 5,67 | 8,88 | 13,08 | 22,51 | 58,07 | 775 | 0 |
| Pétrole US | 6 150 | 0,00 | 30,07 | 35,74 | 43,62 | 58,27 | 88,41 | 198,19 | 6 124 | 432 |

Les composantes sont calculées dans [`services/scanner_component_service.py:171-209,466-551`](../src/trading_ig_assistant/services/scanner_component_service.py#L171-L209). Une valeur manquante ne reçoit pas une note de coût nulle. Elle empêche la formation du classement entier.

### 3.5. Comparaison M1, M5, M15 et M30 sans données futures

**Protocole distinct de l’observation historique.** Le rejeu utilise les stratégies réelles du commit dans un processus local sans accès réseau. Il ne modifie ni profil ni seuil. Les quatre résolutions sont des expériences descriptives sur les mêmes archives. Seule la résolution M1 est attestée dans les signaux du Scanner.

1. Appariement de 47 225 couples M1 BID et ASK DEMO par environnement, compte, EPIC, durée et heure de début. On garde la version 1 clôturée, ingérée avant la borne finale. Le MID ne sert pas au calcul. Il existe en outre 19 minutes LIVE par marché pour l’Allemagne et le Nasdaq IFD, insuffisantes pour une séquence de 24. Les contrats IEN et FWE3 n’ont aucune série M1 appariable dans cette table. Leurs spreads du journal restent exploitables dans le tableau précédent.
2. Chaque décision est datée au plus tôt à la clôture théorique et après réception des deux prix. Si la paire n’est connue qu’à la clôture M1 suivante ou plus tard, la minute est omise pour éviter de l’insérer a posteriori. Ce filtre de disponibilité du rejeu écarte quatre couples par série, soit 20 en tout. Il n’est pas appliqué au programme. Aucune paire restante n’a présenté de spread négatif ni de barre BID incohérente. Aucune interpolation.
3. Agrégation BID sur des bornes UTC multiples de 1, 5, 15 ou 30 minutes. Ouverture initiale, maximum des hauts, minimum des bas, dernière clôture. Il faut toutes les M1 du bloc. Le spread est l’ASK moins le BID de la dernière M1 de ce même bloc. L’heure de disponibilité maximale de ses constituants a été contrôlée.
4. Redémarrage de l’historique à chaque rupture de continuité. Après au moins 24 barres consécutives, appel de `evaluate_technical_strategies` sur le seul historique déjà disponible, avec `default_scanner_strategy_profile()`. Une barre en cours n’entre jamais dans les indicateurs. L’horodatage de génération de chaque stratégie a été vérifié contre la fin du bloc.
5. Pour chaque sens confirmé, calcul sur la zone produite par la stratégie. On retrouve une largeur de 0,20 ATR, une distance d’invalidation de 1,10 ATR et un objectif brut de 1,90 ATR depuis la borne prudente. Les distances d’invalidation et de gain ont été vérifiées signal par signal à moins de 10⁻¹⁸ point. Aucune bougie suivante, durée de détention ou issue de position n’intervient.

Les règles viennent de [`services/scanner_preview_service.py:78-92,107-142,181-252`](../src/trading_ig_assistant/services/scanner_preview_service.py#L78-L92), [`services/indicator_service.py:286-305`](../src/trading_ig_assistant/services/indicator_service.py#L286-L305) et [`services/technical_strategy_service.py:588-632`](../src/trading_ig_assistant/services/technical_strategy_service.py#L588-L632). Le profil par défaut utilise trois stratégies, EMA 9 et 21, RSI 14, ATR 14 et un historique de 20 barres pour la cassure. La durée de validité de cinq minutes reste celle du code. Aucun ordre n’est supposé exécuté sur une barre de 15 ou 30 minutes.

**Sur les signaux directionnels du rejeu.** « Prêtes » compte les clôtures disponibles après initialisation. « Signaux » compte les stratégies directionnelles, parfois plusieurs pour la même clôture. Les cinq colonnes de distances sont des médianes en points. Les pourcentages sont calculés individuellement puis agrégés. La médiane d’un rapport peut différer du rapport des médianes.

| Référence | Unité | Prêtes | Signaux | ATR | Spread | Largeur zone | Risque brut | Gain brut | P50 % | P90 % | > 20 % | > 100 % |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | M1 | 7 345 | 7 815 | 2,65 | 2,50 | 0,53 | 2,92 | 5,04 | 37,06 | 121,09 | 6 410 | 1 292 |
| France 40 | M5 | 980 | 1 053 | 7,18 | 1,30 | 1,44 | 7,90 | 13,65 | 11,75 | 30,10 | 275 | 0 |
| France 40 | M15 | 148 | 174 | 13,84 | 1,30 | 2,77 | 15,23 | 26,30 | 6,38 | 10,86 | 0 | 0 |
| France 40 | M30 | 17 | 19 | 19,49 | 2,50 | 3,90 | 21,44 | 37,03 | 6,75 | 7,85 | 0 | 0 |
| Allemagne 40 | M1 | 8 770 | 9 258 | 8,42 | 3,50 | 1,68 | 9,26 | 16,00 | 21,22 | 77,80 | 4 783 | 377 |
| Allemagne 40 | M5 | 1 355 | 1 470 | 22,19 | 3,50 | 4,44 | 24,41 | 42,17 | 6,67 | 24,37 | 307 | 0 |
| Allemagne 40 | M15 | 248 | 275 | 42,80 | 2,00 | 8,56 | 47,08 | 81,31 | 2,80 | 8,49 | 0 | 0 |
| Allemagne 40 | M30 | 47 | 51 | 65,81 | 3,50 | 13,16 | 72,39 | 125,03 | 2,48 | 2,83 | 0 | 0 |
| Or Spot | M1 | 8 803 | 9 613 | 2,10 | 0,90 | 0,42 | 2,31 | 3,99 | 24,53 | 35,21 | 6 926 | 1 |
| Or Spot | M5 | 1 427 | 1 630 | 5,08 | 0,90 | 1,02 | 5,59 | 9,65 | 10,13 | 13,20 | 0 | 0 |
| Or Spot | M15 | 317 | 357 | 8,82 | 0,90 | 1,76 | 9,70 | 16,76 | 5,72 | 7,40 | 0 | 0 |
| Or Spot | M30 | 76 | 83 | 14,65 | 0,90 | 2,93 | 16,11 | 27,83 | 3,48 | 4,97 | 0 | 0 |
| US Tech 100 · IFD | M1 | 9 282 | 10 105 | 15,06 | 2,00 | 3,01 | 16,57 | 28,61 | 6,88 | 11,98 | 321 | 0 |
| US Tech 100 · IFD | M5 | 1 582 | 1 720 | 35,76 | 2,00 | 7,15 | 39,33 | 67,94 | 2,96 | 4,83 | 0 | 0 |
| US Tech 100 · IFD | M15 | 384 | 422 | 65,81 | 2,00 | 13,16 | 72,39 | 125,04 | 1,64 | 2,62 | 0 | 0 |
| US Tech 100 · IFD | M30 | 131 | 145 | 107,42 | 2,00 | 21,48 | 118,17 | 204,10 | 0,95 | 1,59 | 0 | 0 |
| Pétrole · UEF | M1 | 8 621 | 9 343 | 6,04 | 4,00 | 1,21 | 6,65 | 11,48 | 37,63 | 73,24 | 9 098 | 269 |
| Pétrole · UEF | M5 | 1 394 | 1 548 | 14,29 | 4,00 | 2,86 | 15,72 | 27,15 | 15,77 | 23,83 | 355 | 0 |
| Pétrole · UEF | M15 | 312 | 339 | 26,37 | 4,00 | 5,27 | 29,01 | 50,10 | 8,77 | 13,65 | 0 | 0 |
| Pétrole · UEF | M30 | 75 | 81 | 37,58 | 4,00 | 7,52 | 41,34 | 71,40 | 5,66 | 7,50 | 0 | 0 |

Le nombre de signaux du rejeu M1 diffère du nombre journalisé en session. Il exploite l’intégralité de l’archive continue disponible pour chaque bloc et les trois stratégies du commit, même là où le Scanner n’a pas journalisé d’évaluation. Il exige 24 barres pour tout le profil, tandis que certaines stratégies prises seules peuvent être prêtes avant les autres. Le journal réel dépend aussi des sessions, des favoris, du chargement d’historique et des cotations reçues au moment du calcul. Les deux populations sont conservées séparément.

**À clôtures strictement communes.** Pour isoler l’effet de la résolution, on retient maintenant les seules heures où les quatre historiques sont prêts, y compris si aucune stratégie ne donne de sens. À chacune de ces heures le spread est strictement le même pour les quatre calculs. Le tableau donne les médianes de 100 × spread / (1,90 × ATR). Ce sont des géométries comparables, sans hypothèse d’entrée réelle.

| Référence | Clôtures communes | Spread médian | M1 % | M5 % | M15 % | M30 % |
|---|---:|---:|---:|---:|---:|---:|
| France 40 | 17 | 2,50 | 62,11 | 20,66 | 10,45 | 6,64 |
| Allemagne 40 | 47 | 3,50 | 13,33 | 5,67 | 3,34 | 2,48 |
| Or Spot | 76 | 0,90 | 23,21 | 9,28 | 5,20 | 3,65 |
| US Tech 100 · IFD | 131 | 2,00 | 6,37 | 2,67 | 1,49 | 0,95 |
| Pétrole · UEF | 75 | 4,00 | 30,17 | 12,76 | 7,51 | 5,70 |

Sur les **17** clôtures communes France 40, la médiane passe de 62,11 % en M1 à 20,66 % en M5, 10,45 % en M15 et 6,64 % en M30. La hausse de l’amplitude agrandit simultanément le gain visé **et** la distance d’invalidation. Sur les seules stratégies directionnelles, les populations changent et la médiane M30 dépasse légèrement celle de M15 sur le France 40. Les plages continues favorisent certaines heures et excluent les interruptions. Ces mesures ne démontrent ni rentabilité, ni amélioration du taux de réussite, ni admissibilité d’un ticket sur une autre résolution.

### 3.6. Révisions des Plans et résultats observables

Le journal des plans commence le 16 décembre à 18 h 09 à Paris. Les regroupements utilisent le compte et `plan_id` par référence. Un même plan peut produire plusieurs révisions et repasser par un même état. Un plan compté comme actif l’a été au moins une fois dans la fenêtre considérée.

| Référence | Révisions | Plans | Rév. actives | Plans actifs | Rév. 17 | Plans 17 | Rév. act. 17 | Actifs 17 | Rév. soir | Plans soir | Rév. act. soir | Actifs soir |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | 546 | 83 | 85 | 13 | 458 | 65 | 82 | 12 | 25 | 7 | 0 | 0 |
| Allemagne 40 | 418 | 131 | 30 | 6 | 381 | 116 | 30 | 6 | 28 | 8 | 0 | 0 |
| Or Spot | 1 123 | 177 | 265 | 25 | 892 | 138 | 214 | 21 | 76 | 11 | 19 | 3 |
| US Tech 100 · IFD | 1 020 | 214 | 223 | 13 | 967 | 191 | 223 | 13 | 55 | 10 | 11 | 2 |
| Pétrole · UEF | 688 | 160 | 146 | 4 | 633 | 135 | 146 | 4 | 8 | 3 | 0 | 0 |

Les **695 révisions actives** de la journée correspondent à **56 plans distincts**. Le soir, 30 révisions actives concernent seulement cinq plans, deux US Tech 100 IFD et trois Or Spot. Les 709 événements de suivi de la journée indiquent 432 structures révisées, 181 expirations, 45 mouvements déjà réalisés sans entrée, 36 invalidations et 15 hypothèses opposées confirmées. Aucun de ces compteurs ne désigne une transaction gagnante ou perdante.

Sur toute la base examinée, les seules opérations IG DEMO confirmées par le journal local sont deux ouvertures France 40 les 8 et 9 décembre et une clôture le 8. Un autre démarrage est suivi d’une annulation le 8. Aucun de ces événements ne constitue une ouverture automatique du 17. Les tables `trade_proposals` et `proposal_transitions` sont vides et le journal ne contient aucun événement `trading_workspace_proposal`. Cela établit l’absence de trace locale. L’historique exhaustif du compte chez IG n’a pas été interrogé.

<a id="architecture"></a>

## 4. Architecture et contradictions entre ce que l’écran annonce et ce que le moteur autorise

**Le mode automatique ne convertit aucun plan de marché en ordre.** La seule voie d’ouverture automatique IG part d’un candidat du Scanner. Un plan actif peut provoquer une alerte, une analyse IA et le calcul d’un ticket simulé. Aucun de ces trois résultats ne soumet le plan à la voie d’exécution.

Lecture du code du commit `a875955`, interface V2. Les chemins ci-dessous sont relatifs à `src/trading_ig_assistant/`. Les comptages portent sur le journal local, en lecture seule, du 17 décembre 2026 à Paris, soit du 16 à 23 h UTC inclus au 17 à 23 h UTC exclu. Des versions antérieures ont fonctionné pendant la journée. Les données historiques attestent les résultats enregistrés, sans prouver que chaque ligne du commit final était déjà chargée en mémoire lors de ces résultats.

### 4.1. Quatre parcours derrière un même écran

| Parcours | Entrée et résultat effectivement transmis | Limite du parcours |
|---|---|---|
| Veille et analyse automatique de titres | Les collectes alimentent une note par marché et horizon, un calendrier et un état de couverture. Une analyse OpenAI distincte peut classer des titres officiels. | Le Scanner ne reçoit qu’une partie des résultats. Une réponse réseau ne vaut ni validation du contenu ni droit d’ouverture. |
| Plans de marché | Les bougies et la cotation du contrat de référence alimentent des hypothèses techniques. Une recherche Web et une synthèse OpenAI peuvent fournir d’autres hypothèses. | Les plans ont leurs propres états. Une alerte ou une simulation n’est jamais convertie en proposition du Scanner. |
| Scanner et propositions IG | Signal technique sur bougies d’une minute, classement, sélection, contexte réévalué, proposition, préparation d’un ticket, contrôle final, éventuelle émission. | Le mode automatique s’applique ici à des stratégies autorisées et aux seuls contrats suivis. Une seule tentative automatique est déclenchée par passage. |
| Saisie directe | L’opérateur choisit le contrat et les paramètres, puis confirme le ticket CFD. | Ce parcours ne requiert pas de signal du Scanner. Il conserve les contrôles du courtier, du compte et du risque. |

Le câblage V2 crée séparément `MarketPlansController`, `TradingWorkspaceController`, `ManualDemoController` et `ScannerSessionController` dans [`ui/shell/main_window_v2.py`, lignes 1159–1217](../src/trading_ig_assistant/ui/shell/main_window_v2.py#L1159-L1217). Le partage d’une base et d’une présentation ne constitue pas un transfert de décision. La fonction `_ideas` dans [`app/qt_trading_workspace_controller.py`, lignes 339–381](../src/trading_ig_assistant/app/qt_trading_workspace_controller.py#L339-L381), lit le Scanner, le compte, la veille et, pour certains contrats, le contexte macro. Elle ne lit ni les plans ni leurs alertes.

**Contrôle dans le journal.** Le journal contient 3 331 révisions de plans, toutes d’origine technique. Les 695 passages enregistrés en état `ACTIVE` avec le motif `CONFIRMED_IN_ZONE` concernent 56 identifiants de plans distincts. Trois cycles IA de Plans ont échoué et un cycle manuel a été validé avec zéro hypothèse retenue. Les révisions d’un même plan peuvent alterner entre attente et activité. Leur nombre ne mesure donc ni des ordres distincts ni des occasions rentables. Sur les 26 211 évaluations techniques prêtes, 9 221 portent un sens achat ou vente. Parmi ces évaluations directionnelles, 8 875 sont classées `no_trade`, 346 sont classées `watch` et aucune `candidate`. Le journal ne comporte ni création de proposition du tableau de bord ni début d’envoi IG ce jour-là. Une évaluation correspond à une stratégie pour un contrat à un instant donné, y compris les références analysées hors favoris.

### 4.2. Ce que l’IA peut réellement changer

**Veille publique.** [`services/market_watch_service.py`, lignes 200–274](../src/trading_ig_assistant/services/market_watch_service.py#L200-L274) et 568–596, collecte les sources et construit les évaluations avec leur couverture calendaire. [`app/qt_market_watch_controller.py`, lignes 320–355](../src/trading_ig_assistant/app/qt_market_watch_controller.py#L320-L355) et 556–607, planifie séparément les analyses de titres. Le prompt de [`services/market_news_analysis.py`, lignes 95–123](../src/trading_ig_assistant/services/market_news_analysis.py#L95-L123), limite l’analyse à chaque titre fourni. La sélection exige notamment une publication officielle, attribuée au marché, datée et dans l’horizon, lignes 303–327. Les doublons par mécanisme sont neutralisés, les contributions contradictoires invalident la note et plusieurs domaines concordants sont nécessaires pour une confiance moyenne, lignes 446–478. Une recherche de fond ou une publication sociale ne dispose donc pas, par ce chemin, d’un droit direct de déclencher un achat ou une vente.

**Asymétrie au sein de la DEMO.** Pour les familles de marchés connues, le Scanner peut lire la veille déterministe. L’apport directionnel supplémentaire de l’analyse automatique de titres est réservé au France 40. Il exige entre autres une confiance moyenne, au moins deux éditeurs admissibles, des passages cités et des dates cohérentes. Sur les autres marchés connus, une note IA directionnelle encore valide peut empêcher la qualification neutre sans être elle-même transmise comme confirmation directionnelle. Les données déterministes restent évaluées séparément. Voir [`app/projections/scanner_assisted_news.py`, lignes 40–65](../src/trading_ig_assistant/app/projections/scanner_assisted_news.py#L40-L65), 83–147, 239–317 et 351–384, [`app/qt_scanner_session_controller.py`, lignes 561–611](../src/trading_ig_assistant/app/qt_scanner_session_controller.py#L561-L611), et [`services/scanner_runtime_batch_service.py`, lignes 162–188](../src/trading_ig_assistant/services/scanner_runtime_batch_service.py#L162-L188).

**Neutralité et absence de note.** En DEMO, la neutralité est une preuve constituée à partir de sources précises, d’un calendrier qualifié et de l’absence de faits pertinents en suspens. L’absence d’actualité ne suffit pas à elle seule. La règle demande aussi que l’évaluation déterministe ne porte pas déjà de note. Le Scanner exige ensuite un CFD exact et, pour ces familles, la classification indices ou matières premières. Voir [`app/projections/scanner_assisted_news.py`, lignes 184–236](../src/trading_ig_assistant/app/projections/scanner_assisted_news.py#L184-L236), et [`services/scanner_runtime_batch_service.py`, lignes 163–180](../src/trading_ig_assistant/services/scanner_runtime_batch_service.py#L163-L180). La date seule d’une publication ne constitue pas systématiquement un veto. La décision finale distingue fenêtre de prudence, calendrier inconnu et date sans heure dans [`services/market_sentiment_replay_service.py`, lignes 182–224](../src/trading_ig_assistant/services/market_sentiment_replay_service.py#L182-L224). Toutefois, l’accès à une preuve neutre exige déjà un risque événementiel faible ou moyen reconnu par [`app/projections/scanner_context.py`, lignes 158–203](../src/trading_ig_assistant/app/projections/scanner_context.py#L158-L203). Une donnée peut donc échouer avant ce dernier examen.

**Plans IA.** Les paramètres d’analyse des plans et d’envoi des ordres sont indépendants. La valeur par défaut de `market_plans_automatic` est fausse. Le cycle automatique réserve deux requêtes sur le budget partagé avec l’analyse de titres et attend des sources pertinentes ou une cotation fraîche. La commande manuelle suit un autre régime de quota. Voir [`domain/trading_preferences.py`, lignes 21](../src/trading_ig_assistant/domain/trading_preferences.py#L21) et 149–158, [`services/market_news_automation.py`, lignes 83–146](../src/trading_ig_assistant/services/market_news_automation.py#L83-L146) et 163–180, et [`app/qt_market_plans_controller.py`, lignes 246–285](../src/trading_ig_assistant/app/qt_market_plans_controller.py#L246-L285), 386–426 et 734–751. Le dossier contient les instantanés, les contrats disponibles, les plans locaux, les sources et leur état. Les champs taux et indice du dollar y sont explicitement vides. Le cours EUR/USD est conditionnel. Les réponses retenues sont converties en hypothèses consultatives, lignes 1015–1045 et 1127–1167 du même contrôleur.

**Voie macro inaccessible depuis le parcours quotidien V2.** Un CFD suivi sans rattachement à une famille connue reçoit un identifiant `ExactCfdMarket` dans [`app/qt_scanner_session_controller.py`, lignes 797–830](../src/trading_ig_assistant/app/qt_scanner_session_controller.py#L797-L830). Son contexte exige la couverture de tous les calendriers configurés et soit une analyse macro directionnelle fraîche et citée, soit, en DEMO seulement, une neutralité générale qualifiée. Voir [`app/projections/scanner_exact_cfd.py`, lignes 41–120](../src/trading_ig_assistant/app/projections/scanner_exact_cfd.py#L41-L120). Or la seule publication de cette analyse macro dans la session V2 provient de `MacroContextController.publish_current`. Elle démarre à vide et dépend d’une collecte puis d’une analyse manuelles, dans [`app/qt_macro_context_controller.py`, lignes 196](../src/trading_ig_assistant/app/qt_macro_context_controller.py#L196), 221–275 et 316–388. Les signaux sont toujours câblés dans [`ui/shell/main_window_v2.py`, lignes 417–429](../src/trading_ig_assistant/ui/shell/main_window_v2.py#L417-L429). Mais [`ui/shell/page_router.py`, lignes 361–382](../src/trading_ig_assistant/ui/shell/page_router.py#L361-L382), applique `MacroPage.set_background_only`, qui masque la commande de collecte et retire les onglets initiaux, dans [`ui/pages/macro_page.py`, lignes 23–52](../src/trading_ig_assistant/ui/pages/macro_page.py#L23-L52), 159–161 et 287–298. Ni l’analyse de titres ni les plans ne remplissent ce canal. En LIVE, sur un démarrage V2 normal, un tel contrat ne dispose donc pas de la preuve nécessaire à sa validation automatique. Cette conclusion ne s’étend ni aux familles connues ni à la saisie manuelle.

### 4.3. Les trois nombres qui prêtent à confusion

1. **Note technique.** Deux stratégies prêtes et alignées donnent 100. Une seule direction, toutes stratégies prêtes, donne 75. Des stratégies toutes prêtes mais sans direction peuvent déjà donner 50. Il ne s’agit pas d’une probabilité de réussite. Voir [`services/scanner_component_service.py`, lignes 66–122](../src/trading_ig_assistant/services/scanner_component_service.py#L66-L122).
2. **Classement du Scanner.** La note de sélection combine technique, contexte, rendement sur risque, risque de marché, coût et qualité des données. Dans le barème par défaut, le seuil de surveillance est 60 et celui de candidature 75. Un élément manquant rend le classement indisponible, même lorsque son poids est nul. Un veto, une direction plate ou des données non prêtes excluent également la candidature. Voir [`services/setup_scoring_service.py`, lignes 22–32](../src/trading_ig_assistant/services/setup_scoring_service.py#L22-L32) et 55–132.
3. **Note d’actualité.** Une neutralité validée vaut zéro pour le biais. Sa composante de contexte reçoit pourtant la bande de prudence, soit 50, avec un poids ramené à zéro pour le classement. Les cinq autres composantes sont alors normalisées sur 85. La preuve reste exigée lors du réexamen. Voir [`services/scanner_component_service.py`, lignes 321–370](../src/trading_ig_assistant/services/scanner_component_service.py#L321-L370) et 447–463, et [`app/qt_trading_workspace_controller.py`, lignes 561–604](../src/trading_ig_assistant/app/qt_trading_workspace_controller.py#L561-L604).

La liste des valeurs suivies affiche la note technique et peut reprendre une référence ou une archive. La ligne exacte du Scanner conserve séparément le classement de la stratégie sélectionnée. L’affichage d’un 100 n’implique donc pas qu’un candidat a été retenu. Voir [`ui/shell/trading_workspace_binding.py`, lignes 383–405](../src/trading_ig_assistant/ui/shell/trading_workspace_binding.py#L383-L405), [`app/projections/scanner_projection.py`, lignes 377–409](../src/trading_ig_assistant/app/projections/scanner_projection.py#L377-L409) et 428–445, et [`app/projections/workspace_scanner_readiness.py`, lignes 145–178](../src/trading_ig_assistant/app/projections/workspace_scanner_readiness.py#L145-L178).

**Vérification arithmétique sur les cas enregistrés.** Avec un rapport rendement/risque de 1,7273, la composante correspondante vaut 50. Un coût estimé supérieur à 20 % du gain brut donne zéro au critère de coût. Cette bande à zéro ne constitue pas un veto autonome. Le risque normal vaut 75 et la qualité complète vaut 100. Les formules suivent [`services/scanner_component_service.py`, lignes 124–209](../src/trading_ig_assistant/services/scanner_component_service.py#L124-L209), 258–283 et 466–551.

| Cas avec veille neutre | Somme pondérée sur les critères restants | Classement | Décision |
|---|---|---:|---|
| Une stratégie directionnelle | (75 × 30 + 50 × 20 + 75 × 15 + 0 × 10 + 100 × 10) / 85 | 63,24 | Surveiller |
| Plusieurs stratégies alignées | (100 × 30 + 50 × 20 + 75 × 15 + 0 × 10 + 100 × 10) / 85 | 72,06 | Surveiller |

Dans cette combinaison précise, même le maximum technique laisse le classement à 2,94 points du seuil. Cela démontre une limite de cette configuration de scores, sans conclure que tout scénario du Scanner est impossible. Sur les 9 221 évaluations directionnelles, 347 avaient un classement numérique. Les 347 valeurs recalculées en décimal à partir des poids et composantes du journal concordent au centième. On retrouve 236 notes à 63,24, 110 à 72,06 et une à 42,65 avec technique à 50 et qualité à zéro. Les 8 874 autres classements sont indisponibles.

**Contradiction de traçabilité avérée.** Les 1 457 évaluations directionnelles portant le motif `NEWS_NEUTRAL` indiquent également toutes `context.level = unknown`. Le collecteur de recherche lit le contexte initial du produit dans [`services/technical_research_journal.py`, lignes 239](../src/trading_ig_assistant/services/technical_research_journal.py#L239), 246, 269 et 277. L’écran du Scanner demande le contexte propre au signal via `context_for` dans [`services/scanner_runtime_batch_service.py`, lignes 48–59](../src/trading_ig_assistant/services/scanner_runtime_batch_service.py#L48-L59), et [`app/projections/scanner_projection.py`, lignes 384–399](../src/trading_ig_assistant/app/projections/scanner_projection.py#L384-L399). Les champs `context.level` et `scanner.components` peuvent donc décrire deux étapes différentes d’une même décision. Pour reconstituer le classement, il faut utiliser les composantes, poids, motifs et provenance du Scanner. Le contexte initial seul ne démontre ni l’absence de veille ni un refus du courtier.

### 4.4. Pourquoi un plan actif peut ne produire ni ticket ni proposition

Le moteur des Plans suit des références fixes. Les favoris modifient leur ordre de priorité, sans remplacer le contrat de référence. Le Nasdaq de référence `IX.D.NASDAQ.IFD.IP` est distinct du favori `IX.D.NASDAQ.IEN.IP`. Le pétrole de référence `CC.D.CL.UEF.IP` est distinct de `EN.D.CL.FWE3.IP`. Ces codes sont des identifiants de marché. Voir [`domain/market_navigation.py`, lignes 16–22](../src/trading_ig_assistant/domain/market_navigation.py#L16-L22), et [`app/projections/market_plan_inputs.py`, lignes 90–109](../src/trading_ig_assistant/app/projections/market_plan_inputs.py#L90-L109).

- **Plan actif.** La structure de prix utilise notamment les bougies M5, le support, la résistance et l’ATR. L’activation dépend ensuite du déclencheur et du retour dans la zone, sur une référence fraîche, avec un rapport minimal de 1 au prix considéré. Cette étape exclut explicitement commissions et glissement. La règle ne requiert pas encore toutes les validations de risque et de couverture du ticket. Voir [`services/market_plan_service.py`, lignes 42](../src/trading_ig_assistant/services/market_plan_service.py#L42), 235–262 et 338–407.
- **Alerte.** Le premier passage d’un plan donné en état actif déclenche une notification. Une activation technique peut avancer la prochaine recherche IA. La transition est journalisée avant la simulation. Voir [`app/qt_market_plans_controller.py`, lignes 948–981](../src/trading_ig_assistant/app/qt_market_plans_controller.py#L948-L981).
- **Ticket simulé du Plan.** Le présentateur calcule la simulation du plan principal à l’affichage. Il lui faut notamment le CFD de référence exact, suivi, de gré à gré au comptant ou DFB, qualifié comme indice ou matière première, dans la même devise que le portefeuille simulé, avec cotation identique, données et calendrier admissibles, commissions, hypothèses de glissement et financement, puis contrôle de risque. Un contrat alternatif, une devise différente, une Barrière ou une option ne peuvent pas servir de substitution. Une conversion disponible pour le ticket IG ne résout pas la contrainte de devise de cette simulation. Voir [`ui/pages/market_plans_presenter.py`, lignes 418–421](../src/trading_ig_assistant/ui/pages/market_plans_presenter.py#L418-L421), [`app/projections/market_plan_inputs.py`, lignes 364–456](../src/trading_ig_assistant/app/projections/market_plan_inputs.py#L364-L456), et [`services/market_plan_simulation.py`, lignes 122–239](../src/trading_ig_assistant/services/market_plan_simulation.py#L122-L239).
- **Portefeuille indépendant.** La simulation du Plan reconstruit un portefeuille hypothétique avec les capitaux disponibles en entrée et un résultat journalier initial nul. Elle renvoie un brouillon ou un motif de refus. Elle ne comptabilise pas de position chez IG ni dans le simulateur local de session. Ce dernier dispose de son propre appel `submit` dans [`app/qt_paper_session_controller.py`, lignes 184–200](../src/trading_ig_assistant/app/qt_paper_session_controller.py#L184-L200). Voir aussi [`app/qt_market_plans_controller.py`, lignes 642–653](../src/trading_ig_assistant/app/qt_market_plans_controller.py#L642-L653), et [`services/market_plan_simulation.py`, lignes 73–83](../src/trading_ig_assistant/services/market_plan_simulation.py#L73-L83) et 197–239.

Il n’existe donc aucune équivalence entre « actif », « ticket simulé admissible », « proposition du Scanner prête » et « confirmé par IG ». L’absence de bougies M5 peut empêcher la formation d’un nouveau plan ou sa simulation. Elle ne constitue pas une condition générale de la voie automatique du Scanner, qui travaille ici en M1.

### 4.5. Le parcours qui peut réellement émettre un ordre automatique

| Étape | Condition et conséquence | Source du commit |
|---|---|---|
| 1. Produire un signal | Les stratégies travaillent sur le prix BID en M1. La zone d’entrée, l’invalidation et l’objectif partent de la clôture et de l’ATR. L’EPIC doit rester celui du contrat concerné. | [`app/qt_scanner_session_controller.py` 615–652](../src/trading_ig_assistant/app/qt_scanner_session_controller.py#L615-L652) et 797–830, [`services/technical_strategy_service.py` 603–626](../src/trading_ig_assistant/services/technical_strategy_service.py#L603-L626) |
| 2. Calculer le classement | Le prix du contrat, sa devise, sa valeur de point, les frais et le change éventuel sont des données distinctes. La réception du spread ne prouve pas que le coût est chiffrable. Un classement incomplet conduit à `no_trade`. | [`app/qt_scanner_session_controller.py` 465–556](../src/trading_ig_assistant/app/qt_scanner_session_controller.py#L465-L556), [`services/scanner_component_service.py` 466–533](../src/trading_ig_assistant/services/scanner_component_service.py#L466-L533), [`services/setup_scoring_service.py` 88–132](../src/trading_ig_assistant/services/setup_scoring_service.py#L88-L132) |
| 3. Conserver un candidat | Le Scanner privilégie les candidats, puis la note au sein du contrat. Les observations éliminent notamment flux hors ligne, pause, analyse en cours, signal périmé, directions opposées et veto. Dès qu’il existe des lignes exactes, la projection d’ordres utilise exclusivement ces lignes. Une observation `watch` ou `no_trade` ne crée aucune proposition. | [`app/projections/scanner_projection.py` 319–374](../src/trading_ig_assistant/app/projections/scanner_projection.py#L319-L374) et 428–445, [`app/projections/scanner_observation.py` 55–86](../src/trading_ig_assistant/app/projections/scanner_observation.py#L55-L86) et 102–187, [`app/qt_trading_workspace_controller.py` 543–560](../src/trading_ig_assistant/app/qt_trading_workspace_controller.py#L543-L560) |
| 4. Réexaminer le contexte | Le sens combiné doit confirmer le sens du signal. Une candidature du Scanner peut alors devenir une proposition en attente. L’environnement, la génération de connexion et les preuves de veille doivent correspondre. En automatique, les contrats non suivis sont exclus. | [`app/qt_trading_workspace_controller.py` 339–381](../src/trading_ig_assistant/app/qt_trading_workspace_controller.py#L339-L381) et 561–640, [`app/projections/scanner_context.py` 49–134](../src/trading_ig_assistant/app/projections/scanner_context.py#L49-L134) |
| 5. Préparer | Le service écarte les signaux hors validité, évite de répéter un épisode déjà envoyé, à rapprocher ou rejeté, conserve l’attente calendaire et contrôle le mode, la stratégie et les niveaux. Une raison de blocage en aval est journalisable ici. Le ticket automatique utilise la taille minimale du contrat. | [`services/trading_workflow.py` 263–296](../src/trading_ig_assistant/services/trading_workflow.py#L263-L296) et 322–361, [`services/manual_demo_execution.py` 359–395](../src/trading_ig_assistant/services/manual_demo_execution.py#L359-L395) |
| 6. Vérifier la faisabilité | Un achat utilise le prix ASK et une vente le prix BID. Le cours doit encore appartenir à la zone calculée. Un achat peut donc manquer sa zone même si la clôture BID paraît favorable. Le compte, le relevé journalier, les distances autorisées, les positions et ordres en attente, l’exposition, le taux de change, les frais et le budget de risque sont contrôlés. | [`services/manual_demo_execution.py` 624–864](../src/trading_ig_assistant/services/manual_demo_execution.py#L624-L864) et 869–946, [`services/portfolio_exposure.py` 72–114](../src/trading_ig_assistant/services/portfolio_exposure.py#L72-L114), [`services/risk_engine.py` 137–165](../src/trading_ig_assistant/services/risk_engine.py#L137-L165) |
| 7. Soumettre puis rapprocher | Une réservation du journal et une nouvelle validation précèdent l’émission. Le contrôleur exige encore le même signal, le même contrat, le même sens, les mêmes niveaux et la même preuve. Confirmation, rejet, annulation et rapprochement sont distingués. | [`services/manual_demo_execution.py` 482–580](../src/trading_ig_assistant/services/manual_demo_execution.py#L482-L580), 1031–1176, 1279–1327 et 1407–1487, [`app/qt_trading_workspace_controller.py` 307–337](../src/trading_ig_assistant/app/qt_trading_workspace_controller.py#L307-L337), [`services/trading_workflow.py` 303–320](../src/trading_ig_assistant/services/trading_workflow.py#L303-L320) |

Le minuteur du contrôleur vérifie chaque seconde si un nouveau passage est possible. L’échéance habituelle est fixée 12 secondes après le départ du précédent, sous réserve de disponibilité du traitement et du compte CFD connecté. Lorsqu’il existe plusieurs tickets admissibles, `TradingWorkflow.refresh` tente le premier dans l’ordre des propositions parcourues. Il ne trie pas globalement ces tickets par note décroissante. Voir [`app/qt_trading_workspace_controller.py`, lignes 133–139](../src/trading_ig_assistant/app/qt_trading_workspace_controller.py#L133-L139) et 237–275, et [`services/trading_workflow.py`, lignes 107–192](../src/trading_ig_assistant/services/trading_workflow.py#L107-L192).

**Conséquence pour les statistiques.** Le journal des propositions `trading_workspace_proposal` commence après la sélection du candidat. Une opération non saisie peut être historisée si une proposition a existé puis expiré. Les signaux éliminés avant ce stade n’entrent jamais dans ce décompte. Les statistiques des simulations locales, les résultats des Plans et le carnet IG ne mesurent donc pas la même population. Le risque de marché du classement et l’évaluation financière de la perte du ticket sont également deux contrôles différents.

### 4.6. Autorisations, exclusions et portée réelle de « tous les contrats »

- **Réglages et activation.** Au démarrage, `run_gui_v2` construit un environnement capable de gérer LIVE même sans l’option historique de ligne de commande. L’autorisation effective vient des préférences du compte et de l’environnement. Une entrée absente revient à la lecture seule. La saisie directe est permise dans les modes manuel et automatique, avec confirmation explicite, sous réserve des contrôles de session et de suspension. Voir [`ui/shell/main_window_v2.py` 1117–1119](../src/trading_ig_assistant/ui/shell/main_window_v2.py#L1117-L1119) et 1191–1204, [`domain/trading_preferences.py` 88–122](../src/trading_ig_assistant/domain/trading_preferences.py#L88-L122) et 191–204, [`ui/pages/automation_settings_panel.py` 391–427](../src/trading_ig_assistant/ui/pages/automation_settings_panel.py#L391-L427) et [`app/qt_manual_demo_controller.py` 360–375](../src/trading_ig_assistant/app/qt_manual_demo_controller.py#L360-L375), 547–565 et 985–1013.
- **Qualification LIVE à portée asymétrique.** Pour l’automatisation LIVE, [`services/trading_workflow.py` 322–345](../src/trading_ig_assistant/services/trading_workflow.py#L322-L345) exige un précédent Scanner DEMO confirmé. Le contrôle [`persistence/repositories.py` 1501–1515](../src/trading_ig_assistant/persistence/repositories.py#L1501-L1515) recherche exclusivement l’origine `scanner_workspace` dans le même journal. Une ouverture DEMO avec preuve de veille assistée, y compris une neutralité DEMO qualifiée, reçoit l’origine distincte `scanner_workspace_demo_assisted_news` dans [`services/manual_demo_execution.py` 69–70](../src/trading_ig_assistant/services/manual_demo_execution.py#L69-L70) et 1221–1228. Elle ne contribue donc pas à cette qualification. Une saisie directe ou une simulation non plus. À l’inverse, une proposition Scanner ordinaire confirmée manuellement en DEMO peut compter, sans comparaison de stratégie, de contrat ou de date. Aucune confirmation du type recherché n’existait dans le journal disponible à la clôture de la journée. Cette condition concerne l’automatisation LIVE et n’explique pas le zéro candidat DEMO.
- **Restriction entre comptes d’un même environnement.** [`persistence/repositories.py` 1351–1398](../src/trading_ig_assistant/persistence/repositories.py#L1351-L1398) bloque l’ouverture, la création et la modification d’un différé si le même environnement comporte une telle opération démarrée sur un autre compte, sauf annulation ou rejet de cette opération. La requête ne retire pas du calcul une ouverture confirmée puis clôturée. Les préférences sont par compte mais ce verrou conserve la mémoire des autres comptes. Il s’agit d’une condition structurelle, sans preuve qu’elle ait été sollicitée pendant la journée.
- **Conditions IG et coûts.** [`adapters/ig_manual_demo.py` 930–983](../src/trading_ig_assistant/adapters/ig_manual_demo.py#L930-L983) et 993–1115 vérifie l’identité, la devise et les unités du contrat. [`services/cfd_commission.py` 36–68](../src/trading_ig_assistant/services/cfd_commission.py#L36-L68) réserve l’estimation publiée sans commission à certains CFD DEMO sur compte EUR, sous conditions d’échéance, de quantité, de valeur de point et de notionnel. Sur le Scanner LIVE, sans commission configurée, cette estimation n’est pas disponible. Le ticket comporte par ailleurs une exception historique très limitée au contrat pilote, à sa taille et à sa devise, dans [`services/manual_demo_execution.py` 869–894](../src/trading_ig_assistant/services/manual_demo_execution.py#L869-L894). Le passage possible d’un ticket saisi ne garantit donc pas que le Scanner dispose d’un coût de classement.
- **Barrières et options.** Le panneau Barrière est un calcul de simulation, explicitement présenté comme tel dans [`ui/pages/order_ticket.py` 530–578](../src/trading_ig_assistant/ui/pages/order_ticket.py#L530-L578). La comparaison de produits dérivés existe dans [`services/market_plan_service.py` 467–508](../src/trading_ig_assistant/services/market_plan_service.py#L467-L508) et 571–616. La route d’ouverture vérifiée décrite ici reste une route CFD. Une Barrière, un niveau de knock-out ou une option examinés dans un plan ne deviennent pas un ordre automatique sur ce produit.

### 4.7. Conclusion sur la cause et les limites de la preuve

Le premier arrêt observable de la journée se situe **avant la création d’une proposition**. La cause diffère selon les marchés. Certains signaux ne disposent pas de toutes les composantes du classement. Pour ceux dont le score est complet, aucun n’atteint 75. Les états actifs des Plans appartiennent à une autre décision. Aucun élément du journal ne permet d’attribuer l’absence de propositions à un refus d’IG, à un plafond de positions ou à un rejet du risque financier d’un ticket automatique. Ces contrôles se trouvent plus loin dans la chaîne.

La contradiction centrale est fonctionnelle. Le moteur qui réunit les prix, les scénarios, les sources et la recherche Web produit un avis et une simulation. Le moteur autorisé à émettre des ordres dépend d’un classement M1 et d’une sélection de preuves différente. Les relier constituerait une décision de conception sur l’autorité du plan, le contrat à négocier, les conflits de sens et le réexamen du risque. Une modification de seuil ne réaliserait pas cette liaison.

<a id="reproduction"></a>

## 5. Reproduction et limites des preuves

Les cinq requêtes suivantes ont été exécutées sur la base de travail en lecture seule. La connexion Python utilise l’URI du fichier avec `mode=ro`, puis `PRAGMA query_only=ON`. Les bornes dans les requêtes sont des préfixes UTC à la seconde sans suffixe, adaptés au stockage texte ISO en UTC avec fractions de seconde facultatives. La borne inférieure est incluse et la supérieure exclue. Les comptes participent aux jointures et à la déduplication sans être affichés.

### 5.1. Journée et requêtes IA

La première requête retrouve les 43 720 événements de la journée dans 13 catégories. La seconde retrouve 34 lignes. Pour distinguer un véritable nouvel appel d’un enrichissement du journal, utiliser en interne la colonne `correlation_id` de la tentative et son heure de début, puis conserver séparément l’état de transport et la validation ultérieure. Le format récent inscrit une ligne supplémentaire lors de la validation pour cinq réponses et un échec. Le décompte brut des libellés, 17 réponses et 3 échecs, serait donc erroné.

```sql
SELECT event_type, COUNT(*) AS n,
       MIN(timestamp_utc) AS debut_utc, MAX(timestamp_utc) AS fin_utc
FROM journal_events
WHERE timestamp_utc >= '2026-12-16T23:00:00'
  AND timestamp_utc < '2026-12-17T23:00:00'
GROUP BY event_type ORDER BY event_type;
```

```sql
SELECT timestamp_utc,
       json_extract(payload_json,'$.kind') AS type_appel,
       json_extract(payload_json,'$.origin') AS origine,
       json_extract(payload_json,'$.model') AS modele,
       json_extract(payload_json,'$.markets') AS marches,
       json_extract(payload_json,'$.status') AS etat,
       json_extract(payload_json,'$.validation') AS validation,
       json_extract(payload_json,'$.duration_seconds') AS duree
FROM journal_events
WHERE event_type = 'openai_request_activity'
  AND timestamp_utc >= '2026-12-16T23:00:00'
  AND timestamp_utc < '2026-12-17T23:00:00'
ORDER BY sequence;
```

La reconstitution du budget utilise les événements de réservation et de restitution. Les bilans `market_plan_cycle` donnent l’origine si elle existe, la phase atteinte, le nombre de requêtes envoyées et de scénarios transformés. Le seul événement `market_plan_analysis` apporte les résultats structurés et les instantanés. Les dates d’origine, de transport et de validation restent séparées.

### 5.2. Les deux états France 40

Les six lignes attendues sont les trois stratégies à 21 h 52 UTC, dont deux ventes surveillées, puis les trois sans direction à 21 h 53 UTC. Les couples prix et heure de clôture s’obtiennent en ajoutant une minute à l’étiquette de la bougie. Le score se recalcule à partir de `scanner.components` et le détail du coût dans la provenance de la composante `execution_cost`.

```sql
SELECT timestamp_utc, json_extract(payload_json,'$.signal.strategy_id') AS strategie,
       json_extract(payload_json,'$.signal.side') AS sens,
       json_extract(payload_json,'$.scanner.ranking_score') AS note,
       json_extract(payload_json,'$.scanner.recommendation') AS decision,
       json_extract(payload_json,'$.signal.entry_zone') AS entree,
       json_extract(payload_json,'$.signal.invalidation') AS invalidation,
       json_extract(payload_json,'$.signal.target') AS cible,
       json_extract(payload_json,'$.scanner.reason_codes') AS motifs
FROM journal_events
WHERE event_type = 'technical_analysis_evaluated'
  AND instrument_id = 'IX.D.CAC.IMF.IP'
  AND timestamp_utc >= '2026-12-17T21:52:00'
  AND timestamp_utc < '2026-12-17T21:54:00'
ORDER BY sequence;
```

### 5.3. Historique dédupliqué

Sept EPIC présentent des directions, avec 29 992 lignes retenues et aucun candidat. Les agrégations supplémentaires du chapitre 3 lisent les six composantes sur ces mêmes identifiants. Une note absente est détectée par la valeur JSON nulle, indépendamment d’un poids nul. Un veto est lu dans le champ booléen de la composante. Le sens vient de `signal.side` et le moment de référence de `signal.generated_at_utc`, distinct de l’heure de journalisation.

```sql
WITH historique AS (
  SELECT instrument_id AS epic, account_ref,
         json_extract(payload_json,'$.environment') AS environnement,
         json_extract(payload_json,'$.signal.signal_id') AS signal,
         json_extract(payload_json,'$.signal.side') AS sens,
         json_extract(payload_json,'$.scanner.recommendation') AS decision,
         ROW_NUMBER() OVER (
            PARTITION BY account_ref, json_extract(payload_json,'$.environment'),
                         json_extract(payload_json,'$.signal.signal_id')
            ORDER BY sequence
         ) AS rang
  FROM journal_events
  WHERE event_type = 'technical_analysis_evaluated'
    AND timestamp_utc < '2026-12-17T23:00:00'
)
SELECT epic, COUNT(*) AS directionnels, SUM(sens='buy') AS achats,
       SUM(sens='sell') AS ventes, SUM(decision='watch') AS surveilles,
       SUM(decision='candidate') AS candidats
FROM historique WHERE rang=1 AND sens IN ('buy','sell')
GROUP BY epic ORDER BY epic;
```

### 5.4. Données du rejeu

Exemple exécuté pour le France 40, soit 9 365 paires avant contrôle de disponibilité. La même extraction par EPIC donne 9 566 paires pour l’Allemagne, 9 312 pour l’or, 9 731 pour le US Tech 100 IFD et 9 251 pour le pétrole UEF. Une seule série de compte DEMO est présente par EPIC. Les historiques d’un autre environnement ne complètent jamais un trou.

```sql
SELECT b.timestamp_utc, b.open_value, b.high_value, b.low_value, b.close_value,
       a.close_value, b.ingested_at_utc, a.ingested_at_utc
FROM market_candles b JOIN market_candles a
   ON b.timestamp_utc=a.timestamp_utc
  AND b.source_epic=a.source_epic
  AND a.environment=b.environment
  AND a.account_ref=b.account_ref
  AND a.resolution_seconds=b.resolution_seconds
WHERE b.environment='demo'
  AND b.source_epic='IX.D.CAC.IMF.IP'
  AND b.resolution_seconds=60
  AND b.price_basis='bid'
  AND a.price_basis='ask'
  AND b.quality='closed'
  AND a.quality='closed'
  AND b.correction_version=1
  AND a.correction_version=1
  AND b.ingested_at_utc<'2026-12-17T23:00:00'
  AND a.ingested_at_utc<'2026-12-17T23:00:00'
ORDER BY b.timestamp_utc;
```

Le calcul est séquentiel. Les étapes ci-dessous résument les appels du rejeu, dont les contraintes d’entrée et les décomptes sont détaillés en section 3.5.

```text
pour chaque contrat et chaque durée parmi 1, 5, 15 et 30 minutes
    lire dans l’ordre les blocs complets déjà disponibles
    réinitialiser la série à chaque rupture
    ajouter la bougie BID clôturée au segment en cours
    si longueur du segment < required_closed_candles(profil), continuer
    entrée = IndicatorInput(contrat, résolution, "audit", "bid", segment)
    signaux = evaluate_technical_strategies(entrée, profil)
    spread = dernière clôture ASK du bloc − dernière clôture BID du bloc
    pour chaque signal prêt, acheteur ou vendeur
        vérifier que son heure de génération est la fin du bloc
        prix = haut de la zone à l’achat, bas à la vente
        gain = valeur absolue de (cible − prix)
        mesurer 100 × spread / gain
    mémoriser aussi 100 × spread / (1,90 × ATR14) pour cette clôture
par contrat, intersecter ensuite les instants prêts des quatre résolutions
    vérifier l’égalité des quatre spreads pour chaque instant commun
    calculer les médianes de ces seuls instants, indépendamment du sens
```

### 5.5. Ce que ce diagnostic ne démontre pas

- Les cotations intraminute, l’instant exact d’affichage de chaque cellule, les données brutes de qualification des CFD et les taux de change réellement exécutables ne sont pas tous conservés. Une correspondance entre un prix et une clôture ne date pas à elle seule une capture d’écran.
- Un compteur d’activité ou un délai dépassé ne donne ni les jetons facturés ni la certitude qu’un fournisseur a traité un appel sans réponse. L’état automatique affiché ne garantit pas qu’une nouvelle demande a été lancée.
- Les réévaluations ignorées par déduplication et les décisions restées en mémoire ne sont pas récupérables par SQL. Le constat sur les ordres est limité à la trace de TradingIG.
- Les essais antérieurs du dépôt utilisent aussi des données fictives. Les candidatures du [rejeu Nasdaq antérieur](codex/tasks/2026-12-17_absence-ordres/verification.md) avec change et conditions supposés, et les [tickets sur contrats fictifs](codex/tasks/2026-12-17_plans-v2/findings.md), sont exclus des observations de ce rapport.
- Le rejeu étudie les distances et les spreads disponibles au moment de la décision. Il ne prédit pas les exécutions, les gains ou le nombre d’ordres qu’aurait produit une autre stratégie. Aucun seuil n’a été adapté pour faire apparaître des propositions.
