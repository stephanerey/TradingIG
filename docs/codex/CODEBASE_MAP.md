# CODEBASE_MAP.md — carte humaine courte

[TradingIG 2.1 · correctif du 28 décembre et vérifications hors ligne](tasks/2026-12-28_publication_github/verification.md)

## Préparation P0 · 2.1.0+20261224.4

`v2/readiness.py` produit le bilan de préparation pour `v2/runtime.py`, `v2/dealing.py`, le bandeau de `ui/shell/decision_v2.py` et la page Préparation. `v2/assumptions.py` contrôle les pièces par valeur. `v2/references.py` traite les relevés. `v2/observability.py` mesure les durées. `services/market_plan_retry.py` et `app/qt_market_plans_controller.py` distinguent les délais du fournisseur et du budget local. `scripts/recette_20261224.py --proof --p0` produit les traces.

## Décision de séance 2.1

`v2/demo_restart.py` vérifie la confirmation locale du seul compte DÉMO autorisé. `v2/runtime.py` attend le rapprochement. `ui/shell/decision_v2.py` mémorise aussi les coupures brèves et les demandes de suspension. `v2/references.py` distingue le verrou de lecture occupé d’un échec après départ de requête.

`v2/benchmark.py` sépare la relecture des entrées historiques de l’écriture des résultats virtuels.

`app/qt_session_archive.py` conserve la collecte sans démarrer le Scanner. `v2/structures.py` dérive les idées du dossier. `v2/analysis_packet.py`, `analysis.py`, `analysis_book.py` et `trigger.py` assurent le suivi des révisions et des clôtures. `v2/runtime.py`, `dealing.py`, `risk.py` et `exits.py` partagent les contrôles du ticket et le rapprochement. `v2/observability.py` mesure les durées observées. `ui/shell/decision_v2.py` présente la séance et reçoit les choix explicites.

## Décision de séance 2.0

- `v2/analysis.py` centralise les contrôles de disponibilité et les motifs de refus. `v2/references.py` établit les suggestions de capital. `app/projections/session_archive.py` et `services/session_history.py` assurent la récupération H1 sur série complète. [Rejeu du Nasdaq et des tickets simulés](tasks/2026-12-23_conventions/verification.md).

- `v2/readiness.py` et `ui/pages/readiness_v2.py` regroupent les prérequis du compte et des contrats. `v2/assumptions.py` suit les justificatifs et leurs échéances. `v2/level_review.py` traite les demandes de niveau à titre informatif. [Recette ciblée](tasks/2026-12-23_recette/verification.md) avec `scripts/recette_20261223.py`.

- `app/qt_market_plans_controller.py`, `app/qt_session_feed.py`, `v2/analysis_packet.py`, `analysis.py` et `analysis_book.py` constituent les dossiers publics, valident les avis et maintiennent les couvertures.
- `ui/shell/decision_v2.py` monte les pages de séance dans `daily_workspace.py`. `v2/runtime.py` lit le contexte du compte et les contrats sur le travailleur. `v2/trigger.py`, `manual_plan.py` et `dealing.py` portent les conditions, l'identité, les révisions et le passage au courtier.
- `v2/risk.py`, `capital.py` et `native.py` vérifient les expositions. `ledger.py` et `recovery.py` traitent le journal et la reprise.
- `v2/health*.py` et `benchmark.py` alimentent `ui/pages/strategy_health.py`. `scripts/validate_v2.py` exécute la [recette hors ligne](tasks/2026-12-22_v2/livraison.md).

## Intraday simulé 1.1

- Les observations DÉMO déjà reçues transitent par `ui/shell/intraday_binding.py` vers `app/intraday_monitor.py`. Le résultat en lecture seule apparaît dans `ui/pages/intraday_panel.py`.
- `app/intraday_journal.py` lit les séries locales et conserve séparément entrées, R théoriques et faisabilité monétaire. `app/projections/intraday_money.py` lit les justificatifs disponibles.
- `services/intraday_engine.py` utilise `intraday_signal.py`, `intraday_context.py` et `intraday_money.py`. Aucun lien sortant vers une commande de courtage ou un fournisseur IA.
- Rejeu par `scripts/replay_intraday_11.py`, bilan des séances par `scripts/intraday_sessions.py`, tests sous `tests/unit/test_intraday_*.py`. [Protocole](tasks/2026-12-18_intraday_1_1/rapport.md).

## Vue d'ensemble
- Type : application desktop Windows Python 3.12, PyQt5 et PyQtGraph.
- Package : `src/trading_ig_assistant`.
- Entrée : `trading_ig_assistant.main:main`; sans argument, GUI legacy.
- GUI V2 : opt-in via `trading-ig-assistant gui --ui v2` pendant la migration.
- Tests : pytest hors ligne sous `tests/`; lint ciblé `ruff check src tests`.

## Décision DÉMO du bureau V2 · 18 décembre 2026

- `services/demo_technical.py` décrit les clôtures BID, `services/demo_decision.py` arbitre et `app/projections/demo_workspace.py` associe la décision à son signal exact.
- `services/demo_calendar.py` et `services/demo_guard.py` relient les protections de la veille au dernier contrôle du ticket. `app/qt_trading_workspace_controller.py` relit les preuves, `services/trading_workflow.py` et `services/manual_demo_execution.py` préparent et contrôlent les tickets.
- `services/market_plan_history_packet.py`, `domain/market_advice.py` et `services/market_plan_advice.py` gèrent le dossier et les avis Plans v4. `app/qt_market_plans_controller.py` publie des observations limitées à la session.
- `ui/pages/demo_review.py` produit le détail DÉMO. `ui/pages/chart_options.py`, `watchlist_page.py` et `ui/chart_view.py` gèrent les indicateurs et le tracé du contrat exact.
- [Recette et commandes](tasks/2026-12-18_reprise/verification.md) et `scripts/replay_demo_decision.py` pour la comparaison sur archives locales.

## Répertoires importants

```text
src/trading_ig_assistant/domain/       # contrats métier purs
src/trading_ig_assistant/services/     # scanner, risque, Paper, analytics, replay
src/trading_ig_assistant/adapters/     # IG, streaming, OpenAI, sources externes
src/trading_ig_assistant/persistence/  # SQLite et checkpoints Paper explicites
src/trading_ig_assistant/app/          # config, runtime de projections et façade UI
src/trading_ig_assistant/ui/           # GUI legacy et fondations V2
tests/                                 # tests unitaires et intégration hors ligne
docs/prd/                              # PRD produit et addendum GUI V2
```

## Modules critiques
- `app/qt_market_plans_controller.py` et `services/market_plan_service.py` suivent
  les structures par référence et contrat exact. Chaque activation passe par
  `services/market_plan_simulation.py` puis `services/market_plan_journal.py`.
  La fiche de `ui/pages/market_plans_panel.py` lit le résultat sans envoyer d’ordre.
- `adapters/openai_market_plans.py` compare les marchés sous réserve de validité.
  `services/market_news_automation.py` partage le budget entre titres et Plans.
- `services/cfd_catalogue_evidence.py` et `services/price_minute_archive.py`
  isolent les observations DÉMO pour les rejeux hors ligne. Les études de sorties
  résident dans `services/historical_timeframe_comparison.py`.
- `ui/pages/trading_workspace.py`, `ui/shell/trading_workspace_binding.py` :
  Tableau de bord opérationnel, carnet et présentation de la preuve par compte.
- `app/qt_trading_workspace_controller.py`, `services/trading_workflow.py` :
  propositions du Scanner journalisées, décision par EPIC et compte,
  et présentation du résultat IG sous réservation du compte.
- `services/openai_activity.py`, `ui/pages/diagnostics_page.py` :
  suivi des requêtes réellement tentées et des réponses OpenAI pendant
  la session, journal des métadonnées.
- `domain/trading_preferences.py`, `services/portfolio_exposure.py` :
  autorisation par compte, plafond du nombre d’engagements ou du notionnel.
  `app/config.py` relit aussi le choix historique de démarrage de veille.
- `app/projections/trading_market_brief.py`, `services/market_news_automation.py` :
  observation agrégée, provenance de tendance et réservation bornée de l’IA.
  La projection relit les dernières évaluations techniques du compte pour
  l’affichage et peut recalculer une note avec les stratégies existantes sur
  les dernières bougies M1 continues du compte. Elle distingue les cours de
  référence et les variations indicatives reçues d’IG.
- `ui/main_window.py` : coordonne encore les workers Qt, le streaming et Paper; la session REST read-only est désormais déléguée au runtime, qui reçoit aussi les projections legacy.
- `app/runtime/trading_runtime.py` : session IG REST en lecture seule et snapshots GUI immuables. Les cotations du ticket LIVE sont liées au propriétaire de connexion et à la génération active.
- `app/runtime/ig_session_runtime.py` : cycle login/compte/logout pour l’adaptateur `read_only=True`. Les opérations manuelles DEMO et LIVE réservent chacune leur portée de compte et de session.
- `app/qt_connection_controller.py` : intentions V2 explicites connexion DEMO ou LIVE read-only,
  déconnexion et changement de compte, exécutées par workers Qt; profils/coffres isolés par
  environnement et aucune commande d’ordre.
- `app/qt_ig_profiles_controller.py`, `ui/pages/ig_profile_form.py` : édition des profils V2
  dans le même coffre keyring que le contrôleur de connexion et test REST isolé sur demande.
- `app/qt_catalogue_controller.py` : inventaire local, recherche
  et lecture groupée des EPICs suivis et des références à la connexion
  V2. Des lectures exactes et recherches bornées complètent les lots partiels.
  Après un HTTP 500 du lot, les références sont prioritaires et un échec
  HTTP 500 individuel peut être isolé.
  Une lecture exacte unique sert aussi au détail ouvert par l’utilisateur.
- `app/qt_market_stream_controller.py` : une connexion Lightstreamer et un budget total borné à 40 items : 1 compte, 5 graphiques de référence et jusqu'à 34 cotations catalogue; les produits suivis explicitement et ceux des positions de simulation ouvertes sont prioritaires. Un produit suivi conserve son flux PRICE exact même si son EPIC est aussi une référence CHART, afin qu'un refus CHART ne masque pas une cotation produit autorisée.
- `app/qt_scanner_session_controller.py` : collecte OHLC 1 minute pour les cinq
  références, suivi du préchauffage et réévaluation du Scanner à chaque bougie.
  Le contexte intrajournalier qualifié est associé au sous-jacent du contrat.
  Les prix exacts du flux PRICE sont distincts des réceptions CHART.
- `app/qt_paper_session_controller.py` : propriétaire V2 de la session Paper locale, ouverture confirmée et réévaluée, sauvegarde/restauration explicites, publication dashboard/journal/santé SQLite; aucun chemin d'ordre IG.
- `app/qt_research_read_model_controller.py`, `services/research_read_model_service.py` :
  lectures de supervision, diagnostics et Strategy Lab en arrière-plan.
  Les instantanés de propositions utilisent la portée du compte et les
  transitions complètes de la fenêtre SQL sélectionnée. L’enregistrement
  des préparations Scanner réutilise le worker et le journal existants.
- `services/replay_indicator_service.py` : indicateurs réutilisés par
  les préfixes immuables des replays chronologiques du Strategy Lab.
- `app/qt_manual_demo_controller.py`, `ui/pages/manual_demo_panel.py` : ticket manuel de la GUI V2, confirmation par action, armement des ouvertures et réconciliation du pilote France 40 CFD. Le parcours LIVE exige l’option de lancement dédiée.
- `adapters/ig_manual_demo.py`, `services/manual_demo_execution.py` et
  `ui/pages/manual_demo_working_orders_panel.py` : ordres natifs STOP/LIMIT
  du pilote, vérification de risque, réservation, confirmation et relecture.
- `app/projections/barrier_demo.py`, `ui/pages/demo_barrier_panel.py` :
  qualification du KO et de la prime d’un contrat Barrière IG par compte et environnement.
- `app/projections/account*.py`, `app/projections/dashboard*.py` : snapshot REST compte IG typé fusionné aux métriques ACCOUNT temps réel attestées et au dashboard PAPER; positions et PnL réalisé restent locaux.
- `app/projections/scanner*.py` : cinq marchés configurés toujours visibles, prix/fraîcheur, progression OHLC, scores déterministes et raisons d'indisponibilité sans donnée inventée.
- `app/projections/scanner_observation.py` : état avant soumission pour le
  tableau de bord, construit avec le signal exact, sa validité et le flux
  actif. Le routeur impose la génération courante du compte.
- `app/projections/scanner_context.py` : validation intrajournalière des
  preuves de la veille pour le classement du Scanner et les contrôles
  d’actualité de la proposition.
- `app/projections/scanner_ticket_review.py` : échéance de la temporisation
  et réévaluation du candidat exact après la fenêtre. `ui/shell/page_router.py`
  transmet les notes de la veille à `ui/pages/watchlist_page.py`, qui suit
  les brouillons par contrat et vérifie leur origine à la confirmation.
- `ui/pages/paper_ticket_preparation.py`, `ui/ticket_view.py` : adoption
  explicite d’un candidat exact et revue du ticket de simulation. Le
  journal rattache les décisions et les faits de risque au signal attesté.
- `domain/proposal_risk_audit.py`, `utils/money.py` : preuves numériques de
  la décision et présentation des montants à deux décimales.
- `domain/proposal_scanner_audit.py`, `domain/proposal_close_audit.py` :
  provenance versionnée des étapes du ticket avant soumission et des
  faits de clôture locale. Le contrôleur Paper l’écrit dans le journal
  existant et `services/research_projection_service.py` la rattache au
  signal et à la position de la proposition exacte.
- `app/projections/paper_history*.py` : journal Paper append-only expurgé pour l'UI, sans payload interne ni mélange Paper/broker.
- `app/projections/paper_ticket.py` : contrôle préalable strict d'un produit catalogue exact avant préparation Paper; binding configuré, cotation live fraîche, métadonnées produit et devise attestée sont obligatoires, sans inférence par libellé.
- `app/projections/macro*.py`, `app/qt_macro_context_controller.py` : collecte RSS Fed/BCE uniquement sur action explicite; appel OpenAI consultatif distinct, borné, lancé seulement après aperçu et consentement à usage unique, sans exécution automatique.
- `app/qt_market_watch_controller.py`, `ui/pages/market_watch_panel.py` :
  veille en observation dans Macro / IA, collecte en worker Qt, démarrage et pause,
  affichage des échéances, de l’attribution et de la couverture par source.
- `adapters/official_market_watch.py`, `adapters/market_watch_discovery.py` :
  flux publics RSS et calendriers, découverte GDELT et recherche Tavily ciblée
  à quota partagé avec le runtime d’intelligence.
- `adapters/x_market_watch.py` : option X Recent Search pour deux comptes
  suivis, conditionnée par un jeton et le consentement à la découverte.
- `services/market_watch_service.py`, `domain/market_watch.py` :
  observation horodatée, déduplication et reprise du journal SQLite existant,
  couverture, retard des sources officielles et comparaison au consensus
  disponible à la date.
- `services/strategy_lab_dataset_service.py`, `services/strategy_lab_runner.py`,
  `services/strategy_lab_proposal_review.py` : jeu M1 segmenté,
  expériences par fenêtre et relecture des décisions Scanner archivées.
- `domain/market_sentiment.py`, `services/market_sentiment_service.py` et
  `ui/pages/market_sentiment_panel.py` : analyse expérimentale par marché et
  horizon, contributions explicites, risque calendrier et note technique lue
  dans le Scanner.
- `services/market_news_relevance.py` et `services/market_news_analysis.py` :
  tri par marché, sélection du dossier horodaté, interprétation OpenAI après
  consentement et calcul local avec citations et validité.
- `adapters/eurostat_gdp.py` : série trimestrielle de PIB français à cadence
  horaire dans la veille, contexte de fond du France 40 à réception attestée.
- `services/market_sentiment_replay_service.py` : comparaison de trois variantes
  sur les mêmes bougies avec réceptions de veille à la date de chaque décision,
  partition de test verrouillée disponible et résultats consultatifs.
- `services/market_sentiment_economics_service.py`, `app/replay_economics_cli.py` :
  simulation locale en trois variantes, exécutions après réception, coûts
  explicites, protections et risque communs, rapport de console en lecture seule.
- `services/replay_postmortem_service.py`, `services/replay_capacity_example.py` :
  rapprochement entre décision, refus et exécution avec export local par la
  commande existante. Le scénario de capacité vérifie les plafonds de 1, 2 et 3
  sur le portefeuille partagé du moteur de simulation.
- `app/projections/optimization*.py` : diagnostic local gouverné de l'aptitude du dataset; état `INSUFFICIENT_EVIDENCE`, blocages auditables et aucune proposition tant que versions/replay hors échantillon manquent.
- `app/ui_facade.py` : frontière de lecture consommée par le shell V2.
- `ui/shell/main_window_v2.py` : shell V2 opt-in, sans connecteur direct. Le bandeau compte utilise
  le contrôleur de session, et l’onglet DEMO se raccorde à son contrôleur manuel. Il active
  une liste de produits suivis distincte par environnement/compte et transforme leurs cotations
  PRICE exactes en bougies M1 de session sans les injecter dans le Scanner de références.
- `ui/shell/account_header.py` : connexion à gauche par sélecteur DEMO/LIVE et action média
  PLAY/STOP, identité cohérente avec nom/type broker et identifiant masqué, menu de comptes stable
  pendant les ticks, puis cartes Equity/Solde/Disponible/PnL à droite avec état financier sémantique.
- `ui/pages/dashboard_page.py`, `ui/models/position_table_model.py` : dashboard V2 read-only, KPIs Paper attestés, histogramme PnL période/devise et table Qt alimentés uniquement par projections; equity/% restent N/A sans snapshots historiques.
- `ui/pages/manual_demo_positions_panel.py` : vue des positions attestées
  d’IG DEMO réutilisée par le tableau de bord et les ordres. La consultation
  du tableau de bord réutilise le cache du contrôleur et la lecture initiale.
- `ui/pages/simulation_monitoring_panel.py` : propositions filtrables,
  détail des transitions et positions du journal de simulation. Les montants
  de la session se rattachent à l’identité de l’intention et du produit.
  Les tickets Scanner préparés ont leur propre état courant, transmis par
  `ui/models/scanner_ticket_status.py` avec les dernières transitions et
  les faits du contrôle de risque. Leur accès rouvre le ticket source.
- `ui/pages/scanner_page.py`, `ui/models/product_table_model.py`, `ui/models/scanner_market_table_model.py` : catalogue complet en premier onglet, filtre local instantané, ajout explicite d'un produit exact aux valeurs suivies, fraîcheur et quatre vues scanner par marché de référence.
- `ui/pages/watchlist_page.py`, `ui/pages/paper_ticket_preparation.py` : liste utilisateur initialement vide pour tout nouveau couple environnement/compte, ajout depuis le catalogue courant, retrait manuel et persistance des EPIC exacts sans transposition DEMO/LIVE. Le graphique est session-only sur le produit suivi; les signaux techniques ne sont projetés que lorsqu'un binding explicite les relie au Scanner et sont filtrés sur ce produit exact. La fiche de preuves et le brouillon de simulation restent évalués par le TicketBuilder/RiskEngine existant; après confirmation explicite par défaut à Non, seule une position locale peut être ouverte et aucune commande broker n'est exposée.
- `ui/pages/positions_page.py`, `ui/pages/history_page.py` : positions et historique d’ordres IG DEMO en lecture seule, alimentés par le contrôleur du ticket manuel, et positions PAPER dans Simulation. L’historique Paper conserve son journal filtrable, son PnL et ses statistiques par devise.
- `ui/pages/macro_page.py`, `ui/pages/diagnostics_page.py`, `ui/pages/settings_page.py` : actualités officielles à rafraîchissement manuel, analyse IA manuelle avec modèle/limite/aperçu/consentement, santé observée et réglages UI sans activation LIVE/AUTO.
- `ui/theme/tradingig_dark.qss` : palette centralisée des vues et contrôles natifs Qt, y compris inputs, combos/popups, états désactivés et scrollbars.
- `ui/chart_view.py` : graphique PyQtGraph réutilisé, avec surface, axes, chips et infobulles alignés sur le thème sombre; l'axe compact supprime les trous temporels sans fabriquer de bougies et utilise des corps larges avec libellés dédupliqués. Un vrai écart clôture→ouverture reste intact, est relié en pointillé ambré et son delta est explicité au survol. Environnement de données, EPIC source, base Bid/Mid/Ask, timeframe et dernier UTM sont affichés près du graphe pour empêcher une comparaison DEMO/LIVE ambiguë. Les lignes synthétiques Stop/Limit/KO ont été supprimées : seules la zone d'entrée, l'invalidation et la cible d'un signal projeté peuvent être superposées et désactivées individuellement.
- `services/paper_session.py` : frontière locale Paper indépendante d'IG; `services/analytics_service.py` agrège PnL et statistiques uniquement sur clôtures attestées.
- `services/scanner_runtime_batch_service.py` : scanner multi-marchés à bindings exacts.
- `services/strategy_lab_dataset_service.py` : sélection SQLite locale par période UTC,
  pagination et budget bornés, qualification warm-up/gaps et conversion déterministe en
  `ReplayDataset` sans chemin broker.
- `services/strategy_lab_runner.py`, `app/qt_strategy_lab_controller.py`,
  `ui/pages/strategy_lab_panel.py` : expérience bornée, replay et
  post-mortem de stratégies existantes sur un exemple ou des archives M1,
  comparaison des plafonds, annulation et export depuis la GUI V2.
- `adapters/ig_rest.py` : mutations broker bloquées par `LiveTradingDisabledError`.
- `adapters/ig_manual_demo.py`, `services/manual_demo_execution.py` : frontière d’écriture DEMO isolée, compte et contrat attestés, estimation par RiskEngine, réservation SQLite, confirmation et relecture IG. Le flux PRICE de ce produit reste disponible sous le budget partagé, indépendamment de la sélection du Catalogue.

## Commandes critiques
- `python -m pytest -q`
- `python -m ruff check --no-cache src tests`
- `trading-ig-assistant gui` : legacy par défaut.
- `trading-ig-assistant gui --ui v2` : shell V2 opt-in, connexion DEMO/LIVE,
  catalogue, Scanner, liste suivie, simulation et ordres manuels du pilote DEMO.

## Zones risquées
- Qt : workers, timers et modèles doivent rejoindre le thread GUI par signaux.
- Compte/streaming : conserver génération, confirmation du compte et abonnement unique.
- Données : OHLC de runtime `session-only`; aucun backfill/cache de démarrage implicite.
- Paper : sauvegarde/restauration uniquement sur action; aucun chemin vers IG.
- Secrets : keyring/environnement seulement; jamais dans config, logs ou projections.
