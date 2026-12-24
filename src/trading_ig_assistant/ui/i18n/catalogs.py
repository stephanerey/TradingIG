"""Stable message IDs used by the initial GUI V2 shell."""

CATALOGS: dict[str, dict[str, str]] = {
    "fr_FR": {
        "daily.home": "Espace de travail",
        "daily.positions": "Positions",
        "daily.orders": "Ordres différés",
        "daily.alerts": "Alertes",
        "daily.news": "Actualités",
        "daily.history": "Historique",
        "daily.simulations": "Simulations",
        "daily.instrument": "Valeur",
        "daily.bid": "Vente",
        "daily.ask": "Achat",
        "daily.change": "Variation",
        "daily.technical": "Signal technique",
        "daily.opinion": "Avis IA",
        "daily.situation": "Situation",
        "daily.favourites": "Favoris",
        "daily.universe": "Marchés analysés",
        "daily.all": "Toutes",
        "daily.watch": "À surveiller",
        "daily.opportunities": "Opportunités",
        "daily.search": "Rechercher une valeur",
        "daily.add": "Ajouter aux favoris",
        "daily.analysis": "Analyse TradingIG",
        "daily.ticket": "Ticket d’ordre",
        "daily.intraday": "Intraday simulé",
        "daily.remove": "Retirer des favoris",
        "daily.preview": "Voir la fiche",
        "daily.pause": "Passer en lecture seule",
        "daily.pause_effect": (
            "Bloque les nouveaux ordres et les modifications ou clôtures depuis "
            "TradingIG. Les positions restent ouvertes."
        ),
        "daily.discard": "Abandonner les modifications du ticket ?",
        "daily.local": (
            "Liste locale de ce compte. Ajouter ou retirer un contrat change les "
            "abonnements suivis, sans synchronisation des favoris avec IG."
        ),
        "daily.choose": "Choisir un contrat",
        "daily.back": "Retour à l’espace",
        "daily.outside": "Fiche hors favoris",
        "daily.waiting": "En attente de données",
        "daily.ai": "Mode IA",
        "daily.read_only": "Lecture seule",
        "daily.manual": "Gestion manuelle",
        "daily.automatic": "Automatique",
        "daily.proposals": "Propositions Scanner",
        "daily.pick": "Choisir une valeur",
        "daily.score": "Note technique du Scanner, sans estimation de probabilité de réussite.",
        "app.title": "TradingIG v{version} — Analyse et Simulation",
        "nav.dashboard": "Tableau de bord",
        "nav.scanner": "Marchés / Scanner",
        "nav.watchlist": "Valeurs suivies",
        "nav.positions": "Positions et ordres",
        "nav.history": "Historique / Analyses",
        "nav.macro": "Macro / IA",
        "watch.tab": "Veille mondiale",
        "sentiment.tab": "Note par marché",
        "sentiment.market": "Marché",
        "sentiment.horizon": "Horizon",
        "sentiment.horizon.intraday": "Intrajournalier · 6 h",
        "sentiment.horizon.day": "Journée · 24 h",
        "sentiment.horizon.week": "Contexte récent · 7 j",
        "sentiment.as_of": "Évalué le {stamp}",
        "sentiment.metric.technical": "Note technique",
        "sentiment.metric.sentiment": "Note d’actualité",
        "sentiment.metric.impact": "Impact",
        "sentiment.metric.confidence": "Confiance",
        "sentiment.tooltip.technical": "Note de 0 à 100 et direction du Scanner.",
        "sentiment.tooltip.sentiment": (
            "De −100 (baissier) à +100 (haussier). Le poids des faits décroît sur l’horizon."
        ),
        "sentiment.tooltip.impact": "Intensité des faits directionnels retenus sur cet horizon.",
        "sentiment.tooltip.confidence": "Qualité et concordance des preuves retenues.",
        "sentiment.bias.bullish": "Haussier",
        "sentiment.bias.bearish": "Baissier",
        "sentiment.bias.neutral": "Neutre",
        "sentiment.bias.unknown": "Direction inconnue",
        "sentiment.level.unknown": "Inconnu",
        "sentiment.level.low": "Faible",
        "sentiment.level.medium": "Modéré",
        "sentiment.level.high": "Élevé",
        "sentiment.confidence.unknown": "Inconnue",
        "sentiment.confidence.low": "Faible",
        "sentiment.confidence.medium": "Modérée",
        "sentiment.confidence.high": "Élevée",
        "sentiment.on_100": "{score} / 100",
        "sentiment.technical.unavailable": "Note du Scanner indisponible",
        "sentiment.technical.archived": "Calcul M1 archivé · {stamp}",
        "sentiment.technical.reconstructed": "Recalcul sur bougies M1 clôturées · {stamp}",
        "sentiment.longer_horizon": "Note disponible sur « {horizon} ».",
        "sentiment.technical.paused": "Scanner en pause",
        "sentiment.technical.stale": "{direction} · Données périmées",
        "sentiment.technical.warming": "{observed}/{required} bougies clôturées",
        "sentiment.technical.disconnected": "Connectez IG pour recevoir les bougies du Scanner.",
        "sentiment.technical.connecting": "Connexion à IG en cours.",
        "sentiment.technical.no_stream": "En attente du flux de cotations IG.",
        "sentiment.background.title": "Contexte de fond France",
        "sentiment.background.unknown": (
            "PIB trimestriel Eurostat indisponible. Actualisez la veille mondiale."
        ),
        "sentiment.background.release": (
            "PIB réel T{quarter} {year} · {change} % sur le trimestre · {source}"
        ),
        "sentiment.background.updated": "Données mises à jour le {stamp}",
        "sentiment.background.open_source": "Ouvrir la série Eurostat",
        "sentiment.background.tooltip": (
            "Le contexte de fond attribue 5 points par dixième de point de croissance "
            "trimestrielle du PIB, dans la limite de ±20. La note d’actualité couvre les "
            "annonces qualifiées sur l’horizon sélectionné."
        ),
        "sentiment.news.action": "Analyser l’actualité",
        "sentiment.news.action_hint": "Prépare un aperçu des titres qualifiés pour ce marché.",
        "sentiment.news.metric": "Note d’actualité · IA",
        "sentiment.news.evidence": "Actualités examinées par l’IA",
        "sentiment.news.fact": "Passage cité « {fact} »",
        "sentiment.news.local_score": "Règles locales {score}/100",
        "sentiment.news.status.idle": "Aperçu des titres qualifiés avant chaque appel OpenAI.",
        "sentiment.news.status.ready": "Faits cités {count} · {model} · jusqu’au {until}",
        "sentiment.news.status.busy": "OpenAI analyse les titres approuvés.",
        "sentiment.news.status.no_evidence": (
            "Aucune actualité qualifiée pour ce marché et cet horizon. "
            "Actualisez la veille ou essayez un horizon plus long."
        ),
        "sentiment.news.status.no_key": "Configurez OpenAI dans Paramètres pour lancer l’analyse.",
        "sentiment.news.status.failed": "Analyse indisponible. Réessayez depuis un nouvel aperçu.",
        "sentiment.news.status.expired": "Analyse périmée. Préparez un nouvel aperçu.",
        "sentiment.news.status.inconclusive": (
            "Les faits sélectionnés ne dégagent pas de biais exploitable · {model}"
        ),
        "sentiment.news.status.conflicting": "Les faits cités se contredisent · {model}",
        "sentiment.news.preview.title": "Aperçu de l’analyse d’actualité",
        "sentiment.news.preview.context": (
            "{market} · {horizon} · {model}\n"
            "Données au {stamp} · environ {estimate} jetons en entrée · {maximum} en sortie max."
        ),
        "sentiment.news.preview.facts": "Titres et dates transmis à OpenAI",
        "sentiment.news.preview.headline": (
            "{number}. {title}\n{source} · Publication {published} · Réception {received}"
        ),
        "sentiment.news.preview.notice": (
            "La confirmation autorise un appel OpenAI pouvant être facturé. "
            "La demande contient les métadonnées publiques des titres et le marché sélectionné."
        ),
        "sentiment.news.preview.send": "Envoyer à OpenAI",
        "sentiment.news.preview.cancel": "Annuler",
        "sentiment.news.reason.growth": "Activité et croissance",
        "sentiment.news.reason.prices": "Prix et inflation",
        "sentiment.news.reason.rates": "Taux et politique monétaire",
        "sentiment.news.reason.earnings": "Résultats d’entreprise",
        "sentiment.news.reason.energy": "Prix ou approvisionnement énergétique",
        "sentiment.news.reason.trade": "Commerce et chaînes d’approvisionnement",
        "sentiment.news.reason.financial_stability": "Stabilité financière",
        "sentiment.news.reason.geopolitics": "Risque géopolitique",
        "sentiment.news.reason.insufficient": "Titre trop peu précis",
        "sentiment.news.reason.irrelevant": "Lien avec le marché insuffisant",
        "sentiment.news.reason.mixed": "Effets opposés",
        "sentiment.news.reason.duplicate": "Même effet déjà compté",
        "sentiment.news.reason.regional_context": "Indicateur régional, contexte seulement",
        "sentiment.news.reason.national_release_without_consensus": (
            "Statistique publiée, consensus indisponible"
        ),
        "sentiment.news.reason.national_release_with_survey": (
            "Statistique comparée à l’enquête SPF"
        ),
        "sentiment.no_direction": "Preuves directionnelles insuffisantes",
        "sentiment.discordant": "Preuves contradictoires",
        "sentiment.risk": "Risque événementiel · {level}",
        "sentiment.timing.hold": "Temporiser jusqu’au {until}.",
        "sentiment.timing.upcoming": "Publication prévue à surveiller.",
        "sentiment.timing.distant": "Prochaine annonce officielle au-delà de cet horizon.",
        "sentiment.timing.date_only": "Échéance sans heure officielle. Fenêtre d’attente inconnue.",
        "sentiment.timing.clear": "Aucune fenêtre d’attente signalée par le calendrier reçu.",
        "sentiment.timing.unknown": "Couverture du calendrier insuffisante.",
        "sentiment.next_event": "{title} · {date} · {source}",
        "sentiment.open_event_source": "Ouvrir le calendrier",
        "sentiment.evidence": "Événements et contributions",
        "sentiment.column.evidence": "Événement",
        "sentiment.column.source": "Source",
        "sentiment.column.received": "Réception",
        "sentiment.column.weight": "Points",
        "sentiment.column.reason": "Interprétation",
        "sentiment.point_summary": "{total} points avant plafonnement",
        "sentiment.no_evidence": "Aucun événement exploitable sur ce marché et cet horizon.",
        "sentiment.valid_until": "Évalué sur cet horizon jusqu’au {stamp}",
        "sentiment.advisory": "Analyse indicative en observation.",
        "sentiment.calendar_partial": "Couverture du calendrier partielle ou inconnue",
        "sentiment.example.button": "Exemple expliqué",
        "sentiment.example.title": "Exemple fictif · Or Spot",
        "sentiment.example.body": (
            "Le communiqué fictif annonce une baisse des taux de la Fed. La règle associe "
            "cette annonce à un biais haussier pour l’or et lui attribue +35 points.\n\n"
            "L’annonce date d’une heure. Sur l’horizon de 6 h, il reste cinq sixièmes "
            "du poids initial. Calcul après arrondi · +35 × 5 ÷ 6 = +29. "
            "La note d’actualité vaut +29/100.\n\n"
            "Une conférence de la Fed est prévue dans 20 minutes. Le calendrier indique de "
            "temporiser jusqu’à 15 minutes après son début. La note d’actualité reste à +29."
        ),
        "sentiment.policy": "Règles {version}",
        "sentiment.reason.oil_supply_drop": "Baisse de l’offre, soutien possible au pétrole",
        "sentiment.reason.oil_supply_rise": "Hausse de l’offre, pression possible sur le pétrole",
        "sentiment.reason.fed_rate_cut": "Baisse des taux de la Fed, soutien possible à l’or",
        "sentiment.reason.fed_rate_hike": "Hausse des taux de la Fed, pression possible sur l’or",
        "sentiment.reason.fed_rate_hold": "Taux de la Fed inchangés",
        "sentiment.reason.unverified_source": "Source non confirmée pour la note",
        "sentiment.reason.unknown_publication_time": "Heure de publication inconnue",
        "sentiment.reason.unsupported_claim": "Direction non établie par les règles",
        "sentiment.reason.national_release_without_consensus": (
            "Statistique publiée, consensus indisponible"
        ),
        "sentiment.reason.national_release_with_survey": "Statistique comparée à l’enquête SPF",
        "sentiment.consensus.survey_gap": "Médiane enquête SPF {estimate} % · écart {gap} pts",
        "sentiment.consensus.survey_evidence": (
            "Fed de Philadelphie · enquête publiée le {day} · reçue le {received}\n{source}"
        ),
        "sentiment.value.us_real_gdp_annualized_qoq_pct": (
            "PIB réel américain, variation trimestrielle annualisée {value} %"
        ),
        "sentiment.reason.duplicate_evidence": "Même événement déjà compté",
        "watch.start": "Démarrer la veille",
        "watch.pause": "Suspendre la veille",
        "watch.refresh": "Actualiser",
        "watch.auto_start": "Veille au démarrage",
        "watch.auto_start_tooltip": (
            "Démarre la veille des sources publiques à l’ouverture. Tavily s’active séparément."
        ),
        "watch.auto_start_save_failed": "Préférence de démarrage non enregistrée",
        "watch.discovery": "Inclure les recherches Tavily",
        "watch.discovery_with_x": "Inclure les recherches Tavily et X",
        "watch.discovery_with_x_tooltip": (
            "Les recherches utilisent le quota Tavily. X est plafonné à 12 requêtes "
            "par lancement, avec facturation possible par X."
        ),
        "watch.discovery_tooltip": (
            "Découverte thématique et suivi ciblé de Trump et Musk selon le quota Tavily."
        ),
        "watch.events": "Événements",
        "watch.sources": "Sources et couverture",
        "watch.open_link": "Ouvrir la source",
        "watch.filter_label": "Filtrer les événements",
        "watch.filter.all": "Tous les événements",
        "watch.filter.news": "Publications",
        "watch.filter.scheduled": "Échéances",
        "watch.summary": "{state} · {available}/{total} sources disponibles",
        "watch.partial_summary": "Sources partielles : {count}",
        "watch.state.running": "Veille active",
        "watch.state.paused": "Veille suspendue",
        "watch.state.busy": "Collecte en cours",
        "watch.failure": "Collecte indisponible",
        "watch.events_empty": "Aucun événement pour cette sélection.",
        "watch.column.event": "Événement",
        "watch.column.source": "Source",
        "watch.column.markets": "Marchés",
        "watch.column.original_time": "Heure d’origine (UTC)",
        "watch.column.received_time": "Réception (UTC)",
        "watch.column.lag": "Retard",
        "watch.column.verification": "Attribution",
        "watch.column.status": "État",
        "watch.column.cadence": "Cadence",
        "watch.column.last_success": "Réussite (UTC)",
        "watch.column.next_due": "Prochaine lecture (UTC)",
        "watch.column.credits": "Crédits Tavily",
        "watch.column.gap": "Interruption",
        "watch.credits_tooltip": "Crédits utilisés à la dernière tentative.",
        "watch.gap_tooltip": "Interruption constatée au-delà de la cadence prévue.",
        "watch.column.useful": "Utile / lus",
        "watch.column.median_delay": "Retard médian",
        "watch.useful_tooltip": (
            "Faits officiels pertinents pour les marchés suivis / faits uniques au dernier relevé. "
            "Publications et révisions depuis 7 jours, échéances dans les 30 jours, "
            "enquêtes SPF récentes."
        ),
        "watch.median_delay_tooltip": (
            "Délai médian entre la publication officielle horodatée et la première réception, "
            "au dernier relevé ayant fourni des publications nouvelles."
        ),
        "watch.delay_sample": "Échantillon : {count} · {time}",
        "watch.time.scheduled": "Échéance · {time}",
        "watch.time.scheduled_date": "Échéance · {day}",
        "watch.time.scheduled_date_tooltip": "Heure de publication non annoncée.",
        "watch.time.published": "Publié · {time}",
        "watch.time.published_date": "Publié · {day}",
        "watch.time.published_date_tooltip": "Date publiée par la source. Heure inconnue.",
        "watch.time.updated": "Mis à jour · {time}",
        "watch.time.unknown": "Heure inconnue",
        "watch.time.first_receipt": "Première réception · {time}",
        "watch.time.evidence_receipt": "Réception de cette version · {time}",
        "watch.verification.official": "Officielle",
        "watch.verification.original_link": "Lien original repéré",
        "watch.verification.unconfirmed": "Non confirmée",
        "watch.market.us_tech_100": "US Tech 100",
        "watch.market.france_40": "France 40",
        "watch.market.germany_40": "Allemagne 40",
        "watch.market.spot_gold": "Or Spot",
        "watch.market.us_crude": "Pétrole US",
        "watch.source_status.idle": "En attente",
        "watch.source_status.available": "Disponible",
        "watch.source_status.partial": "Partielle",
        "watch.source_status.stale": "À actualiser",
        "watch.source_status.unavailable": "Indisponible",
        "watch.source_status.disabled": "Désactivée",
        "watch.source_status.quota": "Quota atteint",
        "watch.source_incomplete": "La source n’a pas pu être lue intégralement.",
        "watch.source_detail.invalid_feed_entries": "Certaines publications sont illisibles.",
        "watch.source_detail.x_access_denied": "X a refusé la clé ou les droits du projet.",
        "watch.source_detail.x_budget_exhausted": "Plafond de 12 requêtes X atteint.",
        "watch.source_detail.x_network_error": "X est temporairement inaccessible.",
        "watch.source_detail.x_page_incomplete": "Une seule page X est consultée à chaque relève.",
        "watch.source_detail.x_poll_too_soon": "La prochaine lecture X est différée.",
        "watch.source_detail.x_rate_limited": "X a appliqué une limite de fréquence.",
        "watch.source_detail.x_request_failed": "X a refusé la recherche.",
        "watch.source_detail.x_response_invalid": "Réponse X inutilisable.",
        "watch.source_detail.x_token_missing": "Le jeton X est absent.",
        "watch.source_detail.fed_statement_unconfirmed": (
            "La décision de taux n’a pas pu être lue dans le communiqué."
        ),
        "watch.source_detail.fed_statement_unreachable": (
            "Le communiqué de la Fed est temporairement inaccessible."
        ),
        "watch.last_attempt": "Dernière tentative · {time} UTC",
        "watch.duration.day": "{value} j",
        "watch.duration.hour": "{value} h",
        "watch.duration.minute": "{value} min",
        "watch.duration.second": "{value} s",
        "nav.diagnostics": "Diagnostics",
        "nav.settings": "Paramètres",
        "workspace.tools": "Outils",
        "workspace.manual_tools": "Ordres manuels",
        "nav.collapse": "Réduire la navigation",
        "nav.expand": "Déployer la navigation",
        "header.account": "Compte",
        "header.no_account": "Aucun compte",
        "header.environment": "Environnement",
        "header.execution": "Mode",
        "header.data": "Données",
        "header.ai": "IA",
        "header.connect": "Connecter",
        "header.connecting": "Connexion…",
        "header.connected": "Connecté ✓",
        "header.disconnect_action": "Déconnecter",
        "header.connect_help": "Ouvrir une session IG en lecture seule.",
        "header.connected_help": "Session IG connectée. Cliquez pour déconnecter.",
        "header.broker_busy_help": "Session IG connectée. Une opération est en cours.",
        "header.read_only_safety": (
            "{environment} · SIMULATION · aucun ordre IG"
        ),
        "header.manual_demo_safety": "DEMO · ordres manuels confirmés",
        "header.manual_live_safety": "LIVE · ordres réels sur confirmation",
        "header.account_family_cfd": "CFD",
        "header.account_family_options": "BARRIÈRES & OPTIONS",
        "header.account_family_spreadbet": "SPREAD BET",
        "header.account_family_shares": "ACTIONS",
        "header.account_family_unknown": "COMPTE IG",
        "header.account_connect_first": "Aucun compte — connectez DEMO ou LIVE",
        "header.account_selector_help": (
            "Comptes de l’environnement IG connecté. Pour changer entre DEMO et LIVE, "
            "déconnectez d’abord la session active."
        ),
        "header.account_metrics_unavailable": (
            "Equity IG : N/A · Solde : N/A · Disponible : N/A · PnL : N/A"
        ),
        "header.account_metrics": (
            "Equity IG : {equity} · Solde : {balance} · Disponible : {available} · PnL : {pnl}"
        ),
        "header.account_metrics_tooltip": "Données compte REST/flux reçues à {timestamp}",
        "header.metric.equity": "Equity IG",
        "header.metric.balance": "Solde",
        "header.metric.available": "Disponible",
        "header.metric.pnl": "PnL IG",
        "status.analysis": "ANALYSE",
        "status.paper": "SIMULATION LOCALE",
        "status.disconnected": "Déconnecté",
        "status.not_configured": "Non configurée",
        "status.ai.not_configured": "non configurée",
        "status.ai.configured": "configurée · lancement manuel",
        "status.ai.running": "analyse en cours",
        "status.ai.ready": "dernière analyse disponible",
        "status.ai.stale": "dernière analyse périmée",
        "status.unavailable": "Indisponible",
        "status.unknown": "Inconnu",
        "connection.busy": "Une opération de connexion est déjà en cours.",
        "connection.already_connected": "Un compte IG est déjà connecté.",
        "connection.profile_missing.demo": "Configurez d’abord le profil IG DEMO.",
        "connection.profile_missing.live": "Configurez d’abord le profil IG LIVE.",
        "connection.store_unavailable": "Le coffre de clés système est indisponible.",
        "connection.credentials_missing.demo": "Les identifiants DEMO sont absents du coffre.",
        "connection.credentials_missing.live": "Les identifiants LIVE sont absents du coffre.",
        "connection.not_connected": "Aucun compte IG n’est connecté.",
        "connection.account_unknown": "Ce compte n’appartient pas à la session active.",
        "connection.invalid_result": "La connexion a renvoyé un résultat invalide.",
        "connection.session_token_invalid": (
            "IG a refusé deux jetons de session successifs. Attendez environ une minute, puis "
            "reconnectez-vous. Les identifiants et la clé API ont bien été acceptés."
        ),
        "connection.config_save_failed": (
            "Le compte est connecté, mais le profil n’a pas pu être enregistré."
        ),
        "technical_journal.scan_failed": "Échec du calcul de l’analyse technique.",
        "technical_journal.write_failed": "Échec de l’enregistrement de l’analyse technique.",
        "technical_journal.closing": "Enregistrement des dernières analyses techniques…",
        "connection.closing": "Fermeture après la fin de l’opération de connexion…",
        "dashboard.scope.unavailable": (
            "Simulation indisponible — aucune donnée inventée"
        ),
        "dashboard.scope.paper": "SIMULATION LOCALE · état au {timestamp}",
        "dashboard.scope.ig_demo": "IG {ig_environment} · Lecture seule",
        "dashboard.tab.account": "Compte et positions",
        "dashboard.monitoring.summary": (
            "Prêts à confirmer {ready}  ·  En attente {waiting}  ·  Bloqués {blocked}"
            "  ·  Positions simulées ouvertes {positions}"
        ),
        "dashboard.ig_demo.positions_unchecked": "En attente de la lecture des positions chez IG.",
        "dashboard.ig_demo.positions_unavailable": (
            "Lecture des positions IG {ig_environment} indisponible."
        ),
        "dashboard.kpi.equity": "Equity",
        "dashboard.kpi.balance": "Solde compte IG",
        "dashboard.kpi.available": "Fonds disponibles",
        "dashboard.kpi.account_pnl": "PnL courant IG",
        "dashboard.kpi.margin": "Dépôt / marge IG",
        "dashboard.kpi.day_pnl": "PnL réalisé jour",
        "dashboard.kpi.week_pnl": "PnL réalisé semaine",
        "dashboard.kpi.month_pnl": "PnL réalisé mois",
        "dashboard.kpi.positions": "Positions simulées ouvertes",
        "dashboard.kpi.win_rate": "Taux de réussite",
        "dashboard.kpi.profit_factor": "Profit factor",
        "dashboard.kpi.drawdown": "Drawdown",
        "dashboard.positions.title": "Positions simulées ouvertes — lecture seule",
        "dashboard.positions.empty": "Aucune position simulée ouverte dans cette session.",
        "dashboard.performance.unavailable": "Historique de simulation indisponible.",
        "dashboard.performance.no_equity_history": (
            "Aucune courbe equity n’est affichée : aucun snapshot historique attesté. "
            "Les totaux ci-dessous, s’ils existent, sont uniquement du PnL réalisé."
        ),
        "dashboard.performance.period.day": "Jour",
        "dashboard.performance.period.week": "Semaine",
        "dashboard.performance.period.month": "Mois",
        "dashboard.performance.period.year": "Année",
        "dashboard.performance.mode.currency": "Montant réalisé",
        "dashboard.performance.mode.percent": "% du capital initial",
        "dashboard.performance.no_realized_pnl": (
            "Aucun PnL réalisé attesté pour cette période et cette devise."
        ),
        "dashboard.performance.percent_unavailable": (
            "N/A : aucun capital initial horodaté ne permet un pourcentage attesté."
        ),
        "dashboard.performance.realized_scope": (
            "PnL simulé réalisé · {currency} · {count} clôture(s) attestée(s)."
        ),
        "dashboard.ai.unavailable": (
            "Aucune proposition IA attestée. Rien n’est généré ni appliqué automatiquement."
        ),
        "dashboard.position.product": "Produit",
        "dashboard.position.direction": "Sens",
        "dashboard.position.quantity": "Quantité",
        "dashboard.position.entry": "Entrée",
        "dashboard.position.simulated_fill": "Modèle d’exécution simulée {version}",
        "dashboard.position.mark": "Prix valorisé",
        "dashboard.position.pnl": "PnL net estimé",
        "dashboard.position.stop": "Stop confirmé",
        "dashboard.position.status": "État",
        "catalogue.search": "Compléter depuis IG",
        "catalogue.follow": "Ajouter aux valeurs suivies",
        "scanner.follow.no_product": (
            "Aucun produit du catalogue courant ne correspond à {epic}. "
            "Choisissez un instrument précis depuis l’onglet Catalogue IG."
        ),
        "scanner.follow.choose_product": "Choisissez le produit à suivre pour {epic}.",
        "catalogue.query_placeholder": "Filtrer le catalogue à la volée…",
        "catalogue.empty": "Aucun inventaire local disponible. La navigation n’appelle pas IG.",
        "catalogue.inventory": (
            "Catalogue : {count} produit(s) · {visible} visible(s) · inventaire local "
            "{timestamp}. La saisie filtre localement sans appel IG."
        ),
        "catalogue.results": (
            "{visible}/{count} produit(s) visible(s) · dernier complément IG « {query} » · "
            "snapshot {timestamp}."
        ),
        "catalogue.analysis_unavailable": (
            "Analyse indisponible : aucune bougie clôturée attestée dans le runtime V2."
        ),
        "scanner.status.unavailable": "Scanner indisponible — aucune donnée inventée.",
        "scanner.status.summary": (
            "{visible}/{configured} marché(s) affiché(s) · état {state} · projection "
            "{timestamp}. Les scores restent INCONNU jusqu’aux bougies de session attestées."
        ),
        "scanner.column.market": "Marché de référence",
        "scanner.column.asset": "Classe",
        "scanner.column.last": "Dernier",
        "scanner.column.change": "Variation",
        "scanner.column.freshness": "Source / âge",
        "scanner.column.technical": "Technique",
        "scanner.column.context": "Contexte",
        "scanner.context.unknown": "INCONNU",
        "scanner.context.catalyst": "CATALYSEUR",
        "scanner.context.aligned": "ALIGNÉ",
        "scanner.context.caution": "PRUDENCE",
        "scanner.context.unfavorable": "DÉFAVORABLE",
        "scanner.context.no_evidence": (
            "Aucun contexte macro/IA attesté et applicable à ce produit."
        ),
        "scanner.context.veto_yes": "oui",
        "scanner.context.veto_no": "non",
        "scanner.context.tooltip": (
            "Contexte indicatif uniquement — ni recommandation, ni probabilité.\n"
            "Composants :\n{components}\nVeto sécurité : {veto}\n"
            "Raisons : {reasons}\nProvenance : {provenance}"
        ),
        "scanner.column.direction": "Direction",
        "scanner.column.decision": "Décision",
        "scanner.column.reason": "Raison",
        "scanner.column.evaluated": "Évalué à",
        "scanner.direction.unknown": "INCONNU",
        "scanner.direction.bullish": "HAUSSIER",
        "scanner.direction.bearish": "BAISSIER",
        "scanner.direction.neutral": "NEUTRE",
        "scanner.decision.unavailable": "INDISPONIBLE",
        "scanner.decision.candidate": "OPPORTUNITÉ",
        "scanner.decision.watch": "À SURVEILLER",
        "scanner.decision.no_trade": "NO_TRADE",
        "scanner.reason.session_ohlc_warming_up": ("Bougies de session : {observed}/{required}"),
        "scanner.reason.analysis_pending": "Analyse en attente ({observed} bougies)",
        "scanner.reason.no_confirmed_breakout": "Aucune cassure confirmée",
        "watchlist.analysis_pending": (
            "Analyse consultative en attente de données attestées suffisantes. "
            "Aucun ticket ni ordre n’est créé depuis cette vue."
        ),
        "watchlist.no_market": "Aucun marché de référence sélectionné.",
        "watchlist.no_product": "Aucun produit suivi",
        "barrier_demo.title": "Barrière et niveau de knock-out · IG {ig_environment}",
        "barrier_demo.quantity": "Quantité indicative",
        "barrier_demo.target": "Prime cible (points)",
        "barrier_demo.none": "Aucune",
        "barrier_demo.exposure.CALL": "Hausse (Call)",
        "barrier_demo.exposure.PUT": "Baisse (Put)",
        "barrier_demo.exposure.unknown": "Inconnue",
        "barrier_demo.from_label": " d’après le catalogue",
        "barrier_demo.contract": (
            "Exposition {side} · KO du sous-jacent {ko} · Échéance {expiry} · État IG {state}"
        ),
        "barrier_demo.quote": (
            "Prime d’achat {premium} points · Cotée {time} · Reçue {received}"
            " · {source} · Valeur par point et par contrat {unit_value}"
        ),
        "barrier_demo.source.rest": "Détails IG",
        "barrier_demo.source.stream": "Flux de prix IG",
        "barrier_demo.awaiting_details": "Détails IG du contrat exact non attestés.",
        "barrier_demo.missing.ko": "niveau de KO",
        "barrier_demo.missing.premium": "prime d’achat",
        "barrier_demo.missing.value": "devise ou valeur du point par contrat",
        "barrier_demo.missing.time": "cotation récente non différée",
        "barrier_demo.unavailable": "Chiffrage indisponible · Preuves manquantes {fields}",
        "barrier_demo.estimate": (
            "Prime totale {prime} {currency} · Perte maximale au KO {loss} {currency}"
            " · Résultat brut à la prime cible {target}"
        ),
        "barrier_demo.constraints": (
            "Estimations avant frais. Le KO appartient au contrat et le stop CFD est distinct."
            " Une Barrière Call ou Put"
            " s’ouvre à l’achat sur la plateforme IG. Envoi du KO par API publique non qualifié."
        ),
        "watchlist.remove_product": "Retirer de la liste",
        "watchlist.technical.summary": (
            "{market} · Direction {direction} · Décision {decision} · "
            "Technique {technical} · Contexte {context}\n"
            "Bougies clôturées observées : {observed}/{required} · Évalué : {evaluated}\n"
            "Raisons : {reasons}. Les scores sont des rangs explicables, pas des probabilités."
        ),
        "watchlist.technical.product_fallback": (
            "Source de repli : bougies M1 construites depuis les cotations PRICE du produit "
            "exact ; elles ne sont pas présentées comme le graphique du sous-jacent."
        ),
        "watchlist.technical.reference": "Analyse indicative du Scanner · Référence {epic}",
        "watchlist.technical.graph_indicators": (
            "Indicateurs du contrat disponibles dans l’onglet Graphique dès leur calcul."
        ),
        "watchlist.signal.strategy": "Stratégie",
        "watchlist.signal.product": "Produit",
        "watchlist.signal.direction": "Signal",
        "watchlist.signal.state": "Données",
        "watchlist.signal.entry": "Entrée",
        "watchlist.signal.invalidation": "Inv.",
        "watchlist.signal.target": "Obj.",
        "watchlist.signal.valid_until": "Expiration",
        "watchlist.technical.no_signal": (
            "Aucun signal de stratégie attesté n’est disponible pour ce marché."
        ),
        "watchlist.technical.detail": (
            "Signal : {signal_id} · Confiance : {confidence} · Qualité : {quality}\n"
            "Généré : {generated} · Valide jusqu’à : {valid_until}\n"
            "Raisons : {reasons}\nProvenance : {provenance}\n"
            "Caractéristiques attestées :\n{features}"
        ),
        "watchlist.plan.long": "Scénario haussier / LONG",
        "watchlist.plan.short": "Scénario baissier / SHORT",
        "watchlist.plan.no_trade": "NO_TRADE / Blocages",
        "watchlist.plan.unavailable": (
            "{direction} — aucun signal READY attesté. Aucune proposition n’est déduite."
        ),
        "watchlist.plan.scenario": (
            "{direction} · {strategy}\nProduit de preuve : {product}\n"
            "Entrée : {entry} · Invalidation : {invalidation} · Objectif : {target}\n"
            "Valide jusqu’à : {validity}\n"
            "Direction de marché uniquement ; aucun sens d’ordre IG n’est déduit."
        ),
        "watchlist.plan.blockers": (
            "Décision scanner : {decision}\nBlocages : {blockers}\n"
            "Aucun ticket ni ordre n’est généré depuis ce résumé."
        ),
        "chart.overlay.entry_min": "Entrée−",
        "chart.overlay.entry_max": "Entrée+",
        "chart.overlay.invalidation": "Inv.",
        "chart.overlay.target": "Obj.",
        "chart.overlay.fast_ema": "EMA R",
        "chart.overlay.slow_ema": "EMA L",
        "chart.overlay.support": "Sup.",
        "chart.overlay.resistance": "Rés.",
        "watchlist.overlay.title": "Signal affiché :",
        "watchlist.overlay.signal_option": "{strategy} · {direction} · {state}",
        "watchlist.overlay.data_ready": "Données prêtes",
        "watchlist.overlay.other_scope": "Niveaux du signal masqués sur cette échelle de graphique",
        "watchlist.overlay.signal_selector_tooltip": (
            "Choisissez la stratégie projetée sur le graphique. La ligne correspondante "
            "est sélectionnée dans Analyse technique ; les autres indicateurs prêts ne "
            "sont pas superposés à ce signal."
        ),
        "watchlist.overlay.entry": "Zone d’entrée",
        "watchlist.overlay.invalidation": "Invalidation",
        "watchlist.overlay.target": "Objectif",
        "watchlist.overlay.ema": "EMA",
        "watchlist.overlay.rsi": "RSI",
        "watchlist.overlay.structure": "Support / Résistance",
        "watchlist.overlay.indicator_panel": "Sous-graphe :",
        "watchlist.overlay.indicator_panel_tooltip": (
            "Un seul indicateur à échelle propre est affiché sous le prix."
        ),
        "watchlist.panel.none": "Aucun",
        "chart.panel.rsi.oversold": "Survente",
        "chart.panel.rsi.overbought": "Surachat",
        "chart.panel.macd.line": "MACD",
        "chart.panel.macd.signal": "Signal",
        "chart.panel.macd.histogram": "Histogramme",
        "watchlist.overlay.availability_tooltip": (
            "Une case est active uniquement si le signal sélectionné produit cette donnée."
        ),
        "watchlist.indicators.unavailable": (
            "Indicateurs : sélectionnez un signal technique attesté."
        ),
        "watchlist.indicators.graph_current": (
            "Indicateurs du graphique · {epic} · {timeframe}/{basis} · {count} bougies clôturées"
        ),
        "watchlist.indicators.graph_warming": "Historique continu insuffisant",
        "watchlist.indicators.snapshot": (
            "Instantané M1 du signal {strategy} · ATR : {atr} · RSI : {rsi}. "
            "Les courbes historiques ne sont pas inventées."
        ),
        "watchlist.indicators.snapshot_detailed": (
            "Signal affiché {strategy} · données utilisables par ce signal : {values}. "
            "Les autres indicateurs prêts pour le marché restent visibles dans l’onglet "
            "Analyse technique, mais ne sont pas appliqués à ce signal."
        ),
        "watchlist.indicators.none_for_signal": "aucun indicateur numérique disponible",
        "watchlist.indicators.atr": "ATR",
        "watchlist.indicators.rsi": "RSI",
        "watchlist.indicators.fast_ema": "EMA rapide",
        "watchlist.indicators.slow_ema": "EMA lente",
        "watchlist.indicators.support": "Support",
        "watchlist.indicators.resistance": "Résistance",
        "watchlist.indicators.heading": (
            "Indicateurs prêts pour le marché — toutes stratégies actives"
        ),
        "watchlist.indicator.column.name": "Indicateur",
        "watchlist.indicator.column.value": "Valeur",
        "watchlist.indicator.column.params": "Param.",
        "watchlist.indicator.column.state": "État",
        "watchlist.indicator.column.candles": "Bougies",
        "watchlist.indicator.column.source": "Source",
        "watchlist.indicator.state.ready": "PRÊT",
        "watchlist.indicator.state.warming_up": "CHAUFFE",
        "watchlist.indicator.state.invalid": "INVALIDE",
        "watchlist.indicator.name.ema": "EMA",
        "watchlist.indicator.name.atr": "ATR",
        "watchlist.indicator.name.rsi": "RSI",
        "watchlist.indicator.name.recent_levels": "Niveaux récents",
        "watchlist.indicator.name.volume_ratio": "Ratio volume",
        "watchlist.indicator.component.support": "Support",
        "watchlist.indicator.component.resistance": "Résistance",
        "watchlist.indicator.tooltip": (
            "Raisons : {reasons}\nProvenance :\n{provenance}"
        ),
        "watchlist.ai.unavailable": (
            "UNKNOWN — aucune analyse IA spécifique et attestée n’est associée à {market} "
            "({epic}) dans cette session. Ouvrir Macro / IA permet un appel consultatif manuel "
            "avec consentement ; changer d’onglet ne déclenche aucun appel OpenAI."
        ),
        "watchlist.ai.unavailable_reasons": (
            "Raisons : {reasons}. Vérifiez les sources puis lancez manuellement une analyse "
            "consultative depuis Macro / IA."
        ),
        "watchlist.ai.scope_global": "contexte global de marché",
        "watchlist.ai.scope_mismatch": (
            "{market} — la dernière analyse IA est hors périmètre (portée : {scope})."
        ),
        "watchlist.ai.scope_mismatch_detail": (
            "Aucun biais propre à cette valeur n’est déduit d’une analyse portant sur un autre "
            "instrument. Ouvrez Macro / IA pour examiner ou relancer l’analyse."
        ),
        "watchlist.ai.stale": (
            "{market} — analyse consultative périmée ({scope}). Générée : {generated} · "
            "valide jusqu’à : {valid_until}. Relancez l’analyse avant toute interprétation."
        ),
        "watchlist.ai.summary": (
            "{market} — analyse consultative ({scope})\n"
            "Biais : {bias} · risque événementiel : {risk} · indice interne non calibré : "
            "{confidence}\n"
            "Générée : {generated} · valide jusqu’à : {valid_until}\n"
            "Synthèse : {summary}\nDrapeaux : {flags}\n"
            "Une portée globale décrit le contexte commun et non un biais propre à cette "
            "valeur. Cette analyse n’est ni un ordre ni une probabilité de réussite."
        ),
        "watchlist.ai.sources": "Sources utilisées ({count}) :\n{sources}",
        "watchlist.ai.open_macro": "Ouvrir Macro / IA",
        "watchlist.history.session_only": (
            "Historique strictement limité à cette session · EPIC {epic}\n"
            "Bougies M1 observées : {candles} · Première : {first} · Dernière : {last}\n"
            "Aucun historique IG, backtest ou trade n’est inventé ou rechargé automatiquement."
        ),
        "positions.safety": (
            "Lecture seule · positions simulées locales séparées des données broker IG · "
            "aucune action de modification ou clôture disponible."
        ),
        "positions.broker_unavailable": (
            "Données broker positions/ordres non chargées dans le runtime V2. "
            "Aucune donnée n’est simulée."
        ),
        "positions.paper_empty": "Aucune position simulée ouverte dans cette session.",
        "positions.broker_unchecked": "Rafraîchissez la vue pour vérifier les positions chez IG.",
        "positions.broker_checked": "Dernière lecture chez IG le {timestamp} (heure locale).",
        "positions.broker_empty": (
            "Aucune position ouverte · dernière lecture chez IG le {timestamp} (heure locale)."
        ),
        "positions.safety_manual_demo": (
            "IG DEMO manuel pour les positions au marché. "
            "En attente pour les ordres STOP et LIMIT. IG LIVE est en lecture seule."
        ),
        "positions.safety_manual_live": (
            "IG LIVE · Compte réel. Chaque ordre exige une confirmation explicite."
        ),
        "manual_live.confirm_title": "IG LIVE · Confirmer l’opération réelle",
        "manual_live.confirm_text": "Ta confirmation enverra cette opération au compte IG réel.",
        "manual_live.confirm_yes": "Envoyer sur IG LIVE",
        "manual_demo.error.live_disabled": "Le lancement courant utilise IG LIVE en lecture seule.",
        "manual_demo.error.live_openings_disarmed": (
            "Autorisez les ouvertures pour ce compte LIVE et préparez à nouveau l’opération."
        ),
        "manual_demo.tab": "IG {ig_environment} manuel",
        "manual_demo.unavailable": "Connectez un compte CFD IG {ig_environment} admissible.",
        "manual_demo.ready": (
            "Compte IG {ig_environment} connecté. Rafraîchissez les positions du courtier."
        ),
        "manual_demo.entry_group": "Ouverture au marché · CFD IG {ig_environment}",
        "manual_demo.product": "Contrat IG",
        "manual_demo.product_prompt": "Choisir le contrat du pilote",
        "manual_demo.direction": "Sens",
        "manual_demo.direction_prompt": "Choisir le sens",
        "manual_demo.buy": "Achat (BUY)",
        "manual_demo.sell": "Vente (SELL)",
        "manual_demo.quantity": "Quantité (taille minimale IG requise)",
        "manual_demo.stop_distance": "Distance du stop (points)",
        "manual_demo.limit_distance": "Limite de prise de bénéfice (points)",
        "manual_demo.limit_placeholder": "Facultative",
        "manual_demo.knockout_note": (
            "Le niveau de knock-out (KO) se règle sur les produits Barrières."
        ),
        "manual_demo.stop_estimate": "Perte indicative au stop {value}",
        "manual_demo.limit_estimate": "Gain brut indicatif {value}",
        "manual_demo.estimate_tooltip": "Estimation hors spread, glissement et frais.",
        "manual_demo.arm_openings": "Autoriser les ouvertures pour cette session {ig_environment}",
        "manual_demo.prepare_open": "Préparer l’ouverture",
        "manual_demo.positions": "Positions du courtier · IG {ig_environment}",
        "manual_demo.refresh": "Rafraîchir",
        "manual_demo.reconcile": "Relire l’état chez IG",
        "manual_demo.epic": "EPIC",
        "manual_demo.size": "Quantité",
        "manual_demo.entry_level": "Entrée",
        "manual_demo.stop": "Stop",
        "manual_demo.limit": "Limite",
        "manual_demo.currency": "Devise",
        "manual_demo.position_read_only": "Ce type de position est consultable en lecture seule.",
        "manual_demo.stop_level": "Nouveau niveau du stop",
        "manual_demo.prepare_stop": "Préparer le resserrement",
        "manual_demo.prepare_close": "Préparer la clôture",
        "manual_demo.confirm_title": "IG {ig_environment} · Confirmer l’opération",
        "manual_demo.confirm_text": "Vérifie les paramètres avant l’envoi à IG {ig_environment}.",
        "manual_demo.confirm_yes": "Confirmer l’envoi",
        "manual_demo.confirm_no": "Annuler",
        "manual_demo.confirm.open": "Ouvrir une position au marché avec un stop de protection",
        "manual_demo.confirm.stop": "Resserrer le stop de la position",
        "manual_demo.confirm.close": "Clôturer intégralement la position au marché",
        "manual_demo.confirm.pending_create": "Placer un ordre en attente chez IG {ig_environment}",
        "manual_demo.confirm.pending_edit": "Modifier l’ordre en attente sélectionné",
        "manual_demo.confirm.pending_cancel": "Annuler l’ordre en attente sélectionné",
        "manual_demo.confirm.previous_entry": "Seuil de déclenchement actuel {value}",
        "manual_demo.confirm.entry": "Seuil de déclenchement {value}",
        "manual_demo.pending.confirm.expiry": "Validité · {value}",
        "manual_demo.pending.heading": "Ordres en attente chez IG {ig_environment}",
        "manual_demo.pending.new": "Nouvel ordre en attente · France 40 au comptant (CFD EUR)",
        "manual_demo.pending.direction": "Sens",
        "manual_demo.pending.type": "Type d’ordre",
        "manual_demo.pending.type.limit": "Limite (LIMIT)",
        "manual_demo.pending.type.stop": "Déclenchement (STOP)",
        "manual_demo.pending.type_hint": (
            "LIMIT attend un retour à un cours plus favorable. STOP attend un franchissement."
        ),
        "manual_demo.pending.size": "Quantité",
        "manual_demo.pending.entry": "Seuil de déclenchement",
        "manual_demo.pending.stop": "Distance du stop de protection (pts)",
        "manual_demo.pending.target": "Distance de prise de bénéfice (pts)",
        "manual_demo.pending.column.entry": "Seuil",
        "manual_demo.pending.column.stop": "Stop (pts)",
        "manual_demo.pending.column.target": "Objectif (pts)",
        "manual_demo.pending.epic": "Contrat · Devise",
        "manual_demo.pending.expiry": "Validité",
        "manual_demo.pending.expiry_enabled": "Fixer une échéance UTC",
        "manual_demo.pending.gtc": "Jusqu’à annulation",
        "manual_demo.pending.native": "Une fois confirmé, le seuil est surveillé côté IG.",
        "manual_demo.pending.prepare": "Préparer l’ordre",
        "manual_demo.pending.edit": "Modifier l’ordre sélectionné",
        "manual_demo.pending.cancel": "Annuler l’ordre sélectionné",
        "manual_demo.pending.unchecked": "Lecture des ordres en attente chez IG {ig_environment}.",
        "manual_demo.pending.empty": "Aucun ordre en attente sur ce compte IG {ig_environment}.",
        "manual_demo.pending.checked": "Ordres relus chez IG à {timestamp}.",
        "manual_demo.pending.keep_target": "Vide · conserver l’objectif actuel",
        "manual_demo.pending.estimates": (
            "Au stop {loss} EUR · À l’objectif {gain} EUR · Montants bruts indicatifs"
        ),
        "manual_demo.pending.read_only": "Ordre consultable · Hors du périmètre du pilote manuel.",
        "manual_demo.pending.confirmed": (
            "Opération confirmée par IG {ig_environment}. Ordres relus."
        ),
        "manual_demo.pending.confirmed_list_unavailable": (
            "Opération confirmée par IG {ig_environment}. La liste est temporairement indisponible."
        ),
        "manual_demo.error.working_orders_unavailable": (
            "Lecture des ordres IG {ig_environment} indisponible."
        ),
        "manual_demo.error.working_order_changed": (
            "L’ordre en attente a changé ou n’est plus disponible. Relisez la liste IG."
        ),
        "manual_demo.error.trigger_level": (
            "Le seuil doit rester du côté requis du cours pour ce sens et ce type d’ordre."
        ),
        "manual_demo.error.working_order_expiry": "Choisissez une échéance UTC encore à venir.",
        "manual_demo.error.working_order_risk": "La modification doit respecter le risque initial.",
        "manual_demo.confirm.account": "Compte IG {ig_environment} {account}",
        "manual_demo.confirm.pilot_account": (
            "Les ordres seront liés à ce compte {ig_environment}."
        ),
        "manual_demo.confirm.market": "{epic} · {side}",
        "manual_demo.confirm.size": "Quantité {value}",
        "manual_demo.confirm.quote": "Cours indicatif {value}",
        "manual_demo.confirm.stop_distance": "Distance du stop {value} points",
        "manual_demo.confirm.limit_distance": "Limite de prise de bénéfice à {value} points",
        "manual_demo.confirm.previous_stop": "Stop actuel {value}",
        "manual_demo.confirm.stop_level": "Nouveau stop {value}",
        "manual_demo.confirm.fx": (
            "Change {pair} · {bid} / {offer} · frais estimés {fee} %"
        ),
        "manual_demo.confirm.at_stop": "Perte estimée au stop avec frais {value} {currency}",
        "manual_demo.confirm.after_fees": "Gain estimé à la limite avec frais {value} {currency}",
        "manual_demo.confirm.loss": "Perte estimée avec spread et glissement {value} {currency}",
        "manual_demo.confirm.gain": "Gain brut indicatif à la limite {value} {currency}",
        "manual_demo.confirm.budget": "Plafond de risque disponible {value} {currency}",
        "manual_demo.confirm.slippage": "Le cours et la perte effective peuvent différer.",
        "manual_demo.working": "Vérification IG {ig_environment} en cours…",
        "manual_demo.prepared": "Opération préparée. Vérifiez le récapitulatif.",
        "manual_demo.cancelled": "Opération annulée.",
        "manual_demo.submitted": (
            "Opération confirmée par IG {ig_environment}. Positions actualisées."
        ),
        "manual_demo.refreshed": "Positions du compte IG {ig_environment} actualisées.",
        "manual_demo.reconciled": (
            "Vérification terminée. Positions du compte IG {ig_environment} actualisées."
        ),
        "manual_demo.submission.not_sent": "Ordre non envoyé. {reason}",
        "manual_demo.error.context_changed": (
            "Le contexte IG {ig_environment} a changé. Vérifiez le compte actif."
        ),
        "manual_demo.error.busy": "Une opération IG {ig_environment} est en cours.",
        "manual_demo.error.pending": (
            "Opération en attente de vérification. Relisez l’état chez IG."
        ),
        "manual_demo.error.uncertain": (
            "Résultat IG incertain. Utilisez « Relire l’état chez IG » "
            "avant toute nouvelle tentative."
        ),
        "manual_demo.error.rejected": "Ordre refusé par IG {ig_environment}.",
        "manual_demo.error.invalid_input": (
            "Vérifiez les paramètres de l’ordre et les règles du contrat."
        ),
        "manual_demo.error.account": (
            "IG n’a pas confirmé un compte CFD {ig_environment} actif dans la devise requise."
        ),
        "manual_demo.error.market": (
            "Les conditions du marché IG ne permettent pas cette opération."
        ),
        "manual_demo.error.quote": "Un cours IG en temps réel suffisamment récent est requis.",
        "manual_demo.error.open_position": (
            "IG signale une position ouverte sur le compte {ig_environment} sélectionné."
        ),
        "manual_demo.error.working_order": (
            "IG signale un ordre en attente sur le compte {ig_environment} sélectionné."
        ),
        "manual_demo.error.account_scope": (
            "Le compte sélectionné est hors du périmètre d’ouverture de ce pilote CFD "
            "{ig_environment}."
        ),
        "manual_demo.error.exposure_unavailable": (
            "Impossible de vérifier les positions et ordres en attente du compte IG "
            "{ig_environment}."
        ),
        "manual_demo.error.position_cap": (
            "Le plafond de positions et d’ordres en attente du compte est atteint."
        ),
        "manual_demo.error.amount_cap": "Cette opération dépasserait le plafond du montant engagé.",
        "manual_demo.error.exposure_unresolved": "Un ordre IG reste à réconcilier.",
        "manual_demo.error.ledger": (
            "L’historique IG ne permet pas de vérifier la limite de perte du jour."
        ),
        "manual_demo.error.fx_unavailable": "Cotation de change IG absente ou périmée.",
        "manual_demo.error.fx_changed": "Change modifié. Vérifiez à nouveau le ticket.",
        "manual_demo.error.risk": "Les limites de risque bloquent cette opération.",
        "manual_demo.error.changed": "Les conditions ont changé. Préparez à nouveau l’opération.",
        "manual_demo.error.spread_changed": (
            "Le spread a augmenté depuis la préparation. Préparez à nouveau l’opération."
        ),
        "manual_demo.error.dealing_rules_changed": (
            "Le stop ou la limite ne respecte plus les règles de distance d’IG. Vérifiez le ticket."
        ),
        "manual_demo.error.session_attestation": (
            "IG n’a pas confirmé le compte actif juste avant l’envoi. Vérifiez la "
            "connexion {ig_environment}."
        ),
        "manual_demo.error.blocked": (
            "Les ouvertures sont bloquées pour cette session {ig_environment}."
        ),
        "manual_demo.error.expired": "Le récapitulatif a expiré. Préparez à nouveau l’opération.",
        "manual_demo.error.position": (
            "IG n’a pas confirmé une position compatible avec cette opération."
        ),
        "manual_demo.error.unavailable": (
            "La vérification IG {ig_environment} a échoué. Vérifiez l’état du compte."
        ),
        "positions.pending_unavailable": (
            "Aucun ordre broker en attente n’est chargé dans la V2. Aucune donnée n’est simulée."
        ),
        "positions.order_history_unavailable": (
            "Historique des ordres broker non chargé. Le journal de simulation local reste "
            "disponible "
            "dans Historique / Analyses."
        ),
        "positions.history.title": "Ordres du courtier · IG {ig_environment}",
        "positions.history.unchecked": (
            "Rafraîchissez pour consulter les 30 derniers jours chez IG."
        ),
        "positions.history.unavailable": "Impossible de charger l’historique IG {ig_environment}.",
        "positions.history.checked": "30 derniers jours · dernière lecture chez IG le {timestamp}.",
        "positions.history.empty": "Aucune opération de position sur les 30 derniers jours.",
        "positions.history.truncated": "Affichage limité aux activités les plus récentes.",
        "positions.history.date": "Date (heure locale)",
        "positions.history.operation": "Opération",
        "positions.history.market": "Marché",
        "positions.history.price": "Cours",
        "positions.history.status": "Statut",
        "positions.history.open": "Ouverture",
        "positions.history.amend": "Modification du stop ou de la limite",
        "positions.history.close": "Clôture",
        "positions.history.partial_close": "Clôture partielle",
        "positions.history.position": "Opération de position",
        "positions.history.pending_order": "Activité d’ordre en attente",
        "positions.history.pending_created": "Ordre en attente créé",
        "positions.history.pending_edited": "Ordre en attente modifié",
        "positions.history.pending_removed": "Ordre en attente supprimé",
        "positions.history.pending_filled": "Ordre en attente exécuté",
        "positions.history.accepted": "Acceptée",
        "positions.history.rejected": "Refusée",
        "positions.history.unknown": "Indéterminé",
        "positions.alerts_empty": (
            "Aucune alerte locale observée dans cette session. L’inbox persistante et les "
            "notifications externes ne sont pas encore activées."
        ),
        "paper.save": "Sauvegarder la simulation",
        "paper.restore": "Restaurer la dernière session",
        "paper.local_only": "Stockage local uniquement — aucune transmission à IG.",
        "paper.save_empty": "Aucun état de simulation à sauvegarder.",
        "paper.save_succeeded": "Session de simulation sauvegardée localement.",
        "paper.save_failed": "Sauvegarde de la simulation refusée : {detail}",
        "paper.restore_missing": "Aucune base de simulation locale à restaurer.",
        "paper.restore_empty": "La base locale ne contient aucune sauvegarde de simulation.",
        "paper.restore_succeeded": (
            "Dernière session de simulation restaurée localement — aucune transmission à IG."
        ),
        "paper.restore_failed": "Restauration de la simulation refusée : {detail}",
        "paper.restore_title": "Restaurer la session de simulation",
        "paper.restore_question": (
            "Remplacer la session de simulation locale courante par la dernière sauvegarde ?"
        ),
        "paper.stop": "Resserrer le stop simulé",
        "paper.stop_title": "Stop simulé local",
        "paper.stop_question": "Nouveau niveau de stop :",
        "paper.stop_invalid": "Niveau de stop invalide.",
        "paper.stop_succeeded": "Stop simulé local mis à jour et attesté.",
        "paper.stop_failed": "Mise à jour du stop simulé refusée : {detail}",
        "paper.close": "Clôturer la position simulée",
        "paper.close_title": "Clôturer la position simulée",
        "paper.close_question": (
            "Clôturer localement la position {position_id} au dernier prix exécutable ?"
        ),
        "paper.close_succeeded": "Position simulée clôturée localement.",
        "paper.close_failed": "Clôture simulée refusée : {detail}",
        "paper.open_title": "Confirmer l’ouverture simulée locale",
        "paper.open_question": (
            "Ouvrir cette position dans la session de simulation locale uniquement ?\n\n"
            "Produit exact : {product}\nMarché canonique : {underlying}\n"
            "Sens d’ordre : {direction}\nQuantité : {quantity}\nEntrée simulée : {entry}\n"
            "Stop : {stop}\nObjectif : {target}\nKO : {knockout}\n"
            "Perte estimée : {loss} {currency}\nCoûts estimés : {costs} {currency}\n"
            "Source prix : {source}\nHorodatage : {timestamp}\n\n"
            "Cette action n’envoie aucun ordre à IG."
        ),
        "paper.open_succeeded": "Position ouverte dans la session de simulation locale.",
        "paper.open_invalid": "Soumission de simulation invalide.",
        "paper.scanner_changed": "Le signal du Scanner a changé. Réexaminez la proposition.",
        "paper.open_stale": "Ouverture simulée refusée : la cotation a expiré.",
        "paper.open_expired": "Ouverture simulée refusée : le brouillon a expiré.",
        "paper.open_failed": "Ouverture simulée refusée : {detail}",
        "paper.ticket.preparation_safety": (
            "Préparation en mode simulation. Le produit IG exact, son binding canonique et une "
            "cotation temps réel fraîche sont obligatoires. L’ouverture locale exige une "
            "évaluation RiskEngine puis une confirmation explicite ; aucun ordre n’est envoyé à IG."
        ),
        "paper.ticket.select_product": (
            "Double-cliquez un produit exact dans Catalogue IG pour préparer son contrôle."
        ),
        "paper.ticket.ready": (
            "PRÊT POUR PRÉPARATION — identité, binding et cotation sont attestés. "
            "La confirmation de simulation locale reste obligatoire."
        ),
        "paper.ticket.prepare_draft": "Préparer le brouillon simulé",
        "paper.ticket.back_to_evidence": "Revenir aux contrôles",
        "paper.ticket.withdraw": "Écarter le ticket",
        "paper.ticket.withdraw_tooltip": (
            "Consigner l’abandon du ticket dans le journal de simulation"
        ),
        "paper.ticket.withdrawn": "Ticket écarté et journalisé.",
        "paper.ticket.archive_failed": "Le ticket reste disponible. Son archivage a échoué.",
        "paper.ticket.observation_failed": "L’enregistrement de cette évaluation a échoué.",
        "paper.ticket.blocked": "{status} — la préparation de simulation est bloquée.",
        "paper.ticket.field": "Contrôle",
        "paper.ticket.value": "Valeur attestée",
        "paper.ticket.product": "Produit",
        "paper.ticket.product_epic": "EPIC produit exact",
        "paper.ticket.product_type": "Type de produit",
        "paper.ticket.underlying": "Marché canonique",
        "paper.ticket.reference_epic": "EPIC de référence",
        "paper.ticket.binding_provenance": "Provenance du binding",
        "paper.ticket.metadata_source": "Source des métadonnées",
        "paper.ticket.currency": "Devise",
        "paper.ticket.deal_constraints": "Contraintes produit",
        "paper.ticket.bid_offer": "Bid / Offer",
        "paper.ticket.market_status": "État du marché",
        "paper.ticket.quote_source": "Source / réception",
        "paper.ticket.blocker": "Blocage",
        "paper.ticket.reason.EXACT_PRODUCT_BINDING_REQUIRED": (
            "Binding exact produit→marché absent ; aucune déduction par nom ou EPIC"
        ),
        "paper.ticket.reason.PRODUCT_TYPE_UNKNOWN": "Type de produit inconnu",
        "paper.ticket.reason.PRODUCT_CURRENCY_UNAVAILABLE": "Devise produit indisponible",
        "paper.ticket.reason.BID_OFFER_UNAVAILABLE": "Bid/Offer indisponible",
        "paper.ticket.reason.BID_OFFER_INVALID": "Bid/Offer invalide",
        "paper.ticket.reason.MARKET_NOT_CONFIRMED_TRADEABLE": (
            "Marché non confirmé TRADEABLE"
        ),
        "paper.ticket.reason.LIVE_QUOTE_REQUIRED": "Cotation Lightstreamer requise",
        "paper.ticket.reason.LIVE_QUOTE_STALE": "Cotation temps réel périmée",
        "paper.ticket.reason.BROKER_DELAYED": "Cotation broker différée",
        "paper.ticket.reason.IG_ENVIRONMENT_REQUIRED": "Environnement IG explicite requis",
        "paper.ticket.reason.IG_ACCOUNT_REQUIRED": "Compte IG explicite requis",
        "diagnostics.service": "Service",
        "diagnostics.state": "État",
        "diagnostics.summary": "Résumé",
        "diagnostics.observed": "Observé à",
        "diagnostics.reasons": "Raisons",
        "diagnostics.service.ig-rest": "IG REST",
        "diagnostics.service.ig-streaming": "IG Streaming",
        "diagnostics.service.openai": "OpenAI",
        "diagnostics.openai.type": "Type de requête",
        "diagnostics.openai.started": "Tentative (heure locale)",
        "diagnostics.openai.finished": "Fin (heure locale)",
        "diagnostics.openai.state": "État réseau",
        "diagnostics.openai.model": "Modèle",
        "diagnostics.openai.markets": "Marchés",
        "diagnostics.openai.detail": "Détail",
        "diagnostics.openai.empty": "Aucune tentative de requête OpenAI observée.",
        "diagnostics.openai.notice": "Suivi des tentatives et des réponses réseau OpenAI.",
        "diagnostics.openai.unavailable": "Non renseigné",
        "diagnostics.openai.pending": "En attente",
        "diagnostics.openai.no_detail": "Aucun détail",
        "diagnostics.openai.request_body": "Contenu de la requête",
        "diagnostics.openai.response_body": "Contenu de la réponse",
        "diagnostics.openai.select": "Sélectionnez une requête.",
        "diagnostics.openai.body_unavailable": "Contenu indisponible pour cette requête.",
        "diagnostics.openai.awaiting_response": "En attente du retour réseau.",
        "diagnostics.openai.kind.plans_web": "Plans de marché · recherche Web",
        "diagnostics.openai.kind.plans_structured": "Plans de marché · analyse structurée",
        "diagnostics.openai.kind.watch_automatic": "Veille · analyse automatique",
        "diagnostics.openai.kind.watch_manual": "Veille · analyse manuelle",
        "diagnostics.openai.kind.unknown": "Type non renseigné",
        "diagnostics.openai.state.started": "Tentative en cours",
        "diagnostics.openai.state.response": "Réponse réseau reçue",
        "diagnostics.openai.state.failed": "Échec réseau ou HTTP",
        "diagnostics.openai.state.unknown": "État non renseigné",
        "diagnostics.service.paper-sqlite": "SQLite / simulation",
        "diagnostics.service.official-news": "Actualités officielles",
        "diagnostics.public_watch": "Veille mondiale",
        "diagnostics.public_watch.waiting": "En attente des premiers relevés",
        "diagnostics.public_watch.error": "Erreur de collecte",
        "diagnostics.public_watch.paused": "Veille suspendue",
        "diagnostics.public_watch.collecting": "Collecte publique active",
        "diagnostics.public_watch.unavailable": "Aucun relevé récent disponible",
        "diagnostics.public_watch.coverage": "{available}/{total} sources publiques à jour",
        "diagnostics.status.ready": "PRÊT",
        "diagnostics.status.warming_up": "EN ATTENTE",
        "diagnostics.status.stale": "PÉRIMÉ",
        "diagnostics.status.unavailable": "INDISPONIBLE",
        "diagnostics.status.not_applicable": "NON APPLICABLE",
        "diagnostics.summary.connected": "Connecté",
        "diagnostics.summary.connecting": "Connexion en cours",
        "diagnostics.summary.disconnected": "Déconnecté",
        "diagnostics.summary.live": "Flux actif",
        "diagnostics.summary.not_configured": "Non configuré",
        "diagnostics.summary.empty_session": "Session locale vide",
        "diagnostics.summary.unsaved_changes": "Modifications non sauvegardées",
        "diagnostics.summary.snapshot_saved": "Snapshot sauvegardé",
        "diagnostics.summary.error": "Erreur de persistance",
        "diagnostics.summary.metadata_available": "Métadonnées disponibles",
        "diagnostics.summary.not_collected": "Collecte non lancée",
        "diagnostics.summary.configured": "Configuré — action manuelle requise",
        "diagnostics.summary.last_request_available": "Dernière analyse disponible",
        "diagnostics.summary.last_request_stale": "Dernière analyse périmée",
        "diagnostics.summary.ready": "Prêt",
        "diagnostics.summary.running": "Analyse en cours",
        "diagnostics.quality.market": "Marché",
        "diagnostics.quality.epic": "EPIC source",
        "diagnostics.quality.basis": "Prix",
        "diagnostics.quality.resolution": "Unité",
        "diagnostics.quality.candles": "Bougies",
        "diagnostics.quality.first": "Première (UTC)",
        "diagnostics.quality.last": "Dernière (UTC)",
        "diagnostics.quality.age": "Âge",
        "diagnostics.quality.gaps": "Trous",
        "diagnostics.quality.state": "État / motifs",
        "diagnostics.quality.status.ready": "Disponible",
        "diagnostics.quality.status.degraded": "À vérifier",
        "diagnostics.quality.status.unavailable": "Indisponible",
        "diagnostics.quality.no_attested_candles": "Bougies vérifiées absentes",
        "diagnostics.quality.stale": "Dernière bougie ancienne",
        "diagnostics.quality.summary": (
            "{total} série(s) dans les archives · {degraded} à vérifier."
        ),
        "diagnostics.quality.empty": "Aucune série de bougies disponible ici.",
        "diagnostics.quality.archive_hint": (
            "Double-cliquez sur une série M1 pour préparer son replay."
        ),
        "diagnostics.quality.archive_unavailable": (
            "Cette série ne peut pas être sélectionnée pour un nouveau replay."
        ),
        "diagnostics.no_active_probe": (
            "Aucune sonde active n’est lancée depuis cette page. "
            "Seuls les événements réellement observés sont présentés."
        ),
        "settings.connections_summary": (
            "{environment} · Connexion de base en lecture seule\n"
            "Les ordres LIVE manuels exigent l’option de lancement. AUTO reste désactivé."
        ),
        "settings.markets_summary": "{bindings} binding(s) produit/marché exact(s) configuré(s).",
        "settings.strategies_summary": (
            "Seuil opportunité : {candidate}/100\nSeuil surveillance : {watch}/100\n"
            "Les changements de stratégie ne sont pas exposés dans ce lot."
        ),
        "settings.risk_summary": (
            "Les protections existantes restent actives. Aucun réglage de risque n’est "
            "modifié automatiquement."
        ),
        "settings.ai_summary": (
            "IA consultative uniquement. Aucun appel externe ni modification de paramètre "
            "sans consentement explicite."
        ),
        "settings.notifications_summary": "Notifications avancées non configurées.",
        "settings.advanced_summary": (
            "Configuration avancée en lecture seule dans ce lot. "
            "Les secrets ne sont jamais affichés."
        ),
        "history.period": "Période",
        "history.period_key": "Clé",
        "history.amount": "PnL réalisé",
        "history.events": "Événements",
        "history.journal_scope": (
            "Journal append-only de la session de simulation locale. Les payloads internes ne sont "
            "pas exposés dans cette vue."
        ),
        "history.journal_filter": "Filtrer par événement, marché ou corrélation…",
        "history.timestamp": "Horodatage",
        "history.event_type": "Événement",
        "history.instrument": "Instrument",
        "history.correlation": "Corrélation",
        "history.pnl": "PnL",
        "history.pnl_status": "Statut PnL",
        "history.statistics_scope": (
            "Clôtures simulées réalisées et attestées uniquement. Les devises ne sont jamais "
            "fusionnées ; un échantillon réduit reste exploratoire."
        ),
        "history.metric": "Métrique",
        "history.value": "Valeur",
        "history.win_rate": "Taux de réussite",
        "history.profit_factor": "Profit factor",
        "history.drawdown": "Drawdown réalisé maximal",
        "history.pnl_scope": (
            "Totaux de simulation issus du journal append-only, par période et devise. "
            "Ils ne constituent pas une courbe d’equity broker."
        ),
        "history.journal_unavailable": (
            "Journal détaillé non projeté dans le runtime V2. Aucun trade historique n’est inventé."
        ),
        "history.statistics_unavailable": (
            "Statistiques indisponibles tant que les trades clôturés qualifiés "
            "ne sont pas projetés."
        ),
        "history.ai_unavailable": (
            "Aucune proposition IA attestée. Aucun paramètre ne peut être appliqué automatiquement."
        ),
        "optimization.status.insufficient": (
            "INSUFFICIENT_EVIDENCE · {count} clôture(s) simulée(s) attestée(s). "
            "Aucune proposition n’est générée tant que le dataset et le replay ne sont "
            "pas qualifiés."
        ),
        "optimization.safety": (
            "Diagnostic local uniquement · aucune donnée envoyée à une IA externe · "
            "aucun paramètre modifiable depuis cette vue."
        ),
        "optimization.scope_summary": "Périmètre : {scope} · évaluation {timestamp}",
        "optimization.evidence": "Preuve / contrôle",
        "optimization.value": "Valeur",
        "optimization.scope": "Périmètre",
        "optimization.closed_trades_scope": "Positions clôturées en simulation locale",
        "optimization.closed_trades": "Trades clôturés attestés",
        "optimization.currencies": "Devises séparées",
        "optimization.dataset_version": "Version du dataset",
        "optimization.external_ai": "Envoi IA externe",
        "optimization.not_authorized": "NON AUTORISÉ",
        "optimization.proposals": "Propositions consultatives",
        "optimization.blocker": "Blocage",
        "optimization.reason.NO_ATTESTED_CLOSED_TRADES": "Aucun trade clôturé attesté",
        "optimization.reason.SAMPLE_SIZE_EXPLORATORY": "Effectif inférieur à 30 — exploratoire",
        "optimization.reason.MULTI_CURRENCY_REQUIRES_SEPARATE_SCOPES": (
            "Plusieurs devises : analyses séparées requises"
        ),
        "optimization.reason.DATASET_NOT_VERSIONED": "Dataset non versionné",
        "optimization.reason.STRATEGY_VERSION_UNAVAILABLE": "Version de stratégie absente",
        "optimization.reason.PARAMETER_VERSION_UNAVAILABLE": "Version des paramètres absente",
        "optimization.reason.OUT_OF_SAMPLE_REPLAY_NOT_RUN": "Replay hors échantillon non exécuté",
        "optimization.reason.EXTERNAL_AI_NOT_AUTHORIZED": "Transmission IA externe non autorisée",
        "macro.ai_safety": (
            "Sources, fraîcheur, consentement et coût doivent être attestés avant tout appel IA."
        ),
        "macro.news_unavailable": "Aucun fournisseur d’actualités attesté n’est configuré.",
        "macro.calendar_unavailable": (
            "Calendrier indisponible : configurez TRADING_ECONOMICS_API_KEY puis validez "
            "explicitement le test potentiellement facturé dans les paramètres. Aucun "
            "événement n’est inventé."
        ),
        "macro.context_unavailable": "Contexte global INCONNU — aucune donnée inventée.",
        "macro.ai_unavailable": (
            "Aucun snapshot IA. Aucun appel externe n’est lancé depuis cette page."
        ),
        "macro.ai_model": "Modèle OpenAI",
        "macro.ai_tokens": "Sortie maximale",
        "macro.ai_consent": "J’autorise cet appel OpenAI unique potentiellement facturé.",
        "macro.ai_consent_detail": (
            "Jusqu’à 5 articles sélectionnés seront transmis avec leurs extraits, sources "
            "et dates ; aucun compte, ticket, ordre ou position IG."
        ),
        "macro.ai_run": "Lancer l’analyse IA consultative",
        "macro.ai_run_tooltip": (
            "Appel OpenAI unique après consentement. Le résultat ne modifie aucun paramètre "
            "et ne crée aucun ordre."
        ),
        "macro.ai_payload_preview": (
            "Aperçu avant consentement : {count} source(s), environ {input_tokens} tokens "
            "d’entrée, maximum {tokens} tokens de sortie, coût OpenAI estimé ${cost:.6f} "
            "et jusqu’à {extract_credits} crédit(s) Tavily Extract. Aucune donnée IG sensible."
        ),
        "macro.ai_evidence_used": "Extraits effectivement utilisés par la dernière analyse",
        "macro.ai_evidence_selected": "Extraits présélectionnés pour la prochaine analyse",
        "macro.ai_open_source": "Ouvrir la source sélectionnée",
        "macro.ai_excerpt": "Extrait utilisé",
        "macro.ai_excerpt_unavailable": "Contenu indisponible — métadonnées uniquement",
        "macro.ai_result_not_run": (
            "Aucune analyse IA n’a encore été lancée pour cette sélection. Le résultat "
            "apparaîtra ici après consentement explicite."
        ),
        "macro.ai_source_breakdown_empty": "Aucune source n’est encore prête pour l’IA.",
        "macro.ai_source_breakdown": (
            "Sources candidates pour le prochain appel : {total} titre(s) maximum — "
            "Tavily {tavily}, sources officielles {official}, GDELT {gdelt}."
        ),
        "macro.ai_outdated_for_collection": (
            "Cette analyse précède la dernière collecte : relancez-la explicitement pour "
            "inclure les nouvelles données Tavily/GDELT."
        ),
        "macro.ai_key_missing": (
            "OPENAI_API_KEY absente. Configurez la clé dans "
            "Paramètres > API & fournisseurs de données."
        ),
        "macro.ai_news_required": (
            "Rafraîchissez d’abord les sources officielles éligibles pour fournir des preuves."
        ),
        "macro.ai_ready_to_run": (
            "Analyse prête. Vérifiez l’aperçu, choisissez le modèle et cochez le consentement."
        ),
        "macro.ai_running": "Analyse OpenAI consultative en cours…",
        "macro.ai_ready": "Résultat consultatif · {model} · {timestamp}",
        "macro.ai_result": (
            "Synthèse : {summary}\n\nBiais : {bias}\nRisque événementiel : {risk}\n"
            "Confiance interne non calibrée : {confidence}\nDrapeaux : {flags}\n"
            "Preuves citées : {sources}\nValide jusqu’à : {validity}\n\n"
            "Aucun paramètre ni ordre n’a été créé ou modifié."
        ),
        "macro.ai_provider_official": "Source officielle",
        "macro.ai_source_citation": "• {provider} — {headline} ({source})",
        "macro.ai_busy": "Une collecte ou analyse Macro/IA est déjà en cours.",
        "macro.ai_invalid_request": "Modèle ou limite de sortie IA invalide.",
        "macro.ai_failed": "L’analyse OpenAI a échoué sans exposer de détail sensible.",
        "macro.ai_failed_retry": (
            "La demande a échoué avant de produire un résultat exploitable. Vérifiez la "
            "connexion et la clé, puis cochez de nouveau le consentement pour réessayer. "
            "Aucun ordre n’a été créé ou modifié."
        ),
        "macro.ai_persistence_failed": (
            "Le résultat IA est disponible, mais son archivage local a échoué."
        ),
        "macro.ai_attempt_unavailable": (
            "Tentative IA terminée sans résultat conforme · {timestamp} · diagnostic sûr : "
            "{reasons}."
        ),
        "macro.ai_unavailable_result": (
            "Décision : WAIT\nBiais : UNKNOWN\nRisque événementiel : UNKNOWN\n"
            "Diagnostic sûr : {reasons}\n\nLa réponse du fournisseur était absente, "
            "incomplète ou non conforme au contrat. Une limite de sortie trop basse peut "
            "notamment tronquer une réponse structurée ; 1000 jetons est la valeur conseillée.\n\n"
            "Aucun paramètre ni ordre n’a été créé ou modifié."
        ),
        "macro.ai_invalid_result": "La réponse IA ne respecte pas le contrat attendu.",
        "macro.news_refresh": "Actualiser l’analyse marché",
        "macro.news_refresh_tooltip": (
            "Collecte bornée RSS Fed/BCE, GDELT et Tavily Basic si configuré. "
            "Le quota est vérifié."
        ),
        "macro.news_refreshing": "Actualisation des métadonnées marché en cours…",
        "macro.news_ready": (
            "{count} actualité(s) issue(s) de {providers} fournisseur(s) · collecte "
            "{timestamp}. Aucun sentiment de marché ni signal d’ordre n’est déduit."
        ),
        "macro.news_failed": "Couverture actualités indisponible : {reasons}",
        "macro.intelligence.events": "Événements normalisés et dédupliqués",
        "macro.intelligence.sources": "Métadonnées sources collectées",
        "macro.intelligence.tavily_highlights": "Ce que Tavily vient d’ajouter",
        "macro.intelligence.tavily_highlights_count": (
            "Ce que Tavily vient d’ajouter — {count} résultat(s) récent(s)"
        ),
        "macro.intelligence.no_tavily_item": (
            "Aucun résultat Tavily dans cette collecte. Vérifiez l’activation et actualisez."
        ),
        "macro.intelligence.time_unknown": "heure non fournie",
        "macro.intelligence.show_raw": "Afficher les métadonnées techniques",
        "macro.intelligence.hide_raw": "Masquer les métadonnées techniques",
        "macro.intelligence.not_collected": "Aucune collecte effectuée.",
        "macro.intelligence.contribution": (
            "Apport visible — Tavily : {tavily} actualité(s) · sources officielles : "
            "{official} · GDELT : {gdelt}. Les titres sont des preuves à examiner, pas une "
            "recommandation de trading."
        ),
        "macro.intelligence.gdelt_limited": "GDELT · LIMITÉ TEMPORAIREMENT (HTTP 429)",
        "macro.intelligence.gdelt_network": "GDELT · INJOIGNABLE (RÉSEAU)",
        "macro.intelligence.gdelt_http_error": "GDELT · ERREUR DU SERVICE HTTP",
        "macro.intelligence.gdelt_empty": "GDELT · AUCUN RÉSULTAT RÉCENT",
        "macro.intelligence.gdelt_disabled": "GDELT · DÉSACTIVÉ",
        "macro.intelligence.tavily_empty": "Tavily · AUCUN RÉSULTAT RÉCENT",
        "macro.intelligence.tavily_network": "Tavily · INJOIGNABLE (RÉSEAU)",
        "macro.intelligence.tavily_quota": "Tavily · QUOTA ÉPUISÉ",
        "macro.intelligence.tavily_http_error": "Tavily · ERREUR DU SERVICE HTTP",
        "macro.intelligence.tavily_provider_error": "Tavily · RÉPONSE INEXPLOITABLE",
        "macro.intelligence.tavily_disabled": "Tavily · NON CONFIGURÉ",
        "macro.intelligence.verification": "Vérification",
        "macro.intelligence.quota": (
            "Tavily {used}/{limit} · aujourd’hui {today} · reste {remaining}"
        ),
        "macro.intelligence.freshness": "Fraîcheur · {status}",
        "macro.calendar_explanation": (
            "Tavily et GDELT recherchent des actualités publiées ; ils ne fournissent pas un "
            "calendrier économique futur structuré. Aucun événement futur n’est donc déduit de "
            "leurs titres. Un connecteur de calendrier dédié reste nécessaire."
        ),
        "macro.context_observed": (
            "Couverture factuelle observée. Aucun biais haussier ou baissier n’est inventé."
        ),
        "macro.context_coverage": (
            "{total} titre(s) répartis sur {providers} fournisseur(s) · fraîcheur {freshness}. "
            "La table indique les thèmes couverts ; la direction de marché reste INCONNUE "
            "jusqu’à une analyse explicitement lancée."
        ),
        "macro.context.category": "Thème observé",
        "macro.context.items": "Nombre de titres",
        "macro.news.published": "Publié à",
        "macro.news.source": "Source",
        "macro.news.headline": "Titre",
        "macro.news.category": "Catégorie",
        "macro.news.importance": "Importance",
        "catalogue.busy": "Une recherche catalogue est déjà en cours.",
        "catalogue.not_connected": "Connectez d’abord le compte DEMO en lecture seule.",
        "catalogue.invalid_query": "La recherche doit contenir entre 3 et 100 caractères.",
        "catalogue.context_changed": "Résultat ignoré : le contexte de compte a changé.",
        "catalogue.cache_invalid": "L’inventaire local IG est illisible et a été ignoré.",
        "stream.start": "Suivre la sélection en direct",
        "stream.stop": "Arrêter le direct",
        "stream.not_connected": "Connectez d’abord un compte IG en lecture seule.",
        "stream.chart_group_degraded": (
            "IG refuse le flux graphique groupé ; nouvelle tentative marché par marché."
        ),
        "stream.chart_market_unavailable": (
            "Certains graphiques de référence ne sont pas autorisés sur ce compte IG ; "
            "les cotations des produits restent actives."
        ),
        "stream.price_group_degraded": (
            "IG refuse ce lot de cotations ; isolation automatique marché par marché."
        ),
        "stream.price_market_unavailable": (
            "Un produit visible n’est pas disponible en flux sur ce compte IG ; "
            "les autres cotations restent actives."
        ),
        "stream.product_unknown": "Sélection absente du catalogue courant.",
        "stream.unavailable": "Le compte IG ne fournit pas de point d’accès temps réel.",
        "stream.state.disconnected": "Flux direct arrêté — sélectionnez un produit.",
        "stream.state.connecting": "Connexion au flux pour {epic}…",
        "stream.state.connected": "Flux connecté pour {epic}; abonnement en cours…",
        "stream.state.subscribing": "Abonnement limité à {epic}…",
        "stream.state.subscribed_waiting_first_tick": (
            "{epic} abonné — attente de la première cotation."
        ),
        "stream.state.live": "{epic} en direct — Bid/Offer/Variation mis à jour par IG.",
        "stream.state.reconnecting": "Reconnexion du flux {epic}…",
        "stream.state.stale": "Flux {epic} interrompu ou périmé.",
        "stream.state.failed": "Flux {epic} indisponible.",
        "stream.state.unknown": "État du flux {epic} : non déterminé.",
        "stream.coverage": (
            "Flux IG : {subscribed}/39 cotation(s), dont {priority} marché(s) prioritaire(s) "
            "permanent(s), + compte · {total} ligne(s) filtrée(s) · état {state}."
        ),
        "stream.short.disconnected": "déconnecté",
        "stream.short.connecting": "connexion",
        "stream.short.connected": "connecté",
        "stream.short.subscribing": "abonnement",
        "stream.short.subscribed_waiting_first_tick": "attente de cotation",
        "stream.short.live": "temps réel",
        "stream.short.reconnecting": "reconnexion",
        "stream.short.stale": "périmé",
        "stream.short.failed": "indisponible",
        "catalogue.column.name": "Marché",
        "catalogue.column.live": "●",
        "catalogue.live.header_tooltip": "Fraîcheur de la cotation",
        "catalogue.live.updated": "Cotation mise à jour par le flux IG courant.",
        "catalogue.live.not_updated": "Cotation non mise à jour par le flux IG courant.",
        "catalogue.column.epic": "EPIC",
        "catalogue.column.type": "Produit",
        "catalogue.column.direction": "Direction",
        "catalogue.column.asset": "Classe",
        "catalogue.column.bid": "Bid",
        "catalogue.column.offer": "Offer",
        "catalogue.column.change": "Variation",
        "catalogue.column.source": "Source",
        "catalogue.column.status": "Statut",
        "macro.title": "Contexte marché",
        "macro.empty": "Contexte indisponible — aucune donnée inventée",
        "macro.ribbon.news_ready": (
            "Veille disponible · {news} actualité(s) / {providers} fournisseur(s) · "
            "analyse IA non disponible"
        ),
        "macro.ribbon.news_tooltip": (
            "Dernière collecte attestée : {collected}\n"
            "État IA : {reasons}\n"
            "Contexte consultatif uniquement ; aucune exécution n’est déclenchée."
        ),
        "macro.ribbon.ai_ready": (
            "Biais {bias} · risque {risk} · confiance {confidence} · "
            "{news} actualité(s) / {providers} fournisseur(s)"
        ),
        "macro.ribbon.ai_tooltip": (
            "Synthèse : {summary}\nValide jusqu’à : {validity}\nDrapeaux : {flags}\n"
            "Contexte consultatif uniquement ; aucune exécution n’est déclenchée."
        ),
        "page.empty.title": "Fondation GUI V2",
        "page.empty.body": "Cette page attend une projection attestée du runtime unique.",
        "page.empty.no_network": "L’ouverture de cette page ne déclenche aucun appel réseau.",
        "settings.language": "Langue",
        "ig_profiles.provider_notice": (
            "IG DEMO et IG LIVE ont chacun leur profil dans le coffre Windows. "
            "Pour les autres fournisseurs, le coffre est prioritaire sur les variables "
            "d’environnement."
        ),
        "ig_profiles.identifier": "Identifiant API",
        "ig_profiles.password": "Mot de passe",
        "ig_profiles.api_key": "Clé API",
        "ig_profiles.show": "Afficher",
        "ig_profiles.hide": "Masquer",
        "ig_profiles.save": "Enregistrer / remplacer",
        "ig_profiles.delete": "Supprimer",
        "ig_profiles.test": "Tester en lecture seule",
        "ig_profiles.configured": "Profil configuré dans le coffre Windows",
        "ig_profiles.missing": "Profil non configuré",
        "ig_profiles.saved": "Enregistré · laisser vide pour conserver",
        "ig_profiles.test_status": "Dernier test : {status} · Dernière réussite : {date}",
        "ig_profiles.untested": "Non testé",
        "ig_profiles.testing": "En cours…",
        "ig_profiles.success": "Réussi",
        "ig_profiles.failed": "Échec de la connexion ou de la lecture IG",
        "ig_profiles.confirm_delete": (
            "Supprimer les identifiants enregistrés du profil IG {profile} ?"
        ),
        "ig_profiles.required": "Renseignez l’identifiant, le mot de passe et la clé de ce profil.",
        "ig_profiles.store_error": "Le coffre Windows n’a pas pu traiter ce profil.",
        "ig_profiles.disconnect_first": (
            "Déconnectez IG et attendez la fin de l’opération en cours."
        ),
        "ig_profiles.save_before_test": "Enregistrez les modifications avant de lancer le test.",
        "ig_profiles.config_error": "Les paramètres locaux n’ont pas pu être enregistrés.",
        "ig_profiles.wait_before_close": "Attendez la fin du test IG avant de fermer TradingIG.",
        "settings.theme": "Thème",
        "tab.overview": "Vue d’ensemble",
        "tab.performance": "Performance",
        "tab.simulation_monitoring": "Suivi simulation",
        "tab.dashboard_ig_demo": "IG {ig_environment}",
        "monitor.proposals": "Propositions journalisées",
        "monitor.positions": "Positions simulées liées",
        "monitor.transitions": "Historique de la proposition (UTC)",
        "monitor.filter.state": "État",
        "monitor.filter.product": "Instrument",
        "monitor.filter.strategy": "Stratégie",
        "monitor.filter.period": "Période",
        "monitor.status.all": "Tous les états",
        "monitor.status.watching": "À suivre",
        "monitor.status.executed": "Exécutées",
        "monitor.status.refused": "Refusées ou en échec",
        "monitor.status.withdrawn": "Écartées avant ouverture",
        "monitor.status.previous_review": "Préparations précédentes",
        "monitor.status.expired": "Expirées",
        "monitor.all_products": "Tous",
        "monitor.all_strategies": "Toutes",
        "monitor.period.all": "Historique chargé",
        "monitor.period.today": "Aujourd’hui (UTC)",
        "monitor.period.7d": "7 derniers jours (UTC)",
        "monitor.column.product": "Instrument",
        "monitor.column.strategy": "Stratégie",
        "monitor.column.state": "État",
        "monitor.column.reason": "Motif",
        "monitor.column.updated_utc": "Mise à jour (UTC)",
        "monitor.column.valid_utc": "Validité (UTC)",
        "monitor.column.direction": "Sens",
        "monitor.column.quantity": "Quantité",
        "monitor.column.entry": "Entrée",
        "monitor.column.mark": "Prix / sortie",
        "monitor.column.protection": "Stop / objectif",
        "monitor.column.pnl": "PnL net simulé",
        "monitor.state.detected": "Détectée",
        "monitor.state.watching": "À surveiller",
        "monitor.state.previous_review": "Préparation précédente",
        "monitor.state.qualified": "Qualifiée",
        "monitor.state.blocked": "Refusée par le risque",
        "monitor.state.rejected": "Refusée",
        "monitor.state.cancelled": "Annulée",
        "monitor.state.approved": "Confirmée",
        "monitor.state.submitted": "Soumise en simulation",
        "monitor.state.executed": "Exécutée",
        "monitor.state.failed": "Échec de simulation",
        "monitor.state.expired": "Expirée",
        "monitor.state.closed": "Clôturée",
        "monitor.reason.account_unconfirmed": "Compte non confirmé",
        "monitor.reason.account_inactive": "Compte inactif",
        "monitor.reason.fx_incomplete": "Conversion de devises indisponible",
        "monitor.reason.exposure_incomplete": "Exposition incomplète",
        "monitor.reason.invalid_equity": "Capital indisponible",
        "monitor.reason.loss_estimate_unknown": "Perte estimée indisponible",
        "monitor.reason.daily_loss_limit": "Plafond de perte journalière atteint",
        "monitor.reason.per_trade_limit": "Plafond de risque par trade atteint",
        "monitor.reason.reward_risk_below_minimum": "Rapport gain/risque inférieur au minimum",
        "monitor.reason.ko_loss_limit": "Plafond de perte au KO atteint",
        "monitor.reason.global_exposure_limit": "Plafond global atteint",
        "monitor.reason.underlying_exposure_limit": "Plafond de positions sur le marché atteint",
        "monitor.reason.duplicate_intent": "Soumission déjà connue",
        "monitor.reason.stale_price": "Prix périmé",
        "monitor.reason.market_closed": "Marché fermé",
        "monitor.reason.product_unsupported": "Produit non pris en charge",
        "monitor.reason.local_simulation_proposal_detected": "Proposition détectée",
        "monitor.reason.risk_inputs_attested": "Éléments de risque vérifiés",
        "monitor.reason.risk_rejected": "Contrôle du risque défavorable",
        "monitor.reason.local_simulation_confirmed": "Simulation confirmée",
        "monitor.reason.local_paper_broker_submission": "Ticket transmis au simulateur",
        "monitor.reason.local_simulation_fill_confirmed": "Entrée simulée confirmée",
        "monitor.reason.local_simulation_position_closed": "Clôture simulée confirmée",
        "monitor.reason.scanner_ticket_withdrawn": "Ticket écarté par l’opérateur",
        "monitor.reason.scanner_ticket_expired": "Signal expiré avant soumission",
        "monitor.other_reason": "Voir le détail du motif",
        "monitor.direction.buy": "Achat",
        "monitor.direction.sell": "Vente",
        "monitor.direction.wait": "En attente",
        "monitor.manual_strategy": "Manuelle",
        "monitor.unavailable": "Journal de simulation indisponible.",
        "monitor.empty": "Simulation locale · Aucune proposition journalisée pour ce compte.",
        "monitor.summary": (
            "Simulation locale · {count}/{total} propositions chargées affichées. "
            "Détectées aujourd’hui (UTC) {today} · Qualifiées {qualified} · "
            "Bloquées {blocked} · À suivre {waiting}. "
            "Positions liées sans clôture journalisée {open}."
        ),
        "monitor.detail": "{product} · {strategy} · Détectée {detected} · Valide jusqu’au {expiry}",
        "monitor.previous_review.summary": (
            "Simulation locale · {count} préparation(s) précédente(s) affichée(s)."
        ),
        "monitor.previous_review.detail": (
            "{product} · {strategy} · Ticket préparé le {detected} UTC"
        ),
        "monitor.previous_review.resume": (
            "Pour reprendre, préparez un ticket dans Valeurs suivies → Analyse technique "
            "à partir d’un nouveau signal. L’ouverture demande une confirmation manuelle."
        ),
        "monitor.reference": "Proposition {proposal}",
        "monitor.scanner_origin": "Signal d’origine {signal}",
        "monitor.review.signals": "Signal initial {initial} · Signal confirmé {final}",
        "monitor.review.unsubmitted_signals": (
            "Signal initial {initial} · Dernier signal examiné {final}"
        ),
        "monitor.review.unsubmitted_heading": "Évaluations du ticket non soumis",
        "monitor.review.heading": "Évaluations avant soumission",
        "monitor.review.lifecycle": "Cycle de la proposition",
        "monitor.review.signal_changed": "Sens ou stratégie du signal modifié",
        "monitor.review.ticket_unavailable": "Ticket du Scanner indisponible",
        "monitor.review.quote_unavailable": "Cotation du produit indisponible",
        "monitor.review.validation_blocked": "Contrôles du ticket défavorables",
        "monitor.review.price_check_required": "Vérification du prix en attente",
        "monitor.review.checks_passed": "Contrôles de préparation satisfaits",
        "monitor.review.unknown_reason": "Motif non détaillé",
        "monitor.close.summary": "Clôture simulée {position} · {reason} · PnL net simulé {pnl}",
        "monitor.close.prices": "    Quantité initiale {quantity} · Entrée {entry} · Sortie {exit}",
        "monitor.close.reason.manual": "Clôture manuelle",
        "monitor.close.reason.stop": "Stop atteint",
        "monitor.close.reason.target": "Objectif atteint",
        "monitor.close.reason.knockout": "Niveau de knock-out atteint",
        "monitor.risk_amounts": "    Perte estimée {loss} · Budget {budget}",
        "monitor.risk_capacity": (
            "    Positions au contrôle {used}/{limit} · Marché {market_used}/{market_limit}"
        ),
        "monitor.position_reference": "    Position {position}",
        "monitor.no_selection": "Sélectionnez une proposition ou une position liée.",
        "monitor.column.market": "Marché",
        "monitor.column.signal": "Signal technique",
        "monitor.column.technical": "Note tech.",
        "monitor.column.deadline_utc": "Échéance (UTC)",
        "monitor.column.ticket_decided_utc": "Décision (UTC)",
        "monitor.tickets.heading": "Tickets de simulation préparés",
        "monitor.tickets.empty": "Aucun ticket du Scanner préparé pour cette session.",
        "monitor.tickets.open": "Voir le ticket",
        "monitor.tickets.open_tooltip": "Ouvrir le ticket dans les Valeurs suivies",
        "monitor.tickets.state.waiting": "En attente",
        "monitor.tickets.state.blocked": "Bloqué",
        "monitor.tickets.state.ready": "Prêt à confirmer",
        "monitor.tickets.reevaluated": "Réévalué automatiquement",
        "monitor.tickets.calendar_hold": "Fenêtre d’attente du calendrier",
        "monitor.tickets.resume": "Reprise {time}",
        "monitor.tickets.valid": "Échéance {time}",
        "monitor.tickets.short_time": "%d/%m %H:%M",
        "monitor.tickets.history_name": "Décisions du ticket",
        "monitor.tickets.history": "Décisions du ticket · {epic}",
        "monitor.scanner.heading": "Signaux du Scanner · avant soumission",
        "monitor.scanner.empty": "En attente des données du Scanner.",
        "monitor.scanner.stage_summary": "{market} · {reason}\n{stage}",
        "monitor.scanner.stage.candidate": (
            "Dans Valeurs suivies → Analyse technique, double-cliquez sur le signal "
            "pour préparer le ticket. Le ticket contrôle le prix et le risque."
        ),
        "monitor.scanner.stage.watch": "Signal à surveiller. Proposition en attente.",
        "monitor.scanner.stage.not_qualified": "Signal écarté au stade du Scanner.",
        "monitor.scanner.stage.waiting": "Analyse requise avant la préparation d’une proposition.",
        "monitor.scanner.context.hold_short": "Contexte · Temporisation calendrier",
        "monitor.scanner.context.wait_short": "Contexte · En attente",
        "monitor.scanner.context.aligned_short": "Contexte · Actualité alignée sur le signal",
        "monitor.scanner.context.calendar": "Calendrier · {direction}",
        "monitor.scanner.context.result": (
            "Technique · {technical} | Lecture consultative · Avec filtres · {direction}"
        ),
        "monitor.scanner.context.news": "Actualité (règles de la veille · 6 h) · {score}",
        "monitor.scanner.context.contribution": (
            "Contribution · {title} · {source} · {count:+d} pts"
        ),
        "monitor.scanner.context.news_unknown": "Note inconnue",
        "monitor.scanner.context.reason.calendar_coverage_unknown": "Calendrier incomplet",
        "monitor.scanner.context.reason.await_fresh_signal": (
            "Nouveau signal attendu après l’annonce"
        ),
        "monitor.scanner.context.reason.news_contradictory": "Actualités contradictoires",
        "monitor.scanner.context.reason.news_evidence_unknown": "Actualité insuffisante",
        "monitor.scanner.context.reason.news_neutral": "Actualité neutre",
        "monitor.scanner.context.reason.news_confirms_technical": "Actualité alignée sur le signal",
        "monitor.scanner.context.reason.news_opposes_technical": "Actualité opposée au signal",
        "watchlist.scanner_proposal.hint": "Double-cliquez sur le signal pour préparer le ticket.",
        "watchlist.scanner_proposal.unavailable": "Ce signal ne peut pas servir à une proposition.",
        "watchlist.scanner_proposal.quote": "Attendez une cotation utilisable pour ce produit.",
        "watchlist.scanner_proposal.calendar_hold": "Attente du calendrier jusqu’au {until}.",
        "watchlist.scanner_proposal.event_hold": "{title} · Attente jusqu’au {until}.",
        "watchlist.scanner_proposal.post_announcement_quote": (
            "En attente d’une cotation reçue après la fenêtre d’attente."
        ),
        "watchlist.scanner_proposal.scanner_levels_unavailable": (
            "Le nouveau signal ne fournit pas de zone, de stop et d’objectif utilisables."
        ),
        "monitor.scanner.stage.candidate_wait": (
            "Dans Valeurs suivies → Analyse technique, double-cliquez sur le signal pour suivre "
            "sa réévaluation dans le ticket."
        ),
        "watchlist.scanner_proposal.scanner_fresh_signal_required": (
            "En attente d’un signal valide sur une nouvelle bougie clôturée."
        ),
        "watchlist.scanner_proposal.scanner_signal_changed": (
            "Le sens ou la stratégie du signal a changé. Sélectionnez de nouveau le signal."
        ),
        "monitor.scanner.state.disconnected": "Hors connexion",
        "monitor.scanner.state.feed_unavailable": "Flux indisponible",
        "monitor.scanner.state.paused": "En pause",
        "monitor.scanner.state.warming_up": "Préchauffage",
        "monitor.scanner.state.evaluating": "En attente",
        "monitor.scanner.state.unavailable": "Indisponible",
        "monitor.scanner.state.expired": "Expiré",
        "monitor.scanner.state.conflict": "Divergence",
        "monitor.scanner.state.restricted": "Écarté",
        "monitor.scanner.state.wait": "En attente",
        "monitor.scanner.state.watch": "À surveiller",
        "monitor.scanner.state.candidate": "À examiner",
        "monitor.scanner.candidate.buy": "Achat à examiner",
        "monitor.scanner.candidate.sell": "Vente à examiner",
        "monitor.scanner.watch.buy": "Achat à suivre",
        "monitor.scanner.watch.sell": "Vente à suivre",
        "monitor.scanner.reason.disconnected": "En attente de connexion à IG",
        "monitor.scanner.reason.feed_unavailable": "En attente du flux de cotations IG",
        "monitor.scanner.reason.paused": "Analyse du Scanner suspendue",
        "monitor.scanner.reason.warming_up": "Bougies clôturées {observed}/{required}",
        "monitor.scanner.reason.evaluating": "En attente de l’évaluation du Scanner",
        "monitor.scanner.reason.unavailable": "Évaluation technique indisponible",
        "monitor.scanner.reason.data_stale": "Données techniques périmées",
        "monitor.scanner.reason.data_discontinuous": "Bougies manquantes dans la série",
        "monitor.scanner.reason.missing_market_risk": "Risque de marché non évalué",
        "monitor.scanner.reason.expired": "Fin de la fenêtre de validité",
        "monitor.scanner.reason.conflict": "Les stratégies indiquent des sens opposés",
        "monitor.scanner.reason.restricted": "Critères du Scanner incomplets ou non remplis",
        "monitor.scanner.reason.wait": "Aucun signal directionnel confirmé",
        "monitor.scanner.reason.watch": "Classement sous le seuil d’opportunité",
        "monitor.scanner.reason.candidate": "Critères du Scanner remplis",
        "monitor.scanner.reason.breakout_confirmed": "Cassure confirmée",
        "monitor.scanner.reason.breakout_too_extended": "Prix trop éloigné après la cassure",
        "monitor.scanner.reason.event_price_and_context_confirmed": "Réaction de prix confirmée",
        "monitor.scanner.reason.no_confirmed_breakout": "Aucune cassure confirmée",
        "monitor.scanner.reason.no_pullback_zone": "Aucun repli dans la zone attendue",
        "monitor.scanner.reason.pullback_confirmed": "Repli confirmé",
        "monitor.scanner.reason.technical_consensus_divergent": "Les stratégies divergent",
        "monitor.scanner.reason.trend_confirmed": "Tendance confirmée",
        "monitor.scanner.reason.trend_not_aligned": "Indicateurs de tendance divergents",
        "monitor.scanner.reason.missing_context": "Contexte du marché indisponible",
        "monitor.scanner.reason.missing_evidence": "Données de décision incomplètes",
        "monitor.scanner.reason.component_veto": "Un critère exclut le signal",
        "monitor.scanner.reason.below_watch_threshold": "Classement sous le seuil de surveillance",
        "monitor.scanner.reason.execution_cost_input_missing": "Coûts d’exécution indisponibles",
        "monitor.scanner.reason.cfd_identity_unverified": (
            "Identifiant du contrat IG non vérifié"),
        "monitor.scanner.reason.cfd_currency_unverified": (
            "Devise du contrat ou du compte non vérifiée"),
        "monitor.scanner.reason.cfd_price_unit_unverified": (
            "Unité de cotation non vérifiée"),
        "monitor.scanner.reason.cfd_product_unsupported": (
            "Type, unité ou échéance du CFD non pris en charge"),
        "monitor.scanner.reason.cfd_details_invalid": (
            "Fiche IG incomplète ou incohérente"),
        "monitor.scanner.reason.cfd_terms_unverified": (
            "Conditions du contrat IG non vérifiées"),
        "monitor.scanner.reason.cfd_point_value_missing": (
            "Valeur du point manquante"),
        "monitor.scanner.reason.cfd_fx_pair_unverified": (
            "Paire de change non vérifiée"),
        "monitor.scanner.reason.cfd_fx_rate_only": (
            "Change reçu, conversion impossible sans contrat vérifié"),
        "monitor.scanner.reason.cfd_fx_not_requested": (
            "Paire de change non demandée"),
        "monitor.scanner.reason.cfd_fx_pair_not_found": (
            "Paire de change introuvable"),
        "monitor.scanner.reason.cfd_fx_quote_stale": (
            "Cours de change périmé"),
        "monitor.scanner.reason.cfd_fx_incompatible": (
            "Paire ou prix de change incompatible"),
        "monitor.scanner.reason.cfd_reference_not_followed": (
            "Référence analysée hors contrats suivis"),
        "monitor.scanner.reason.cfd_commission_dated": (
            "Commission à vérifier pour cette échéance"),
        "monitor.scanner.reason.cfd_commission_currencies": (
            "Tarif du type IG CURRENCIES non attesté"),
        "monitor.scanner.reason.cfd_fx_quote_missing": (
            "Cours de change non reçu"),
        "monitor.scanner.reason.cfd_spread_missing": (
            "Spread du contrat indisponible"),
        "monitor.scanner.reason.cfd_commission_unverified": (
            "Commission du contrat non vérifiée"),
        "monitor.scanner.evaluated": "Dernière évaluation {time} UTC",
        "monitor.scanner.detail": (
            "{strategy} · Produit {instrument} · Valide jusqu’au {expiry} UTC"
        ),
        "monitor.scanner.levels": "Zone {low} à {high} · Invalidation {stop} · Objectif {target}",
        "tab.ai_improvement": "IA / Amélioration",
        "tab.opportunities": "Opportunités",
        "tab.long": "Long / Haussier",
        "tab.short": "Short / Baissier",
        "tab.watch": "À surveiller",
        "tab.catalog": "Catalogue IG",
        "tab.chart": "Graphique",
        "tab.technical": "Analyse technique",
        "tab.ai_analysis": "Analyse IA",
        "tab.trade_plan": "Plan de trade",
        "tab.market_history": "Historique du marché",
        "tab.open_positions": "Positions ouvertes",
        "tab.pending": "En attente",
        "tab.order_history": "Historique des ordres",
        "tab.paper": "Simulation locale",
        "tab.alerts": "Alertes",
        "tab.trade_journal": "Journal des trades",
        "tab.pnl": "PnL",
        "tab.statistics": "Statistiques",
        "tab.ai_optimization": "Optimisation IA",
        "tab.strategy_lab": "Strategy Lab",
        "lab.field.source": "Données",
        "lab.field.strategy": "Stratégie",
        "lab.field.profile": "Paramètres",
        "lab.field.environment": "Compte d’origine",
        "lab.field.market": "Marché",
        "lab.field.basis": "Prix source",
        "lab.field.start": "Début UTC",
        "lab.field.end": "Fin UTC",
        "lab.field.second": "Deuxième marché",
        "lab.field.third": "Troisième marché",
        "lab.field.currency": "Devise",
        "lab.field.equity": "Capital simulé",
        "lab.field.cash_point": "Montant par point",
        "lab.field.spread": "Spread en points",
        "lab.field.fee": "Frais par côté",
        "lab.field.slippage": "Glissement en points",
        "lab.field.mode": "Mode d’analyse",
        "lab.mode.point_in_time": "Rejeu à la date des faits",
        "lab.mode.ex_post": "Exploration sur la période",
        "lab.source.fixture": "Exemple fictif Or Spot",
        "lab.source.archive": "Historique local M1",
        "lab.source.archive_windows": "Historique M1 · Fenêtres séparées",
        "lab.status.windowed_period": (
            "Choisis une période UTC de {days} jours au plus et {limit} bougies maximum."
        ),
        "lab.status.archive_windows": (
            "Fenêtres indépendantes · Capital réinitialisé pour chaque test."
        ),
        "lab.run_windows": (
            "{tested}/{total} fenêtres testées · {closures} fermetures attestées "
            "· {other} autres interruptions"
        ),
        "lab.window.archive": "Archive {number} · {fold}",
        "lab.archive.coverage": "Couverture des archives",
        "lab.archive.details": "Détails de l’analyse",
        "lab.audit.heading": "Propositions écartées dans le journal du Scanner",
        "lab.audit.summary": "Propositions écartées retrouvées · {count}",
        "lab.audit.unmeasurable": "Résultat financier non mesurable · Termes du ticket incomplets.",
        "lab.audit.limited": "Lecture limitée aux 400 propositions les plus récentes du compte.",
        "lab.audit.row": "{at} · {state} · {reasons}",
        "lab.archive.window_detail": "Fenêtre {number} · {start} à {end} · {candles} M1 · {state}",
        "lab.archive.tested": "Testée",
        "lab.archive.too_short": "Échantillon insuffisant",
        "lab.archive.break_detail": "{kind} · {start} à {end}",
        "lab.archive.break.expected_closure": "Fermeture de marché attestée",
        "lab.archive.break.unknown_gap": "Interruption non qualifiée",
        "lab.archive.break.provider_interruption": "Interruption du fournisseur",
        "lab.archive.break.missing_candle": "Données manquantes",
        "lab.archive.break.rights_unavailable": "Droits indisponibles",
        "lab.archive.forced_closes": "Sorties simulées forcées à la fin de la fenêtre · {count}",
        "lab.status.dataset.WINDOW_LIMIT_EXCEEDED": "Trop de fenêtres. Réduis la période.",
        "lab.regime.summary": "{market} · Contexte d’actualité à la décision · {detail}",
        "lab.regime.group": "{context} {decisions} déc. / {closed} clôt. / {pnl}",
        "lab.regime.event_hold": "Temporisation",
        "lab.regime.contradictory": "Contradictoire",
        "lab.regime.bullish": "Haussier",
        "lab.regime.bearish": "Baissier",
        "lab.regime.neutral": "Neutre",
        "lab.regime.unknown": "Inconnu",
        "lab.regime.references": (
            "Signaux écartés avec résultat mesurable en technique seule · {measurable}/{total}"
        ),
        "lab.source.capacity_fixture": "Plafond de positions · exemple fictif",
        "lab.source.capacity_archive": "Plafond de positions · archives locales",
        "lab.strategy.trend_follow": "Suivi de tendance",
        "lab.strategy.breakout": "Cassure",
        "lab.strategy.pullback": "Repli",
        "lab.profile.standard": "Standard",
        "lab.profile.prudent": "Prudent",
        "lab.profile.reactif": "Réactif",
        "lab.profile.comparison": "Comparer les trois profils",
        "lab.market.US_TECH_100": "US Tech 100",
        "lab.market.FRANCE_40": "France 40",
        "lab.market.GERMANY_40": "Allemagne 40",
        "lab.market.SPOT_GOLD": "Or Spot",
        "lab.market.US_CRUDE": "Pétrole US",
        "lab.no_third": "Aucun",
        "lab.walk_forward": "Fenêtres de test glissantes",
        "lab.run": "Lancer le replay",
        "lab.cancel": "Arrêter",
        "lab.export": "Exporter le post-mortem CSV",
        "lab.ai": "Analyse IA facultative",
        "lab.csv_filter": "Fichiers CSV (*.csv)",
        "lab.saved_results": "Expériences enregistrées · {count} résultat(s)",
        "lab.variant.technical_only": "Technique seule",
        "lab.variant.calendar_guarded": "Technique et calendrier",
        "lab.variant.calendar_and_news": "Technique, calendrier et actualité",
        "lab.column.profile": "Profil",
        "lab.column.variant": "Filtre",
        "lab.column.window": "Fenêtre",
        "lab.column.sample": "Décisions",
        "lab.column.entries": "Entrées",
        "lab.column.closed": "Clôtures",
        "lab.column.pnl": "PnL net simulé",
        "lab.column.drawdown": "Repli maximal",
        "lab.column.max": "Plafond",
        "lab.column.markets": "Marchés",
        "lab.window.full": "Exploration",
        "lab.window.test": "Test {fold}",
        "lab.run_coverage": (
            "Couverture constatée · {candles} bougies · Réceptions de {first} à {last}"
        ),
        "lab.run_partitions": (
            "{windows} fenêtre(s) de test · {train} bougies d’apprentissage, "
            "{validation} de validation et {test} de test par fenêtre"
        ),
        "lab.sample_detail": (
            "{window} · {start} à {end} · {interval} · Version {version} · Empreinte {dataset}\n"
            "Attentes {waits} · Refus risque {refused} · Entrées non exécutées {unfilled} "
            "· Calendrier couvert {calendar}/{sample} · Actualité directionnelle {news}/{sample}\n"
            "Temporisations calendrier {holds} · Actualités contradictoires {contradictory}"
        ),
        "lab.capacity_detail": (
            "Plafond {cap} · Pic {peak} position(s) · Risque ouvert maximal {risk}"
        ),
        "lab.metrics_detail": (
            "Trades gagnants {win} % · Expectancy {expectancy} R · Profit factor {factor} "
            "· Trades incertains {uncertain}"
        ),
        "lab.metrics_empty": "Aucune clôture simulée sur cette fenêtre.",
        "lab.reason.levels": "Stop ou objectif dépassé à l’ouverture",
        "lab.reason.sample_end": "Échantillon terminé",
        "lab.reason.entry_zone": "Cours hors zone d’entrée",
        "lab.reason.open_position": "Position déjà ouverte",
        "lab.reason.exit_unknown": "Clôture précédente encore inconnue",
        "lab.reason.signal_expired": "Signal expiré avant ouverture",
        "lab.reason.technical_wait": "Configuration technique insuffisante",
        "lab.reason.price_gap": "Cotation manquante avant ouverture",
        "lab.status.idle": "Choisis les données, puis lance la comparaison hors ligne.",
        "lab.status.running": "Qualification des données et préparation du replay…",
        "lab.status.progress": "Replay en cours · {current}/{total}",
        "lab.status.cancelled": "Replay arrêté.",
        "lab.status.synthetic": "Données fictives · Résultats de simulation.",
        "lab.status.synthetic_exploration": "Données fictives · Exploration à titre d’hypothèse.",
        "lab.status.exploration": "Exploration de la période complète · Hypothèse à tester.",
        "lab.status.archive_done": "Archives locales · Interprétation en cours de validation.",
        "lab.status.capacity_synthetic": (
            "Données fictives · Mêmes coûts et capital pour chaque plafond."
        ),
        "lab.status.capacity_done": "Archives alignées · Comparaison à capital et coûts communs.",
        "lab.status.prefilled": (
            "Période préremplie depuis les archives détectées. Le replay vérifie la continuité."
        ),
        "lab.status.account": "Aucun compte d’origine configuré pour cet environnement.",
        "lab.status.account_changed": "Sélection de compte modifiée. Résultat retiré.",
        "lab.status.distinct": "Sélectionne des marchés distincts pour le portefeuille.",
        "lab.status.period": "Indique une période UTC croissante de {limit} minutes au plus.",
        "lab.status.currency": "Indique un code devise à trois lettres.",
        "lab.status.run": "Replay indisponible avec les données ou paramètres choisis.",
        "lab.status.dataset.EMPTY_DATASET": "Aucune bougie archivée pour cette sélection exacte.",
        "lab.status.dataset.DATASET_LIMIT_EXCEEDED": (
            "La sélection dépasse le nombre de bougies autorisé."
        ),
        "lab.status.dataset.INSUFFICIENT_WARMUP": "Bougies insuffisantes pour cette stratégie.",
        "lab.status.dataset.DATASET_GAP": "Une interruption de cotation coupe la période choisie.",
        "lab.status.dataset.gap_interval": (
            "Première plage sans bougies attestées · Du {first} au {last} exclu."
        ),
        "lab.status.dataset.INVALID_RECEIPT": "La chronologie des réceptions est incomplète.",
        "lab.status.export_exists": "Le fichier existe déjà. Choisis un nouveau nom.",
        "lab.status.export_failed": "Impossible d’écrire le fichier CSV sélectionné.",
        "lab.status.export_done": "Post-mortem CSV enregistré.",
        "lab.status.ai_unavailable": "Aperçu IA indisponible pour ce résultat.",
        "tab.news": "Actualités",
        "tab.calendar": "Calendrier",
        "tab.global_context": "Contexte global",
        "tab.ai_snapshots": "Analyses IA",
        "tab.service_health": "Santé des services",
        "tab.data_quality": "Qualité des données",
        "tab.strategy_research": "Strategy Lab",
        "tab.flows_quotas": "Flux / quotas",
        "tab.incidents": "Incidents",
        "tab.openai_activity": "Requêtes IA",
        "tab.logs": "Journaux",
        "tab.connections": "Connexions et API",
        "tab.scanner_costs": "Frais du Scanner",
        "settings.scanner_costs.explanation": (
            "Frais estimés dans la devise du produit, par unité et par côté "
            "(ouverture ou clôture). Le Scanner évalue le spread séparément. "
            "Laisse le champ vide si le tarif est inconnu. Saisis 0 si aucun frais "
            "supplémentaire ne s’applique. Sans saisie, le CFD France 40 EUR en DEMO "
            "utilise le tarif standard IG France et le spread de sa cotation en direct."
        ),
        "settings.scanner_costs.cash_or_dfb": "CFD / DFB (hors actions)",
        "settings.scanner_costs.barrier": "Barrières",
        "settings.scanner_costs.option": "Options",
        "settings.scanner_costs.unknown": "Type inconnu",
        "settings.scanner_costs.placeholder": "Inconnu",
        "settings.scanner_costs.save": "Enregistrer les frais",
        "settings.scanner_costs.saved": "Frais du Scanner enregistrés.",
        "settings.scanner_costs.invalid": "Saisis un montant positif ou nul, ou laisse vide.",
        "settings.scanner_costs.save_failed": "L’enregistrement des frais a échoué.",
        "tab.automation": "Automatisation",
        "settings.automation.account": "Ordres du compte IG connecté",
        "settings.automation.connect_account": (
            "Connecte le compte DEMO ou LIVE dans la barre du haut pour régler ses ordres."
        ),
        "settings.automation.mode": "Passage des ordres",
        "settings.automation.mode.read_only": "Lecture seule",
        "settings.automation.mode.manual": "Confirmation manuelle",
        "settings.automation.mode.automatic": "Automatique",
        "settings.automation.limit": "Plafond d’exposition",
        "settings.automation.limit.positions": "Nombre maximal de trades",
        "settings.automation.limit.amount": "Montant maximal engagé",
        "settings.automation.positions": "Positions et ordres en attente",
        "settings.automation.amount": "Notionnel brut maximal ({currency})",
        "settings.automation.exposure_hint": (
            "Le ticket manuel reste disponible en mode Automatique. "
            "Les positions ouvertes et les ordres en attente consomment le plafond. "
            "Le notionnel brut des CFD mesure l’exposition au marché, distincte de la marge."
        ),
        "settings.automation.strategies": "Stratégies autorisées en automatique",
        "settings.automation.data": "Veille et IA · commun à DEMO et LIVE",
        "settings.automation.data_hint": (
            "Clés dans Connexions et API. Un clic manuel peut entraîner des frais OpenAI "
            "même avec un plafond automatique à zéro."
        ),
        "settings.automation.public_watch": "Démarrer la veille publique à l’ouverture",
        "settings.automation.tavily": "Autoriser les recherches Tavily automatiquement",
        "settings.automation.x": "Autoriser les recherches X automatiquement",
        "settings.automation.ai_daily_limit": "Requêtes OpenAI automatiques par jour UTC",
        "settings.automation.priority_hours": "Créneaux Plans (heures UTC)",
        "settings.automation.priority_hint": (
            "Plans automatiques · Chaque heure indiquée réserve deux requêtes. "
            "Un cycle au plus par créneau, jusqu’au suivant ou minuit UTC. "
            "Sans horaire, une comparaison reste prioritaire avec la cadence habituelle. "
            "Les demandes manuelles sont hors plafond."
        ),
        "settings.automation.invalid_priority_hours": (
            "Indiquez les heures de 0 à 23 dans l’ordre, séparées par une virgule. "
            "Prévoyez deux requêtes par créneau ou laissez le champ vide."
        ),
        "workspace.market_plans": "Plans de marché",
        "settings.automation.market_plans_enabled": "Afficher les plans de marché consultatifs",
        "settings.automation.market_plans_automatic": (
            "Actualiser automatiquement les plans avec OpenAI"
        ),
        "settings.automation.market_plans_model": "Modèle OpenAI des plans de marché",
        "settings.automation.web_timeout": "Délai de recherche Web",
        "settings.automation.estimates": "Plans · coûts estimés pour la simulation CFD",
        "settings.automation.estimates_hint": (
            "Glissement en points par côté. Financement aller-retour par contrat en devise du CFD. "
            "Laissez les deux cases vides si ces coûts sont inconnus."
        ),
        "settings.automation.slippage": "Glissement",
        "settings.automation.financing": "Financement",
        "settings.automation.invalid_estimates": (
            "Indiquez les deux coûts estimés par marché, positifs ou nuls, ou effacez les deux."
        ),
        "settings.automation.synthesis_timeout": "Délai de synthèse",
        "settings.automation.invalid_timeouts": "Les deux délais sont limités à 180 s au total.",
        "settings.automation.unsaved": "Modifications non enregistrées.",
        "settings.automation.plans_disabled": "Mode enregistré · Plans de marché désactivés.",
        "settings.automation.plans_manual": "Mode enregistré · Analyse des plans sur demande.",
        "settings.automation.plans_insufficient_limit": (
            "Mode enregistré · Actualisation en pause. Plafond de {limit} requête(s) par jour. "
            "Un cycle complet en exige {required}. Analyse manuelle disponible."
        ),
        "settings.automation.plans_automatic": (
            "Mode enregistré · Actualisation automatique des plans. Plafond partagé avec la veille "
            "de {limit} requêtes par jour UTC."
        ),
        "settings.automation.market_plans_invalid_model": "Indiquer le nom du modèle OpenAI.",
        "settings.automation.ai_daily_scope": "Ce plafond est partagé par tous les comptes.",
        "settings.automation.disabled": "Désactivé",
        "settings.automation.save": "Enregistrer les préférences",
        "settings.automation.saved": "Préférences enregistrées sur ce PC.",
        "settings.automation.save_failed": "L’enregistrement des préférences a échoué.",
        "settings.automation.invalid_amount": "Saisis un montant positif à deux décimales maximum.",
        "settings.automation.currency_required": "Devise du compte requise pour le plafond.",
        "settings.automation.strategy_required": (
            "Choisis une stratégie pour les ordres automatiques."
        ),
        "tab.markets": "Marchés",
        "tab.strategies": "Stratégies",
        "tab.risk": "Risques",
        "tab.ai": "IA",
        "tab.notifications": "Notifications",
        "tab.interface": "Interface",
        "tab.advanced": "Avancé",
        "strategy_lab_ai.title": "Synthèse IA du replay",
        "strategy_lab_ai.source": (
            "Source · Statistiques agrégées de la comparaison sélectionnée dans Strategy Lab."
        ),
        "strategy_lab_ai.payload": "Corps JSON exact de la requête",
        "strategy_lab_ai.context_unknown": (
            "Contexte incomplet · Attente lorsque les preuves historiques manquent."
        ),
        "strategy_lab_ai.budget": (
            "Modèle {model} · {size} octets · ≈ {input_tokens} jetons en entrée · "
            "{output_tokens} jetons au maximum en sortie · {estimate}"
        ),
        "strategy_lab_ai.cost": "≈ {cost} cent(s) USD selon le barème local indicatif",
        "strategy_lab_ai.cost_unknown": "Coût selon le tarif du modèle",
        "strategy_lab_ai.consent": "Envoyer une seule requête à api.openai.com ?",
        "strategy_lab_ai.yes": "Oui, analyser",
        "strategy_lab_ai.no": "Non",
        "strategy_lab_ai.close": "Fermer",
        "strategy_lab_ai.running": "Synthèse en cours…",
        "strategy_lab_ai.consultative": "Synthèse consultative du replay",
        "strategy_lab_ai.hypotheses": "Hypothèses à vérifier",
        "strategy_lab_ai.limitations": "Limites de la comparaison",
        "workspace.title": "Tableau de bord",
        "workspace.read_only": "Lecture seule",
        "workspace.manual": "Confirmation manuelle",
        "workspace.automatic": "Automatique",
        "workspace.tendency": "Tendance mondiale",
        "workspace.upcoming": "Prochaine annonce",
        "workspace.coverage": "Veille et couverture",
        "workspace.unknown": "Indisponible",
        "workspace.followed": "Valeurs suivies",
        "workspace.followed_empty": "Ajoutez un marché pour suivre son cours et ses notes.",
        "workspace.add_market": "Ajouter une valeur",
        "workspace.pause": "Suspendre les nouveaux ordres",
        "workspace.opportunities": "Opportunités",
        "workspace.ledger": "Carnet",
        "workspace.all_markets": "Tous les marchés analysés",
        "workspace.review": "Revoir les ordres sélectionnés",
        "workspace.counts": "{total} proposition(s) · {ready} prête(s)",
        "workspace.opportunity_empty": "Aucune proposition pour ce filtre.",
        "workspace.scanner.no_proposal": "Aucune proposition de trade pour le moment.",
        "workspace.scanner.title": "État des marchés analysés",
        "workspace.scanner.signal_buy": "Signal d’achat détecté",
        "workspace.scanner.signal_sell": "Signal de vente détecté",
        "workspace.scanner.ranking": "Classement {score}/100",
        "workspace.scanner.ranking_threshold": "Classement {score}/100 · seuil {threshold}/100",
        "workspace.scanner.cost_share": "Coût estimé {ratio} % du gain brut",
        "workspace.scanner.event_hold": "{event} · ouverture suspendue jusqu’à {time}",
        "workspace.scanner.event_date_only": "{event} · {date} · heure officielle inconnue",
        "workspace.scanner.event_scheduled": "{event} · {time}",
        "workspace.news.neutral_short": "0/100 · neutre",
        "workspace.news.neutral_covered": "Veille à jour, sans signal directionnel",
        "workspace.scanner.read_only": "L’analyse fonctionne aussi en lecture seule.",
        "workspace.scanner.market_closed": "Marché déclaré fermé par IG le {time}",
        "workspace.scanner.last_closed": "Dernier statut IG le {time} · fermé",
        "workspace.scanner.await_quote": "En attente d’une cotation de référence",
        "workspace.scanner.reference_missing": "Fiche de référence absente du catalogue chargé",
        "workspace.scanner.quote_stale": "Cotation de référence périmée",
        "workspace.scanner.quote_unverified": "Heure de cotation non confirmée",
        "workspace.scanner.quote_delayed": "Cotation de référence différée",
        "workspace.scanner.quote_at": "Dernière cotation le {time}",
        "workspace.scanner.reference_reception_stale": "Graphique de référence sans mise à jour",
        "workspace.scanner.reference_reception_unverified": "Réception du graphique non attestée",
        "workspace.scanner.reference_reception_delayed": "Graphique de référence différé",
        "workspace.scanner.reference_received_at": "Dernière réception du graphique le {time}",
        "workspace.scanner.candle_count": "{observed}/{required} bougies M1 clôturées",
        "workspace.scanner.candles_ready": (
            "Historique prêt ({observed}/{required} bougies M1 clôturées)"
        ),
        "workspace.scanner.candles_missing": "Encore {missing} à recevoir",
        "workspace.scanner.warming_up": "Préchauffage",
        "workspace.open": "Positions ouvertes",
        "workspace.pending": "En attente chez IG",
        "workspace.closed": "Trades clôturés",
        "workspace.missed": "Opportunités non saisies",
        "workspace.reconcile": "Envois IG",
        "workspace.open_empty": "Aucune position ouverte à afficher.",
        "workspace.pending_empty": "Aucun ordre en attente à afficher.",
        "workspace.closed_empty": "Aucun trade clôturé à afficher.",
        "workspace.missed_empty": "Aucune opportunité non saisie à afficher.",
        "workspace.reconcile_empty": "Aucun envoi lié à une proposition à afficher.",
        "workspace.close_detail": "Fermer le détail",
        "workspace.market_detail": "Ouvrir l’analyse",
        "workspace.adjust_stop": "Modifier le stop",
        "workspace.close_position": "Clôturer la position",
        "workspace.instrument": "Marché / contrat",
        "workspace.quote": "Cours",
        "workspace.technical": "Technique",
        "workspace.news": "Actualité",
        "workspace.reason": "Motif",
        "workspace.side": "Sens",
        "workspace.buy": "Achat",
        "workspace.sell": "Vente",
        "workspace.quantity": "Quantité",
        "workspace.stop_limit": "Stop / limite",
        "workspace.risk": "Risque (perte estimée)",
        "workspace.gain": "Gain estimé",
        "workspace.notes": "Tech. / actu. / IA",
        "workspace.status": "État / motif",
        "workspace.entry": "Entrée",
        "workspace.pnl": "PnL",
        "workspace.time": "Dernière mise à jour",
        "workspace.state.candidate": "À examiner",
        "workspace.state.waiting": "En attente",
        "workspace.state.ready": "Prête",
        "workspace.state.blocked": "Bloquée",
        "workspace.state.open": "Ouverte",
        "workspace.state.closed": "Clôturée",
        "workspace.state.reconcile": "À réconcilier",
        "workspace.state.sent": "Envoi confirmé par IG",
        "workspace.state.rejected": "Refusée par IG",
        "workspace.state.missed": "Non saisie",
        "workspace.workflow.amount_cap": "Plafond du montant engagé atteint",
        "workspace.workflow.await_fresh_signal": "Nouveau signal attendu après l’annonce",
        "workspace.workflow.demo_qualification": "Première exécution du Scanner à valider en DEMO",
        "workspace.workflow.expired": "Validité de la proposition dépassée",
        "workspace.workflow.exposure_unresolved": "Un ordre reste à réconcilier",
        "workspace.workflow.history_unavailable": "Historique IG indisponible",
        "workspace.workflow.ledger_unavailable": "Carnet du compte IG indisponible",
        "workspace.workflow.outside_entry": "Cours en dehors de la zone d’entrée du signal",
        "workspace.workflow.position_cap": "Plafond de positions et d’ordres atteint",
        "manual_demo.error.product_unsupported": "Contrat non qualifié pour l’exécution IG",
        "workspace.workflow.product_unsupported": "Contrat non qualifié pour l’exécution IG",
        "workspace.workflow.product_not_followed": "Contrat hors des valeurs suivies",
        "manual_demo.error.costs_unavailable": "Frais du contrat non renseignés",
        "workspace.workflow.costs_unavailable": "Frais du contrat non renseignés",
        "manual_demo.error.cfd_currency": "Valeur du point non attestée dans la devise du compte",
        "workspace.workflow.cfd_currency": "Valeur du point non attestée dans la devise du compte",
        "manual_demo.error.cfd_price_unit": "Échelle de prix du contrat non vérifiée",
        "workspace.workflow.cfd_price_unit": "Échelle de prix du contrat non vérifiée",
        "workspace.workflow.proposal_changed": "La proposition a changé et doit être revue",
        "workspace.workflow.quote_changed": "Le cours et les paramètres sont à réévaluer",
        "workspace.workflow.read_only": "Compte en lecture seule",
        "workspace.workflow.strategy_unapproved": "Stratégie non autorisée en automatique",
        "workspace.workflow.suspended": "Nouveaux ordres suspendus",
        "workspace.workflow.unknown": "État détaillé indisponible",
        "workspace.anonymous_submission": "Vérification d’un ordre en cours",
        "workspace.hold_until": "Nouvel examen après {time}",
        "workspace.idea_detail": (
            "Stratégie · {strategy}\nSignal du {signal}\nValable jusqu’au {deadline}"
        ),
        "workspace.pilot_market": "France 40 CFD EUR",
        "workspace.estimated_open": "PnL latent brut estimé sur la cotation IG fraîche.",
        "workspace.open_mark_unavailable": "Valorisation de la position indisponible.",
        "workspace.verified_closed": "Résultat constaté chez IG · Sortie {level}",
        "workspace.related_proposal": "Proposition Scanner rattachée · {reference}",
        "workspace.ledger_unavailable": "Lecture du carnet IG en attente.",
        "workspace.realized_unavailable": "Résultat réalisé IG indisponible.",
        "workspace.realized_stats": (
            "Réalisé IG sur 30 jours · {count} clôture(s) · {wins} positive(s) · "
            "{losses} négative(s) · {flats} à zéro"
        ),
        "workspace.realized_truncated": "Historique partiel",
        "strategy_lab_ai.key_unavailable": "La clé OpenAI activée est indisponible.",
        "strategy_lab_ai.failed": "La synthèse OpenAI est indisponible pour cette requête.",
    },
    "en_US": {
        "daily.home": "Workspace",
        "daily.positions": "Positions",
        "daily.orders": "Working orders",
        "daily.alerts": "Alerts",
        "daily.news": "News",
        "daily.history": "History",
        "daily.simulations": "Simulations",
        "daily.instrument": "Instrument",
        "daily.bid": "Sell",
        "daily.ask": "Buy",
        "daily.change": "Change",
        "daily.technical": "Technical signal",
        "daily.opinion": "AI view",
        "daily.situation": "Status",
        "daily.favourites": "Favourites",
        "daily.universe": "Analysed markets",
        "daily.all": "All",
        "daily.watch": "Watch",
        "daily.opportunities": "Opportunities",
        "daily.search": "Search markets",
        "daily.add": "Add to favourites",
        "daily.analysis": "TradingIG analysis",
        "daily.ticket": "Order ticket",
        "daily.intraday": "Intraday simulation",
        "daily.remove": "Remove favourite",
        "daily.preview": "View details",
        "daily.pause": "Switch to read-only",
        "daily.pause_effect": (
            "Blocks new orders, changes and closes from TradingIG. Positions stay open."
        ),
        "daily.discard": "Discard ticket changes?",
        "daily.local": (
            "Local to this account. Adding or removing a contract changes monitored "
            "subscriptions. Favourites are not synced to IG."
        ),
        "daily.choose": "Choose a contract",
        "daily.back": "Back to workspace",
        "daily.outside": "Outside favourites",
        "daily.waiting": "Awaiting data",
        "daily.ai": "AI mode",
        "daily.read_only": "Read-only",
        "daily.manual": "Manual trading",
        "daily.automatic": "Automatic",
        "daily.proposals": "Scanner proposals",
        "daily.pick": "Choose a market",
        "daily.score": "Scanner technical score. This is not a probability of success.",
        "app.title": "TradingIG v{version} — Analysis and Simulation",
        "nav.dashboard": "Dashboard",
        "nav.scanner": "Markets / Scanner",
        "nav.watchlist": "Watchlist",
        "nav.positions": "Positions & Orders",
        "nav.history": "History / Analytics",
        "nav.macro": "Macro / AI",
        "watch.tab": "World watch",
        "sentiment.tab": "Market assessment",
        "sentiment.market": "Market",
        "sentiment.horizon": "Horizon",
        "sentiment.horizon.intraday": "Intraday · 6 h",
        "sentiment.horizon.day": "Day · 24 h",
        "sentiment.horizon.week": "Recent context · 7 days",
        "sentiment.as_of": "Assessed {stamp}",
        "sentiment.metric.technical": "Technical score",
        "sentiment.metric.sentiment": "News score",
        "sentiment.metric.impact": "Impact",
        "sentiment.metric.confidence": "Confidence",
        "sentiment.tooltip.technical": "Scanner score from 0 to 100 and its direction.",
        "sentiment.tooltip.sentiment": (
            "From −100 (bearish) to +100 (bullish). Evidence weight decays over the horizon."
        ),
        "sentiment.tooltip.impact": "Strength of directional evidence within this horizon.",
        "sentiment.tooltip.confidence": "Quality and agreement of the retained evidence.",
        "sentiment.bias.bullish": "Bullish",
        "sentiment.bias.bearish": "Bearish",
        "sentiment.bias.neutral": "Neutral",
        "sentiment.bias.unknown": "Direction unknown",
        "sentiment.level.unknown": "Unknown",
        "sentiment.level.low": "Low",
        "sentiment.level.medium": "Moderate",
        "sentiment.level.high": "High",
        "sentiment.confidence.unknown": "Unknown",
        "sentiment.confidence.low": "Low",
        "sentiment.confidence.medium": "Moderate",
        "sentiment.confidence.high": "High",
        "sentiment.on_100": "{score} / 100",
        "sentiment.technical.unavailable": "Scanner score unavailable",
        "sentiment.technical.archived": "Archived M1 analysis · {stamp}",
        "sentiment.technical.reconstructed": "Recalculated from closed M1 candles · {stamp}",
        "sentiment.longer_horizon": "A score is available under “{horizon}”.",
        "sentiment.technical.paused": "Scanner paused",
        "sentiment.technical.stale": "{direction} · Stale data",
        "sentiment.technical.warming": "{observed}/{required} closed candles",
        "sentiment.technical.disconnected": "Connect to IG to receive Scanner candles.",
        "sentiment.technical.connecting": "Connecting to IG.",
        "sentiment.technical.no_stream": "Waiting for the IG price stream.",
        "sentiment.background.title": "French macro backdrop",
        "sentiment.background.unknown": "Eurostat quarterly GDP unavailable. Refresh Global watch.",
        "sentiment.background.release": (
            "Real GDP Q{quarter} {year} · {change}% quarter on quarter · {source}"
        ),
        "sentiment.background.updated": "Data updated {stamp}",
        "sentiment.background.open_source": "Open Eurostat data",
        "sentiment.background.tooltip": (
            "The macro backdrop assigns 5 points per 0.1 percentage point of quarterly GDP "
            "growth, capped at ±20. The news score uses qualified releases over the "
            "selected horizon."
        ),
        "sentiment.news.action": "Analyze market news",
        "sentiment.news.action_hint": "Preview eligible headlines for this market.",
        "sentiment.news.metric": "News score · AI",
        "sentiment.news.evidence": "Headlines reviewed by AI",
        "sentiment.news.fact": "Quoted passage “{fact}”",
        "sentiment.news.local_score": "Local rules {score}/100",
        "sentiment.news.status.idle": "Preview eligible headlines before each OpenAI request.",
        "sentiment.news.status.ready": "Cited facts {count} · {model} · until {until}",
        "sentiment.news.status.busy": "OpenAI is reviewing the approved headlines.",
        "sentiment.news.status.no_evidence": (
            "No eligible news for this market and horizon. "
            "Refresh the watch or try a longer horizon."
        ),
        "sentiment.news.status.no_key": "Configure OpenAI in Settings to run the analysis.",
        "sentiment.news.status.failed": "Analysis unavailable. Try again from a new preview.",
        "sentiment.news.status.expired": "Analysis expired. Prepare a new preview.",
        "sentiment.news.status.inconclusive": (
            "The selected facts suggest no usable bias · {model}"
        ),
        "sentiment.news.status.conflicting": "The cited facts conflict · {model}",
        "sentiment.news.preview.title": "Market news analysis preview",
        "sentiment.news.preview.context": (
            "{market} · {horizon} · {model}\n"
            "Data as of {stamp} · about {estimate} input tokens · {maximum} output tokens max."
        ),
        "sentiment.news.preview.facts": "Headlines and dates sent to OpenAI",
        "sentiment.news.preview.headline": (
            "{number}. {title}\n{source} · Published {published} · Received {received}"
        ),
        "sentiment.news.preview.notice": (
            "Confirming allows one OpenAI request that may incur charges. "
            "The request contains public headline metadata and the selected market."
        ),
        "sentiment.news.preview.send": "Send to OpenAI",
        "sentiment.news.preview.cancel": "Cancel",
        "sentiment.news.reason.growth": "Activity and growth",
        "sentiment.news.reason.prices": "Prices and inflation",
        "sentiment.news.reason.rates": "Rates and monetary policy",
        "sentiment.news.reason.earnings": "Company earnings",
        "sentiment.news.reason.energy": "Energy prices or supply",
        "sentiment.news.reason.trade": "Trade and supply chains",
        "sentiment.news.reason.financial_stability": "Financial stability",
        "sentiment.news.reason.geopolitics": "Geopolitical risk",
        "sentiment.news.reason.insufficient": "Headline lacks detail",
        "sentiment.news.reason.irrelevant": "Limited relevance to this market",
        "sentiment.news.reason.mixed": "Opposing effects",
        "sentiment.news.reason.duplicate": "Same effect already counted",
        "sentiment.news.reason.regional_context": "Regional indicator for context",
        "sentiment.news.reason.national_release_without_consensus": (
            "Published statistic, consensus unavailable"
        ),
        "sentiment.news.reason.national_release_with_survey": (
            "Statistic compared with the SPF survey"
        ),
        "sentiment.no_direction": "Insufficient directional evidence",
        "sentiment.discordant": "Conflicting evidence",
        "sentiment.risk": "Event risk · {level}",
        "sentiment.timing.hold": "Wait until {until}.",
        "sentiment.timing.upcoming": "Scheduled release to monitor.",
        "sentiment.timing.distant": "The next official release is beyond this horizon.",
        "sentiment.timing.date_only": "No official time for this event. Wait window unknown.",
        "sentiment.timing.clear": "No wait window in the calendar received.",
        "sentiment.timing.unknown": "Insufficient calendar coverage.",
        "sentiment.next_event": "{title} · {date} · {source}",
        "sentiment.open_event_source": "Open calendar",
        "sentiment.evidence": "Events and contributions",
        "sentiment.column.evidence": "Event",
        "sentiment.column.source": "Source",
        "sentiment.column.received": "Received",
        "sentiment.column.weight": "Points",
        "sentiment.column.reason": "Interpretation",
        "sentiment.point_summary": "{total} points before capping",
        "sentiment.no_evidence": "No usable events for this market and horizon.",
        "sentiment.valid_until": "Evaluated within this horizon through {stamp}",
        "sentiment.advisory": "Indicative analysis in observation mode.",
        "sentiment.calendar_partial": "Partial or unknown calendar coverage",
        "sentiment.example.button": "Worked example",
        "sentiment.example.title": "Fictional example · Spot Gold",
        "sentiment.example.body": (
            "The fictional statement announces a Fed rate cut. The rule assigns it +35 points "
            "for a bullish gold bias.\n\n"
            "The release is one hour old. On the 6 h horizon, five sixths of its weight "
            "remain. Rounded result · +35 × 5 ÷ 6 = +29. The news score is +29/100.\n\n"
            "A Fed press conference is due in 20 minutes. The calendar indicates waiting "
            "until 15 minutes after it starts. The news score stays at +29."
        ),
        "sentiment.policy": "Rules {version}",
        "sentiment.reason.oil_supply_drop": "Falling supply may support oil prices",
        "sentiment.reason.oil_supply_rise": "Rising supply may weigh on oil prices",
        "sentiment.reason.fed_rate_cut": "A Fed rate cut may support gold prices",
        "sentiment.reason.fed_rate_hike": "A Fed rate hike may weigh on gold prices",
        "sentiment.reason.fed_rate_hold": "Fed rates unchanged",
        "sentiment.reason.unverified_source": "Source unconfirmed for scoring",
        "sentiment.reason.unknown_publication_time": "Unknown publication time",
        "sentiment.reason.unsupported_claim": "Direction not established by the rules",
        "sentiment.reason.national_release_without_consensus": (
            "Published statistic, consensus unavailable"
        ),
        "sentiment.reason.national_release_with_survey": "Statistic compared with the SPF survey",
        "sentiment.consensus.survey_gap": "SPF survey median {estimate}% · gap {gap} pp",
        "sentiment.consensus.survey_evidence": (
            "Philadelphia Fed · survey published {day} · received {received}\n{source}"
        ),
        "sentiment.value.us_real_gdp_annualized_qoq_pct": (
            "US real GDP, annualized quarterly change {value}%"
        ),
        "sentiment.reason.duplicate_evidence": "Same event already counted",
        "watch.start": "Start monitoring",
        "watch.pause": "Pause monitoring",
        "watch.refresh": "Refresh",
        "watch.auto_start": "Monitor at startup",
        "watch.auto_start_tooltip": (
            "Starts monitoring public sources when the app opens. Tavily is enabled separately."
        ),
        "watch.auto_start_save_failed": "Startup preference could not be saved",
        "watch.discovery": "Include Tavily searches",
        "watch.discovery_with_x": "Include Tavily and X searches",
        "watch.discovery_with_x_tooltip": (
            "Searches use the Tavily quota. X is limited to 12 requests per launch "
            "and may bill for usage."
        ),
        "watch.discovery_tooltip": (
            "Topic discovery and targeted Trump and Musk monitoring within the Tavily quota."
        ),
        "watch.events": "Events",
        "watch.sources": "Sources and coverage",
        "watch.open_link": "Open source",
        "watch.filter_label": "Filter events",
        "watch.filter.all": "All events",
        "watch.filter.news": "Publications",
        "watch.filter.scheduled": "Scheduled events",
        "watch.summary": "{state} · {available}/{total} sources available",
        "watch.partial_summary": "Partial sources: {count}",
        "watch.state.running": "Monitoring active",
        "watch.state.paused": "Monitoring paused",
        "watch.state.busy": "Collecting",
        "watch.failure": "Collection unavailable",
        "watch.events_empty": "No events for this selection.",
        "watch.column.event": "Event",
        "watch.column.source": "Source",
        "watch.column.markets": "Markets",
        "watch.column.original_time": "Original time (UTC)",
        "watch.column.received_time": "Received (UTC)",
        "watch.column.lag": "Delay",
        "watch.column.verification": "Attribution",
        "watch.column.status": "Status",
        "watch.column.cadence": "Cadence",
        "watch.column.last_success": "Success (UTC)",
        "watch.column.next_due": "Next check (UTC)",
        "watch.column.credits": "Tavily credits",
        "watch.column.gap": "Gap",
        "watch.credits_tooltip": "Credits used on the latest attempt.",
        "watch.gap_tooltip": "Observed gap beyond the expected check interval.",
        "watch.column.useful": "Useful / read",
        "watch.column.median_delay": "Median delay",
        "watch.useful_tooltip": (
            "Official facts relevant to tracked markets / unique facts in the last poll. "
            "Publications and revisions from the last 7 days, events in the next 30 days, "
            "recent SPF surveys."
        ),
        "watch.median_delay_tooltip": (
            "Median time from official publication to first receipt, "
            "using the latest poll that found newly published items with exact timestamps."
        ),
        "watch.delay_sample": "Sample: {count} · {time}",
        "watch.time.scheduled": "Scheduled · {time}",
        "watch.time.scheduled_date": "Scheduled · {day}",
        "watch.time.scheduled_date_tooltip": "Publication time has not been announced.",
        "watch.time.published": "Published · {time}",
        "watch.time.published_date": "Published · {day}",
        "watch.time.published_date_tooltip": "Publisher’s date. Time unknown.",
        "watch.time.updated": "Updated · {time}",
        "watch.time.unknown": "Unknown time",
        "watch.time.first_receipt": "First received · {time}",
        "watch.time.evidence_receipt": "This version received · {time}",
        "watch.verification.official": "Official",
        "watch.verification.original_link": "Original link found",
        "watch.verification.unconfirmed": "Unconfirmed",
        "watch.market.us_tech_100": "US Tech 100",
        "watch.market.france_40": "France 40",
        "watch.market.germany_40": "Germany 40",
        "watch.market.spot_gold": "Spot Gold",
        "watch.market.us_crude": "US Crude",
        "watch.source_status.idle": "Waiting",
        "watch.source_status.available": "Available",
        "watch.source_status.partial": "Partial",
        "watch.source_status.stale": "Stale",
        "watch.source_status.unavailable": "Unavailable",
        "watch.source_status.disabled": "Disabled",
        "watch.source_status.quota": "Quota reached",
        "watch.source_incomplete": "Full source coverage was unavailable.",
        "watch.source_detail.invalid_feed_entries": "Some publications could not be read.",
        "watch.source_detail.x_access_denied": "X refused the token or project permissions.",
        "watch.source_detail.x_budget_exhausted": "The 12-request X limit has been reached.",
        "watch.source_detail.x_network_error": "X is temporarily unreachable.",
        "watch.source_detail.x_page_incomplete": "Each poll reads one X results page.",
        "watch.source_detail.x_poll_too_soon": "The next X poll has been deferred.",
        "watch.source_detail.x_rate_limited": "X applied a rate limit.",
        "watch.source_detail.x_request_failed": "X refused the search.",
        "watch.source_detail.x_response_invalid": "The X response is unusable.",
        "watch.source_detail.x_token_missing": "The X token is missing.",
        "watch.source_detail.fed_statement_unconfirmed": (
            "The rate decision could not be read in the statement."
        ),
        "watch.source_detail.fed_statement_unreachable": (
            "The Fed statement is temporarily unavailable."
        ),
        "watch.last_attempt": "Last attempt · {time} UTC",
        "watch.duration.day": "{value} d",
        "watch.duration.hour": "{value} h",
        "watch.duration.minute": "{value} min",
        "watch.duration.second": "{value} s",
        "nav.diagnostics": "Diagnostics",
        "nav.settings": "Settings",
        "workspace.tools": "Tools",
        "workspace.manual_tools": "Manual orders",
        "nav.collapse": "Collapse navigation",
        "nav.expand": "Expand navigation",
        "header.account": "Account",
        "header.no_account": "No account",
        "header.environment": "Environment",
        "header.execution": "Mode",
        "header.data": "Data",
        "header.ai": "AI",
        "header.connect": "Connect",
        "header.connecting": "Connecting…",
        "header.connected": "Connected ✓",
        "header.disconnect_action": "Disconnect",
        "header.connect_help": "Open a read-only IG session.",
        "header.connected_help": "IG session connected. Click to disconnect.",
        "header.broker_busy_help": "IG session connected. An operation is in progress.",
        "header.read_only_safety": "{environment} · SIMULATION · no IG order",
        "header.manual_demo_safety": "DEMO · confirm each manual order",
        "header.manual_live_safety": "LIVE · confirm each real order",
        "header.account_family_cfd": "CFD",
        "header.account_family_options": "BARRIERS & OPTIONS",
        "header.account_family_spreadbet": "SPREAD BET",
        "header.account_family_shares": "SHARES",
        "header.account_family_unknown": "IG ACCOUNT",
        "header.account_connect_first": "No account — connect DEMO or LIVE",
        "header.account_selector_help": (
            "Accounts from the connected IG environment. Disconnect the active session before "
            "switching between DEMO and LIVE."
        ),
        "header.account_metrics_unavailable": (
            "IG equity: N/A · Balance: N/A · Available: N/A · PnL: N/A"
        ),
        "header.account_metrics": (
            "IG equity: {equity} · Balance: {balance} · Available: {available} · PnL: {pnl}"
        ),
        "header.account_metrics_tooltip": "REST/stream account data received at {timestamp}",
        "header.metric.equity": "IG equity",
        "header.metric.balance": "Balance",
        "header.metric.available": "Available",
        "header.metric.pnl": "IG PnL",
        "status.analysis": "ANALYSIS",
        "status.paper": "LOCAL SIMULATION",
        "status.disconnected": "Disconnected",
        "status.not_configured": "Not configured",
        "status.ai.not_configured": "not configured",
        "status.ai.configured": "configured · manual launch",
        "status.ai.running": "analysis running",
        "status.ai.ready": "latest analysis available",
        "status.ai.stale": "latest analysis stale",
        "status.unavailable": "Unavailable",
        "status.unknown": "Unknown",
        "connection.busy": "A connection operation is already running.",
        "connection.already_connected": "An IG account is already connected.",
        "connection.profile_missing.demo": "Configure the IG DEMO profile first.",
        "connection.profile_missing.live": "Configure the IG LIVE profile first.",
        "connection.store_unavailable": "The system credential store is unavailable.",
        "connection.credentials_missing.demo": "DEMO credentials are missing from the store.",
        "connection.credentials_missing.live": "LIVE credentials are missing from the store.",
        "connection.not_connected": "No IG account is connected.",
        "connection.account_unknown": "This account is not part of the active session.",
        "connection.invalid_result": "The connection returned an invalid result.",
        "connection.session_token_invalid": (
            "IG rejected two consecutive session tokens. Wait about one minute, then reconnect. "
            "The credentials and API key were accepted."
        ),
        "connection.config_save_failed": (
            "The account is connected, but the profile could not be saved."
        ),
        "technical_journal.scan_failed": "Technical analysis failed.",
        "technical_journal.write_failed": "Failed to save technical analysis.",
        "technical_journal.closing": "Saving the last technical analyses…",
        "connection.closing": "Closing after the connection operation finishes…",
        "dashboard.scope.unavailable": "Simulation session unavailable — no data invented",
        "dashboard.scope.paper": "LOCAL SIMULATION · snapshot at {timestamp}",
        "dashboard.scope.ig_demo": "IG {ig_environment} · Read-only",
        "dashboard.tab.account": "Account and positions",
        "dashboard.monitoring.summary": (
            "Ready to confirm {ready}  ·  Waiting {waiting}  ·  Blocked {blocked}"
            "  ·  Open simulated positions {positions}"
        ),
        "dashboard.ig_demo.positions_unchecked": "Waiting for the IG position check.",
        "dashboard.ig_demo.positions_unavailable": (
            "IG {ig_environment} positions could not be loaded."
        ),
        "dashboard.kpi.equity": "Equity",
        "dashboard.kpi.balance": "IG account balance",
        "dashboard.kpi.available": "Available funds",
        "dashboard.kpi.account_pnl": "Current IG PnL",
        "dashboard.kpi.margin": "IG deposit / margin",
        "dashboard.kpi.day_pnl": "Realized PnL day",
        "dashboard.kpi.week_pnl": "Realized PnL week",
        "dashboard.kpi.month_pnl": "Realized PnL month",
        "dashboard.kpi.positions": "Open simulated positions",
        "dashboard.kpi.win_rate": "Win rate",
        "dashboard.kpi.profit_factor": "Profit factor",
        "dashboard.kpi.drawdown": "Drawdown",
        "dashboard.positions.title": "Open simulated positions — read-only",
        "dashboard.positions.empty": "No open simulated position in this session.",
        "dashboard.performance.unavailable": "Simulation history unavailable.",
        "dashboard.performance.no_equity_history": (
            "No equity curve is shown: no attested historical snapshot exists. "
            "Totals below, when present, are realized PnL only."
        ),
        "dashboard.performance.period.day": "Day",
        "dashboard.performance.period.week": "Week",
        "dashboard.performance.period.month": "Month",
        "dashboard.performance.period.year": "Year",
        "dashboard.performance.mode.currency": "Realized amount",
        "dashboard.performance.mode.percent": "% of opening capital",
        "dashboard.performance.no_realized_pnl": (
            "No attested realized PnL for this period and currency."
        ),
        "dashboard.performance.percent_unavailable": (
            "N/A: no timestamped opening capital supports an attested percentage."
        ),
        "dashboard.performance.realized_scope": (
            "Realized simulated PnL · {currency} · {count} attested closure(s)."
        ),
        "dashboard.ai.unavailable": (
            "No attested AI proposal. Nothing is generated or applied automatically."
        ),
        "dashboard.position.product": "Product",
        "dashboard.position.direction": "Direction",
        "dashboard.position.quantity": "Quantity",
        "dashboard.position.entry": "Entry",
        "dashboard.position.simulated_fill": "Simulated execution model {version}",
        "dashboard.position.mark": "Mark price",
        "dashboard.position.pnl": "Estimated net PnL",
        "dashboard.position.stop": "Confirmed stop",
        "dashboard.position.status": "State",
        "catalogue.search": "Add from IG",
        "catalogue.follow": "Add to watchlist",
        "scanner.follow.no_product": (
            "No product in the current catalogue matches {epic}. "
            "Choose a specific instrument in the IG Catalogue tab."
        ),
        "scanner.follow.choose_product": "Choose the product to follow for {epic}.",
        "catalogue.query_placeholder": "Filter the catalogue as you type…",
        "catalogue.empty": "No local inventory is available. Navigation does not call IG.",
        "catalogue.inventory": (
            "Catalogue: {count} product(s) · {visible} visible · local inventory {timestamp}. "
            "Typing filters locally without calling IG."
        ),
        "catalogue.results": (
            "{visible}/{count} product(s) visible · last IG addition “{query}” · "
            "snapshot {timestamp}."
        ),
        "catalogue.analysis_unavailable": (
            "Analysis unavailable: no attested closed candle in the V2 runtime."
        ),
        "scanner.status.unavailable": "Scanner unavailable — no invented data.",
        "scanner.status.summary": (
            "{visible}/{configured} market(s) shown · state {state} · projection {timestamp}. "
            "Scores remain UNKNOWN until attested session candles exist."
        ),
        "scanner.column.market": "Reference market",
        "scanner.column.asset": "Asset class",
        "scanner.column.last": "Last",
        "scanner.column.change": "Change",
        "scanner.column.freshness": "Source / age",
        "scanner.column.technical": "Technical",
        "scanner.column.context": "Context",
        "scanner.context.unknown": "UNKNOWN",
        "scanner.context.catalyst": "CATALYST",
        "scanner.context.aligned": "ALIGNED",
        "scanner.context.caution": "CAUTION",
        "scanner.context.unfavorable": "UNFAVORABLE",
        "scanner.context.no_evidence": (
            "No attested macro/AI context applies to this product."
        ),
        "scanner.context.veto_yes": "yes",
        "scanner.context.veto_no": "no",
        "scanner.context.tooltip": (
            "Advisory context only — neither a recommendation nor a probability.\n"
            "Components:\n{components}\nSafety veto: {veto}\n"
            "Reasons: {reasons}\nProvenance: {provenance}"
        ),
        "scanner.column.direction": "Direction",
        "scanner.column.decision": "Decision",
        "scanner.column.reason": "Reason",
        "scanner.column.evaluated": "Evaluated at",
        "scanner.direction.unknown": "UNKNOWN",
        "scanner.direction.bullish": "BULLISH",
        "scanner.direction.bearish": "BEARISH",
        "scanner.direction.neutral": "NEUTRAL",
        "scanner.decision.unavailable": "UNAVAILABLE",
        "scanner.decision.candidate": "OPPORTUNITY",
        "scanner.decision.watch": "WATCH",
        "scanner.decision.no_trade": "NO_TRADE",
        "scanner.reason.session_ohlc_warming_up": ("Session candles: {observed}/{required}"),
        "scanner.reason.analysis_pending": "Analysis pending ({observed} candles)",
        "scanner.reason.no_confirmed_breakout": "No confirmed breakout",
        "watchlist.analysis_pending": (
            "Advisory analysis is waiting for enough attested data. "
            "No ticket or order is created from this view."
        ),
        "watchlist.no_market": "No reference market is selected.",
        "watchlist.no_product": "No followed product",
        "barrier_demo.title": "Barrier and knock-out level · IG {ig_environment}",
        "barrier_demo.quantity": "Indicative quantity",
        "barrier_demo.target": "Target premium (points)",
        "barrier_demo.none": "None",
        "barrier_demo.exposure.CALL": "Bullish (Call)",
        "barrier_demo.exposure.PUT": "Bearish (Put)",
        "barrier_demo.exposure.unknown": "Unknown",
        "barrier_demo.from_label": " from the catalogue",
        "barrier_demo.contract": (
            "Exposure {side} · Underlying KO {ko} · Expiry {expiry} · IG market state {state}"
        ),
        "barrier_demo.quote": (
            "Opening premium {premium} points · Quoted {time} · Received {received}"
            " · {source} · Value per point per contract {unit_value}"
        ),
        "barrier_demo.source.rest": "IG market details",
        "barrier_demo.source.stream": "IG price stream",
        "barrier_demo.awaiting_details": "IG details for the exact contract are unverified.",
        "barrier_demo.missing.ko": "knock-out level",
        "barrier_demo.missing.premium": "opening premium",
        "barrier_demo.missing.value": "currency or value per point per contract",
        "barrier_demo.missing.time": "fresh non-delayed quote",
        "barrier_demo.unavailable": "Estimate unavailable · Missing evidence {fields}",
        "barrier_demo.estimate": (
            "Total premium {prime} {currency} · Maximum loss at KO {loss} {currency}"
            " · Gross result at the target premium {target}"
        ),
        "barrier_demo.constraints": (
            "Estimates before fees. The KO belongs to the contract. A CFD stop is separate."
            " Buy a Barrier Call or Put"
            " on the IG platform. KO submission through the public API is unqualified."
        ),
        "watchlist.remove_product": "Remove from watchlist",
        "watchlist.technical.summary": (
            "{market} · Direction {direction} · Decision {decision} · "
            "Technical {technical} · Context {context}\n"
            "Observed closed candles: {observed}/{required} · Evaluated: {evaluated}\n"
            "Reasons: {reasons}. Scores are explainable rankings, not probabilities."
        ),
        "watchlist.technical.product_fallback": (
            "Fallback source: M1 candles built from the exact product PRICE quotes; they are "
            "not presented as the underlying chart."
        ),
        "watchlist.technical.reference": "Indicative Scanner analysis · Reference {epic}",
        "watchlist.technical.graph_indicators": (
            "Contract indicators appear on the Chart tab as soon as they can be calculated."
        ),
        "watchlist.signal.strategy": "Strategy",
        "watchlist.signal.product": "Product",
        "watchlist.signal.direction": "Signal",
        "watchlist.signal.state": "Data",
        "watchlist.signal.entry": "Entry",
        "watchlist.signal.invalidation": "Inv.",
        "watchlist.signal.target": "Tgt.",
        "watchlist.signal.valid_until": "Expires",
        "watchlist.technical.no_signal": (
            "No attested strategy signal is available for this market."
        ),
        "watchlist.technical.detail": (
            "Signal: {signal_id} · Confidence: {confidence} · Quality: {quality}\n"
            "Generated: {generated} · Valid until: {valid_until}\n"
            "Reasons: {reasons}\nProvenance: {provenance}\n"
            "Attested features:\n{features}"
        ),
        "watchlist.plan.long": "Bullish / LONG scenario",
        "watchlist.plan.short": "Bearish / SHORT scenario",
        "watchlist.plan.no_trade": "NO_TRADE / Blockers",
        "watchlist.plan.unavailable": (
            "{direction} — no attested READY signal. No proposal is inferred."
        ),
        "watchlist.plan.scenario": (
            "{direction} · {strategy}\nEvidence product: {product}\n"
            "Entry: {entry} · Invalidation: {invalidation} · Target: {target}\n"
            "Valid until: {validity}\n"
            "Market direction only; no IG order side is inferred."
        ),
        "watchlist.plan.blockers": (
            "Scanner decision: {decision}\nBlockers: {blockers}\n"
            "No ticket or order is generated from this summary."
        ),
        "chart.overlay.entry_min": "Entry−",
        "chart.overlay.entry_max": "Entry+",
        "chart.overlay.invalidation": "Inv.",
        "chart.overlay.target": "Tgt.",
        "chart.overlay.fast_ema": "EMA F",
        "chart.overlay.slow_ema": "EMA S",
        "chart.overlay.support": "Sup.",
        "chart.overlay.resistance": "Res.",
        "watchlist.overlay.title": "Displayed signal:",
        "watchlist.overlay.signal_option": "{strategy} · {direction} · {state}",
        "watchlist.overlay.data_ready": "Data ready",
        "watchlist.overlay.other_scope": "Signal levels are hidden for this chart scope",
        "watchlist.overlay.signal_selector_tooltip": (
            "Choose the strategy projected on the chart. The matching Technical analysis "
            "row is selected; other ready indicators are not overlaid on this signal."
        ),
        "watchlist.overlay.entry": "Entry zone",
        "watchlist.overlay.invalidation": "Invalidation",
        "watchlist.overlay.target": "Target",
        "watchlist.overlay.ema": "EMA",
        "watchlist.overlay.rsi": "RSI",
        "watchlist.overlay.structure": "Support / Resistance",
        "watchlist.overlay.indicator_panel": "Lower panel:",
        "watchlist.overlay.indicator_panel_tooltip": (
            "Only one indicator with its own scale is displayed below price."
        ),
        "watchlist.panel.none": "None",
        "chart.panel.rsi.oversold": "Oversold",
        "chart.panel.rsi.overbought": "Overbought",
        "chart.panel.macd.line": "MACD",
        "chart.panel.macd.signal": "Signal",
        "chart.panel.macd.histogram": "Histogram",
        "watchlist.overlay.availability_tooltip": (
            "A checkbox is active only when the selected signal produces that datum."
        ),
        "watchlist.indicators.unavailable": (
            "Indicators: select an attested technical signal."
        ),
        "watchlist.indicators.graph_current": (
            "Chart indicators · {epic} · {timeframe}/{basis} · {count} closed candles"
        ),
        "watchlist.indicators.graph_warming": "Insufficient continuous history",
        "watchlist.indicators.snapshot": (
            "M1 snapshot for {strategy} · ATR: {atr} · RSI: {rsi}. "
            "Historical curves are not invented."
        ),
        "watchlist.indicators.snapshot_detailed": (
            "Displayed signal {strategy} · data usable by this signal: {values}. Other "
            "market-ready indicators remain visible in Technical analysis but are not "
            "applied to this signal."
        ),
        "watchlist.indicators.none_for_signal": "no numeric indicator available",
        "watchlist.indicators.atr": "ATR",
        "watchlist.indicators.rsi": "RSI",
        "watchlist.indicators.fast_ema": "Fast EMA",
        "watchlist.indicators.slow_ema": "Slow EMA",
        "watchlist.indicators.support": "Support",
        "watchlist.indicators.resistance": "Resistance",
        "watchlist.indicators.heading": (
            "Market-ready indicators — all active strategies"
        ),
        "watchlist.indicator.column.name": "Indicator",
        "watchlist.indicator.column.value": "Value",
        "watchlist.indicator.column.params": "Params",
        "watchlist.indicator.column.state": "State",
        "watchlist.indicator.column.candles": "Candles",
        "watchlist.indicator.column.source": "Source",
        "watchlist.indicator.state.ready": "READY",
        "watchlist.indicator.state.warming_up": "WARMING",
        "watchlist.indicator.state.invalid": "INVALID",
        "watchlist.indicator.name.ema": "EMA",
        "watchlist.indicator.name.atr": "ATR",
        "watchlist.indicator.name.rsi": "RSI",
        "watchlist.indicator.name.recent_levels": "Recent levels",
        "watchlist.indicator.name.volume_ratio": "Volume ratio",
        "watchlist.indicator.component.support": "Support",
        "watchlist.indicator.component.resistance": "Resistance",
        "watchlist.indicator.tooltip": (
            "Reasons: {reasons}\nProvenance:\n{provenance}"
        ),
        "watchlist.ai.unavailable": (
            "UNKNOWN — no specific attested AI analysis is associated with {market} ({epic}) "
            "in this session. Macro / AI allows a manual advisory call with consent; changing "
            "tabs never triggers an OpenAI call."
        ),
        "watchlist.ai.unavailable_reasons": (
            "Reasons: {reasons}. Verify sources, then manually run an advisory analysis from "
            "Macro / AI."
        ),
        "watchlist.ai.scope_global": "global market context",
        "watchlist.ai.scope_mismatch": (
            "{market} — the latest AI analysis is out of scope (scope: {scope})."
        ),
        "watchlist.ai.scope_mismatch_detail": (
            "No instrument-specific bias is inferred from an analysis of another instrument. "
            "Open Macro / AI to inspect or rerun the analysis."
        ),
        "watchlist.ai.stale": (
            "{market} — advisory analysis is stale ({scope}). Generated: {generated} · valid "
            "until: {valid_until}. Rerun the analysis before interpreting it."
        ),
        "watchlist.ai.summary": (
            "{market} — advisory analysis ({scope})\n"
            "Bias: {bias} · event risk: {risk} · uncalibrated internal index: {confidence}\n"
            "Generated: {generated} · valid until: {valid_until}\n"
            "Summary: {summary}\nFlags: {flags}\n"
            "A global scope describes shared context, not an instrument-specific bias. This "
            "analysis is neither an order nor a probability of success."
        ),
        "watchlist.ai.sources": "Sources used ({count}):\n{sources}",
        "watchlist.ai.open_macro": "Open Macro / AI",
        "watchlist.history.session_only": (
            "History is strictly limited to this session · EPIC {epic}\n"
            "Observed M1 candles: {candles} · First: {first} · Last: {last}\n"
            "No IG history, backtest or trade is invented or loaded automatically."
        ),
        "positions.safety": (
            "Read-only · local simulated positions remain separate from IG broker data · "
            "no modify or close action is available."
        ),
        "positions.broker_unavailable": (
            "Broker position/order data is not loaded in the V2 runtime. No data is simulated."
        ),
        "positions.paper_empty": "No open simulated position in this session.",
        "positions.broker_unchecked": "Refresh this view to check positions with IG.",
        "positions.broker_checked": "Last checked with IG on {timestamp} (local time).",
        "positions.broker_empty": (
            "No open positions · last checked with IG on {timestamp} (local time)."
        ),
        "positions.safety_manual_demo": (
            "Manual IG DEMO for market entries. Pending for STOP and LIMIT orders. "
            "IG LIVE is read-only."
        ),
        "positions.safety_manual_live": (
            "IG LIVE · Real account. Each order requires explicit confirmation."
        ),
        "manual_live.confirm_title": "IG LIVE · Confirm real-money operation",
        "manual_live.confirm_text": "Confirming sends this operation to the real IG account.",
        "manual_live.confirm_yes": "Send to IG LIVE",
        "manual_demo.error.live_disabled": "IG LIVE is read-only in this launch.",
        "manual_demo.error.live_openings_disarmed": (
            "Enable opening orders for this LIVE account and prepare the operation again."
        ),
        "manual_demo.tab": "Manual IG {ig_environment}",
        "manual_demo.unavailable": "Connect an eligible IG {ig_environment} CFD account.",
        "manual_demo.ready": "IG {ig_environment} account connected. Refresh the broker positions.",
        "manual_demo.entry_group": "Market entry · IG {ig_environment} CFD",
        "manual_demo.product": "IG contract",
        "manual_demo.product_prompt": "Select the pilot contract",
        "manual_demo.direction": "Side",
        "manual_demo.direction_prompt": "Select the side",
        "manual_demo.buy": "Buy (BUY)",
        "manual_demo.sell": "Sell (SELL)",
        "manual_demo.quantity": "Quantity (IG minimum size required)",
        "manual_demo.stop_distance": "Stop distance (points)",
        "manual_demo.limit_distance": "Take-profit limit (points)",
        "manual_demo.limit_placeholder": "Optional",
        "manual_demo.knockout_note": "Knock-out (KO) levels are set on Barrier products.",
        "manual_demo.stop_estimate": "Indicative loss at the stop {value}",
        "manual_demo.limit_estimate": "Indicative gross gain {value}",
        "manual_demo.estimate_tooltip": "Estimate excludes spread, slippage and fees.",
        "manual_demo.arm_openings": "Allow opening orders for this {ig_environment} session",
        "manual_demo.prepare_open": "Prepare opening order",
        "manual_demo.positions": "Broker positions · IG {ig_environment}",
        "manual_demo.refresh": "Refresh",
        "manual_demo.reconcile": "Check status with IG",
        "manual_demo.epic": "EPIC",
        "manual_demo.size": "Quantity",
        "manual_demo.entry_level": "Entry",
        "manual_demo.stop": "Stop",
        "manual_demo.limit": "Limit",
        "manual_demo.currency": "Currency",
        "manual_demo.position_read_only": "This position type is available in read-only mode.",
        "manual_demo.stop_level": "New stop level",
        "manual_demo.prepare_stop": "Prepare stop adjustment",
        "manual_demo.prepare_close": "Prepare close",
        "manual_demo.confirm_title": "IG {ig_environment} · Confirm the operation",
        "manual_demo.confirm_text": (
            "Check the details before sending this request to IG {ig_environment}."
        ),
        "manual_demo.confirm_yes": "Send to IG {ig_environment}",
        "manual_demo.confirm_no": "Cancel",
        "manual_demo.confirm.open": "Open a market position with a protective stop",
        "manual_demo.confirm.stop": "Tighten the position’s stop",
        "manual_demo.confirm.close": "Close the entire position at market",
        "manual_demo.confirm.pending_create": "Place a working order with IG {ig_environment}",
        "manual_demo.confirm.pending_edit": "Edit the selected working order",
        "manual_demo.confirm.pending_cancel": "Cancel the selected working order",
        "manual_demo.confirm.previous_entry": "Current trigger level {value}",
        "manual_demo.confirm.entry": "Trigger level {value}",
        "manual_demo.pending.confirm.expiry": "Time in force · {value}",
        "manual_demo.pending.heading": "IG {ig_environment} working orders",
        "manual_demo.pending.new": "New working order · France 40 cash (EUR CFD)",
        "manual_demo.pending.direction": "Direction",
        "manual_demo.pending.type": "Order type",
        "manual_demo.pending.type.limit": "Limit (LIMIT)",
        "manual_demo.pending.type.stop": "Trigger (STOP)",
        "manual_demo.pending.type_hint": (
            "LIMIT waits for a more favorable price. STOP waits for the price to cross the level."
        ),
        "manual_demo.pending.size": "Size",
        "manual_demo.pending.entry": "Trigger level",
        "manual_demo.pending.stop": "Protective stop distance (pts)",
        "manual_demo.pending.target": "Take-profit distance (pts)",
        "manual_demo.pending.column.entry": "Trigger",
        "manual_demo.pending.column.stop": "Stop (pts)",
        "manual_demo.pending.column.target": "Target (pts)",
        "manual_demo.pending.epic": "Contract · Currency",
        "manual_demo.pending.expiry": "Time in force",
        "manual_demo.pending.expiry_enabled": "Set a UTC expiry",
        "manual_demo.pending.gtc": "Until cancelled",
        "manual_demo.pending.native": "After confirmation, IG monitors the trigger.",
        "manual_demo.pending.prepare": "Prepare the order",
        "manual_demo.pending.edit": "Edit selected order",
        "manual_demo.pending.cancel": "Cancel selected order",
        "manual_demo.pending.unchecked": "Checking working orders with IG {ig_environment}.",
        "manual_demo.pending.empty": "No working order on this IG {ig_environment} account.",
        "manual_demo.pending.checked": "IG order list checked at {timestamp}.",
        "manual_demo.pending.keep_target": "Blank · keep the current take-profit",
        "manual_demo.pending.estimates": (
            "At stop {loss} EUR · At target {gain} EUR · Indicative gross amounts"
        ),
        "manual_demo.pending.read_only": "Read-only order · Outside the manual pilot scope.",
        "manual_demo.pending.confirmed": "Confirmed by IG {ig_environment}. Order list updated.",
        "manual_demo.pending.confirmed_list_unavailable": (
            "Confirmed by IG {ig_environment}. The order list is temporarily unavailable."
        ),
        "manual_demo.error.working_orders_unavailable": (
            "Could not read the IG {ig_environment} order list."
        ),
        "manual_demo.error.working_order_changed": (
            "The working order changed or is no longer available. Refresh the IG order list."
        ),
        "manual_demo.error.trigger_level": (
            "Keep the trigger on the required side of the price for this order type and direction."
        ),
        "manual_demo.error.working_order_expiry": "Choose a future expiry in UTC.",
        "manual_demo.error.working_order_risk": "The edit must respect the original order risk.",
        "manual_demo.confirm.account": "IG {ig_environment} account {account}",
        "manual_demo.confirm.pilot_account": (
            "Orders will use this {ig_environment} account."
        ),
        "manual_demo.confirm.market": "{epic} · {side}",
        "manual_demo.confirm.size": "Quantity {value}",
        "manual_demo.confirm.quote": "Indicative price {value}",
        "manual_demo.confirm.stop_distance": "Stop distance {value} points",
        "manual_demo.confirm.limit_distance": "Take-profit limit distance {value} points",
        "manual_demo.confirm.previous_stop": "Current stop {value}",
        "manual_demo.confirm.stop_level": "New stop {value}",
        "manual_demo.confirm.fx": (
            "FX {pair} · {bid} / {offer} · estimated fee {fee} %"
        ),
        "manual_demo.confirm.at_stop": "Estimated loss at stop with fees {value} {currency}",
        "manual_demo.confirm.after_fees": "Estimated gain at limit with fees {value} {currency}",
        "manual_demo.confirm.loss": (
            "Estimated loss including spread and slippage {value} {currency}"
        ),
        "manual_demo.confirm.gain": "Indicative gross gain at the limit {value} {currency}",
        "manual_demo.confirm.budget": "Available risk limit {value} {currency}",
        "manual_demo.confirm.slippage": "The execution price and actual loss may differ.",
        "manual_demo.working": "Checking with IG {ig_environment}…",
        "manual_demo.prepared": "Operation prepared. Review the details.",
        "manual_demo.cancelled": "Operation cancelled.",
        "manual_demo.submitted": "IG {ig_environment} confirmed the operation. Positions updated.",
        "manual_demo.refreshed": "IG {ig_environment} account positions refreshed.",
        "manual_demo.reconciled": (
            "Verification complete. IG {ig_environment} account positions refreshed."
        ),
        "manual_demo.submission.not_sent": "Order not sent. {reason}",
        "manual_demo.error.context_changed": (
            "The IG {ig_environment} context changed. Check the active account."
        ),
        "manual_demo.error.busy": "An IG {ig_environment} operation is in progress.",
        "manual_demo.error.pending": "Verification is pending. Check the status with IG.",
        "manual_demo.error.uncertain": (
            "The IG result is uncertain. Use ‘Check status with IG’ before trying again."
        ),
        "manual_demo.error.rejected": "Order rejected by IG {ig_environment}.",
        "manual_demo.error.invalid_input": "Check the order parameters and contract rules.",
        "manual_demo.error.account": (
            "IG did not confirm an active {ig_environment} CFD account in the required currency."
        ),
        "manual_demo.error.market": "IG market conditions do not allow this operation.",
        "manual_demo.error.quote": "A sufficiently recent live IG quote is required.",
        "manual_demo.error.open_position": (
            "IG reports an open position on the selected {ig_environment} account."
        ),
        "manual_demo.error.working_order": (
            "IG reports a working order on the selected {ig_environment} account."
        ),
        "manual_demo.error.account_scope": (
            "The selected account is outside the scope for opening orders in this "
            "{ig_environment} CFD pilot."
        ),
        "manual_demo.error.exposure_unavailable": (
            "Could not verify the positions and working orders on the IG {ig_environment} account."
        ),
        "manual_demo.error.position_cap": (
            "The account has reached its limit for positions and working orders."
        ),
        "manual_demo.error.amount_cap": "This operation would exceed the exposure amount limit.",
        "manual_demo.error.exposure_unresolved": "An IG order still requires reconciliation.",
        "manual_demo.error.ledger": (
            "IG history did not allow verification of the daily loss limit."
        ),
        "manual_demo.error.fx_unavailable": "IG currency quote unavailable or stale.",
        "manual_demo.error.fx_changed": "Currency risk has changed. Check the ticket again.",
        "manual_demo.error.risk": "Risk limits block this operation.",
        "manual_demo.error.changed": "Conditions changed. Prepare the operation again.",
        "manual_demo.error.spread_changed": (
            "The spread widened after preparation. Prepare the operation again."
        ),
        "manual_demo.error.dealing_rules_changed": (
            "The stop or limit no longer meets IG’s distance rules. Check the ticket."
        ),
        "manual_demo.error.session_attestation": (
            "IG did not confirm the active account just before submission. "
            "Check the {ig_environment} connection."
        ),
        "manual_demo.error.blocked": (
            "Opening orders are blocked for this {ig_environment} session."
        ),
        "manual_demo.error.expired": "The confirmation expired. Prepare the operation again.",
        "manual_demo.error.position": (
            "IG did not confirm a position compatible with this operation."
        ),
        "manual_demo.error.unavailable": (
            "The IG {ig_environment} check failed. Verify the account status."
        ),
        "positions.pending_unavailable": (
            "No pending broker order is loaded in V2. No data is simulated."
        ),
        "positions.order_history_unavailable": (
            "Broker order history is not loaded. The local simulation journal remains available "
            "under History / Analytics."
        ),
        "positions.history.title": "Broker orders · IG {ig_environment}",
        "positions.history.unchecked": "Refresh to see the last 30 days of IG activity.",
        "positions.history.unavailable": "Could not load the IG {ig_environment} order history.",
        "positions.history.checked": "Last 30 days · last checked with IG on {timestamp}.",
        "positions.history.empty": "No position activity in the last 30 days.",
        "positions.history.truncated": "Showing the most recent activity only.",
        "positions.history.date": "Date (local time)",
        "positions.history.operation": "Operation",
        "positions.history.market": "Market",
        "positions.history.price": "Price",
        "positions.history.status": "Status",
        "positions.history.open": "Opening",
        "positions.history.amend": "Stop or limit amendment",
        "positions.history.close": "Closure",
        "positions.history.partial_close": "Partial closure",
        "positions.history.position": "Position activity",
        "positions.history.pending_order": "Working order activity",
        "positions.history.pending_created": "Working order created",
        "positions.history.pending_edited": "Working order amended",
        "positions.history.pending_removed": "Working order removed",
        "positions.history.pending_filled": "Working order filled",
        "positions.history.accepted": "Accepted",
        "positions.history.rejected": "Rejected",
        "positions.history.unknown": "Unknown",
        "positions.alerts_empty": (
            "No local alert was observed in this session. The persistent inbox and external "
            "notifications are not enabled yet."
        ),
        "paper.save": "Save simulation session",
        "paper.restore": "Restore latest session",
        "paper.local_only": "Local storage only — nothing is sent to IG.",
        "paper.save_empty": "There is no simulation state to save.",
        "paper.save_succeeded": "Simulation session saved locally.",
        "paper.save_failed": "Simulation save refused: {detail}",
        "paper.restore_missing": "There is no local simulation database to restore.",
        "paper.restore_empty": "The local database contains no simulation snapshot.",
        "paper.restore_succeeded": (
            "Latest simulation session restored locally — nothing was sent to IG."
        ),
        "paper.restore_failed": "Simulation restore refused: {detail}",
        "paper.restore_title": "Restore simulation session",
        "paper.restore_question": (
            "Replace the current local simulation session with the latest snapshot?"
        ),
        "paper.stop": "Tighten simulated stop",
        "paper.stop_title": "Local simulated stop",
        "paper.stop_question": "New stop level:",
        "paper.stop_invalid": "Invalid stop level.",
        "paper.stop_succeeded": "Local simulated stop updated and attested.",
        "paper.stop_failed": "Simulated stop update refused: {detail}",
        "paper.close": "Close simulated position",
        "paper.close_title": "Close simulated position",
        "paper.close_question": (
            "Close local position {position_id} at the latest executable price?"
        ),
        "paper.close_succeeded": "Simulated position closed locally.",
        "paper.close_failed": "Simulated close refused: {detail}",
        "paper.open_title": "Confirm local simulated opening",
        "paper.open_question": (
            "Open this position in the local simulation session only?\n\n"
            "Exact product: {product}\nCanonical market: {underlying}\n"
            "Order side: {direction}\nQuantity: {quantity}\nSimulated entry: {entry}\n"
            "Stop: {stop}\nTarget: {target}\nKO: {knockout}\n"
            "Estimated loss: {loss} {currency}\nEstimated costs: {costs} {currency}\n"
            "Price source: {source}\nTimestamp: {timestamp}\n\n"
            "This action sends no order to IG."
        ),
        "paper.open_succeeded": "Position opened in the local simulation session.",
        "paper.open_invalid": "Invalid simulation submission.",
        "paper.scanner_changed": "The Scanner signal has changed. Review the proposal again.",
        "paper.open_stale": "Simulated opening refused: the quote has expired.",
        "paper.open_expired": "Simulated opening refused: the draft has expired.",
        "paper.open_failed": "Simulated opening refused: {detail}",
        "paper.ticket.preparation_safety": (
            "Local simulation preparation. The exact IG product, its canonical binding and a fresh "
            "live quote are required. Local opening requires RiskEngine evaluation and explicit "
            "confirmation; no order is sent to IG."
        ),
        "paper.ticket.select_product": (
            "Double-click an exact product in the IG Catalogue to prepare its checks."
        ),
        "paper.ticket.ready": (
            "READY FOR PREPARATION — identity, binding and quote are attested. Explicit local "
            "simulation confirmation remains required."
        ),
        "paper.ticket.prepare_draft": "Prepare simulation draft",
        "paper.ticket.back_to_evidence": "Back to checks",
        "paper.ticket.withdraw": "Discard ticket",
        "paper.ticket.withdraw_tooltip": "Record the decision to discard this simulation ticket",
        "paper.ticket.withdrawn": "Ticket discarded and recorded.",
        "paper.ticket.archive_failed": "The ticket is still available. Archiving failed.",
        "paper.ticket.observation_failed": "This review could not be saved.",
        "paper.ticket.blocked": "{status} — simulation preparation is blocked.",
        "paper.ticket.field": "Control",
        "paper.ticket.value": "Attested value",
        "paper.ticket.product": "Product",
        "paper.ticket.product_epic": "Exact product EPIC",
        "paper.ticket.product_type": "Product type",
        "paper.ticket.underlying": "Canonical market",
        "paper.ticket.reference_epic": "Reference EPIC",
        "paper.ticket.binding_provenance": "Binding provenance",
        "paper.ticket.metadata_source": "Metadata source",
        "paper.ticket.currency": "Currency",
        "paper.ticket.deal_constraints": "Product constraints",
        "paper.ticket.bid_offer": "Bid / Offer",
        "paper.ticket.market_status": "Market status",
        "paper.ticket.quote_source": "Source / received",
        "paper.ticket.blocker": "Blocker",
        "paper.ticket.reason.EXACT_PRODUCT_BINDING_REQUIRED": (
            "Exact product-to-market binding missing; no name or EPIC inference"
        ),
        "paper.ticket.reason.PRODUCT_TYPE_UNKNOWN": "Unknown product type",
        "paper.ticket.reason.PRODUCT_CURRENCY_UNAVAILABLE": "Product currency unavailable",
        "paper.ticket.reason.BID_OFFER_UNAVAILABLE": "Bid/Offer unavailable",
        "paper.ticket.reason.BID_OFFER_INVALID": "Invalid Bid/Offer",
        "paper.ticket.reason.MARKET_NOT_CONFIRMED_TRADEABLE": (
            "Market not confirmed TRADEABLE"
        ),
        "paper.ticket.reason.LIVE_QUOTE_REQUIRED": "Lightstreamer quote required",
        "paper.ticket.reason.LIVE_QUOTE_STALE": "Live quote is stale",
        "paper.ticket.reason.BROKER_DELAYED": "Broker quote is delayed",
        "paper.ticket.reason.IG_ENVIRONMENT_REQUIRED": "Explicit IG environment required",
        "paper.ticket.reason.IG_ACCOUNT_REQUIRED": "Explicit IG account required",
        "diagnostics.service": "Service",
        "diagnostics.state": "State",
        "diagnostics.summary": "Summary",
        "diagnostics.observed": "Observed at",
        "diagnostics.reasons": "Reasons",
        "diagnostics.service.ig-rest": "IG REST",
        "diagnostics.service.ig-streaming": "IG Streaming",
        "diagnostics.service.openai": "OpenAI",
        "diagnostics.openai.type": "Request type",
        "diagnostics.openai.started": "Attempt (local time)",
        "diagnostics.openai.finished": "End (local time)",
        "diagnostics.openai.state": "Network status",
        "diagnostics.openai.model": "Model",
        "diagnostics.openai.markets": "Markets",
        "diagnostics.openai.detail": "Details",
        "diagnostics.openai.empty": "No OpenAI request attempts recorded.",
        "diagnostics.openai.notice": "OpenAI request attempts and network responses.",
        "diagnostics.openai.unavailable": "Not available",
        "diagnostics.openai.pending": "Pending",
        "diagnostics.openai.no_detail": "No details",
        "diagnostics.openai.request_body": "Request content",
        "diagnostics.openai.response_body": "Response content",
        "diagnostics.openai.select": "Select a request.",
        "diagnostics.openai.body_unavailable": "Content unavailable for this request.",
        "diagnostics.openai.awaiting_response": "Waiting for the network response.",
        "diagnostics.openai.kind.plans_web": "Market plans · web research",
        "diagnostics.openai.kind.plans_structured": "Market plans · structured analysis",
        "diagnostics.openai.kind.watch_automatic": "Market watch · automatic analysis",
        "diagnostics.openai.kind.watch_manual": "Market watch · manual analysis",
        "diagnostics.openai.kind.unknown": "Unknown request type",
        "diagnostics.openai.state.started": "Attempt in progress",
        "diagnostics.openai.state.response": "Network response received",
        "diagnostics.openai.state.failed": "Network or HTTP error",
        "diagnostics.openai.state.unknown": "Unknown status",
        "diagnostics.service.paper-sqlite": "SQLite / simulation",
        "diagnostics.service.official-news": "Official news",
        "diagnostics.public_watch": "Global watch",
        "diagnostics.public_watch.waiting": "Waiting for first source results",
        "diagnostics.public_watch.error": "Collection error",
        "diagnostics.public_watch.paused": "Watch paused",
        "diagnostics.public_watch.collecting": "Public collection active",
        "diagnostics.public_watch.unavailable": "No recent source results available",
        "diagnostics.public_watch.coverage": "{available}/{total} public sources current",
        "diagnostics.status.ready": "READY",
        "diagnostics.status.warming_up": "WARMING UP",
        "diagnostics.status.stale": "STALE",
        "diagnostics.status.unavailable": "UNAVAILABLE",
        "diagnostics.status.not_applicable": "NOT APPLICABLE",
        "diagnostics.summary.connected": "Connected",
        "diagnostics.summary.connecting": "Connecting",
        "diagnostics.summary.disconnected": "Disconnected",
        "diagnostics.summary.live": "Live stream",
        "diagnostics.summary.not_configured": "Not configured",
        "diagnostics.summary.empty_session": "Empty local session",
        "diagnostics.summary.unsaved_changes": "Unsaved changes",
        "diagnostics.summary.snapshot_saved": "Snapshot saved",
        "diagnostics.summary.error": "Persistence error",
        "diagnostics.summary.metadata_available": "Metadata available",
        "diagnostics.summary.not_collected": "Not collected",
        "diagnostics.summary.configured": "Configured — manual action required",
        "diagnostics.summary.last_request_available": "Latest analysis available",
        "diagnostics.summary.last_request_stale": "Latest analysis stale",
        "diagnostics.summary.ready": "Ready",
        "diagnostics.summary.running": "Analysis running",
        "diagnostics.quality.market": "Market",
        "diagnostics.quality.epic": "Source EPIC",
        "diagnostics.quality.basis": "Price basis",
        "diagnostics.quality.resolution": "Time frame",
        "diagnostics.quality.candles": "Candles",
        "diagnostics.quality.first": "First (UTC)",
        "diagnostics.quality.last": "Last (UTC)",
        "diagnostics.quality.age": "Age",
        "diagnostics.quality.gaps": "Gaps",
        "diagnostics.quality.state": "Status / reasons",
        "diagnostics.quality.status.ready": "Available",
        "diagnostics.quality.status.degraded": "Needs review",
        "diagnostics.quality.status.unavailable": "Unavailable",
        "diagnostics.quality.no_attested_candles": "No verified candles",
        "diagnostics.quality.stale": "Last candle is stale",
        "diagnostics.quality.summary": "{total} archived series · {degraded} to review.",
        "diagnostics.quality.empty": "No archived candle series is available here.",
        "diagnostics.quality.archive_hint": "Double-click an M1 series to prepare its replay.",
        "diagnostics.quality.archive_unavailable": (
            "This series cannot be selected for a new replay."
        ),
        "diagnostics.no_active_probe": (
            "This page performs no active probe. Only actually observed events are shown."
        ),
        "settings.connections_summary": (
            "Configured environment: {environment}\nRead-only mode: enabled\n"
            "Manual LIVE requires the launch option. AUTO cannot be enabled here."
        ),
        "settings.markets_summary": "{bindings} exact product/market binding(s) configured.",
        "settings.strategies_summary": (
            "Opportunity threshold: {candidate}/100\nWatch threshold: {watch}/100\n"
            "Strategy changes are not exposed in this lot."
        ),
        "settings.risk_summary": (
            "Existing safeguards remain active. No risk setting is changed automatically."
        ),
        "settings.ai_summary": (
            "Advisory AI only. No external call or parameter change without explicit consent."
        ),
        "settings.notifications_summary": "Advanced notifications are not configured.",
        "settings.advanced_summary": (
            "Advanced configuration is read-only in this lot. Secrets are never displayed."
        ),
        "history.period": "Period",
        "history.period_key": "Key",
        "history.amount": "Realized PnL",
        "history.events": "Events",
        "history.journal_scope": (
            "Append-only journal for the local simulation session. Internal payloads are not "
            "exposed in this view."
        ),
        "history.journal_filter": "Filter by event, market, or correlation…",
        "history.timestamp": "Timestamp",
        "history.event_type": "Event",
        "history.instrument": "Instrument",
        "history.correlation": "Correlation",
        "history.pnl": "PnL",
        "history.pnl_status": "PnL status",
        "history.statistics_scope": (
            "Attested realized simulated closures only. Currencies are never merged; a small "
            "sample remains exploratory."
        ),
        "history.metric": "Metric",
        "history.value": "Value",
        "history.win_rate": "Win rate",
        "history.profit_factor": "Profit factor",
        "history.drawdown": "Maximum realized drawdown",
        "history.pnl_scope": (
            "Simulation totals from the append-only journal, grouped by period and currency. "
            "They are not a broker equity curve."
        ),
        "history.journal_unavailable": (
            "The detailed journal is not projected in V2. No historical trade is invented."
        ),
        "history.statistics_unavailable": (
            "Statistics remain unavailable until qualified closed trades are projected."
        ),
        "history.ai_unavailable": (
            "No attested AI proposal exists. No parameter can be applied automatically."
        ),
        "optimization.status.insufficient": (
            "INSUFFICIENT_EVIDENCE · {count} attested closed simulated trade(s). "
            "No proposal is generated until the dataset and replay are qualified."
        ),
        "optimization.safety": (
            "Local diagnostics only · no data sent to external AI · "
            "no parameter can be changed from this view."
        ),
        "optimization.scope_summary": "Scope: {scope} · assessed {timestamp}",
        "optimization.evidence": "Evidence / control",
        "optimization.value": "Value",
        "optimization.scope": "Scope",
        "optimization.closed_trades_scope": "Positions closed in local simulation",
        "optimization.closed_trades": "Attested closed trades",
        "optimization.currencies": "Separate currencies",
        "optimization.dataset_version": "Dataset version",
        "optimization.external_ai": "External AI transfer",
        "optimization.not_authorized": "NOT AUTHORIZED",
        "optimization.proposals": "Advisory proposals",
        "optimization.blocker": "Blocker",
        "optimization.reason.NO_ATTESTED_CLOSED_TRADES": "No attested closed trade",
        "optimization.reason.SAMPLE_SIZE_EXPLORATORY": "Sample below 30 — exploratory",
        "optimization.reason.MULTI_CURRENCY_REQUIRES_SEPARATE_SCOPES": (
            "Multiple currencies: separate analyses required"
        ),
        "optimization.reason.DATASET_NOT_VERSIONED": "Dataset is not versioned",
        "optimization.reason.STRATEGY_VERSION_UNAVAILABLE": "Strategy version unavailable",
        "optimization.reason.PARAMETER_VERSION_UNAVAILABLE": "Parameter version unavailable",
        "optimization.reason.OUT_OF_SAMPLE_REPLAY_NOT_RUN": "Out-of-sample replay not run",
        "optimization.reason.EXTERNAL_AI_NOT_AUTHORIZED": "External AI transfer not authorized",
        "macro.ai_safety": (
            "Sources, freshness, consent and cost must be attested before any AI call."
        ),
        "macro.news_unavailable": "No attested news provider is configured.",
        "macro.calendar_unavailable": (
            "Calendar unavailable: configure TRADING_ECONOMICS_API_KEY, then explicitly "
            "approve the potentially billed test in settings. No event is invented."
        ),
        "macro.context_unavailable": "Global context UNKNOWN — no invented data.",
        "macro.ai_unavailable": "No AI snapshot. This page makes no external call.",
        "macro.ai_model": "OpenAI model",
        "macro.ai_tokens": "Maximum output",
        "macro.ai_consent": "I authorize this single potentially billed OpenAI call.",
        "macro.ai_consent_detail": (
            "Up to 5 selected articles will be sent with excerpts, sources and dates; no IG "
            "account, ticket, order or position."
        ),
        "macro.ai_run": "Run advisory AI analysis",
        "macro.ai_run_tooltip": (
            "Single OpenAI call after consent. The result changes no parameter and creates "
            "no order."
        ),
        "macro.ai_payload_preview": (
            "Preview before consent: {count} source(s), about {input_tokens} input tokens, "
            "up to {tokens} output tokens, estimated OpenAI cost ${cost:.6f}, and up to "
            "{extract_credits} Tavily Extract credit(s). No sensitive IG data."
        ),
        "macro.ai_evidence_used": "Excerpts actually used by the latest analysis",
        "macro.ai_evidence_selected": "Excerpts selected for the next analysis",
        "macro.ai_open_source": "Open selected source",
        "macro.ai_excerpt": "Excerpt used",
        "macro.ai_excerpt_unavailable": "Content unavailable — metadata only",
        "macro.ai_result_not_run": (
            "No AI analysis has been run for this selection yet. The result will appear "
            "here after explicit consent."
        ),
        "macro.ai_source_breakdown_empty": "No source is ready for AI yet.",
        "macro.ai_source_breakdown": (
            "Candidate sources for the next call: up to {total} headline(s) — Tavily "
            "{tavily}, official sources {official}, GDELT {gdelt}."
        ),
        "macro.ai_outdated_for_collection": (
            "This analysis predates the latest collection: run it explicitly again to include "
            "the new Tavily/GDELT data."
        ),
        "macro.ai_key_missing": (
            "OPENAI_API_KEY is missing. Configure the key in Settings > API & Data Providers."
        ),
        "macro.ai_news_required": (
            "Refresh eligible official sources first so the analysis has cited evidence."
        ),
        "macro.ai_ready_to_run": (
            "Analysis ready. Review the payload, choose the model and check consent."
        ),
        "macro.ai_running": "Advisory OpenAI analysis in progress…",
        "macro.ai_ready": "Advisory result · {model} · {timestamp}",
        "macro.ai_result": (
            "Summary: {summary}\n\nBias: {bias}\nEvent risk: {risk}\n"
            "Uncalibrated internal confidence: {confidence}\nFlags: {flags}\n"
            "Cited evidence: {sources}\nValid until: {validity}\n\n"
            "No parameter or order was created or changed."
        ),
        "macro.ai_provider_official": "Official source",
        "macro.ai_source_citation": "• {provider} — {headline} ({source})",
        "macro.ai_busy": "A Macro/AI collection or analysis is already running.",
        "macro.ai_invalid_request": "Invalid AI model or output limit.",
        "macro.ai_failed": "OpenAI analysis failed without exposing sensitive details.",
        "macro.ai_failed_retry": (
            "The request failed before producing a usable result. Check the connection and "
            "key, then consent again to retry. No order was created or modified."
        ),
        "macro.ai_persistence_failed": (
            "The AI result is available, but local archival failed."
        ),
        "macro.ai_attempt_unavailable": (
            "AI attempt completed without a compliant result · {timestamp} · safe diagnostic: "
            "{reasons}."
        ),
        "macro.ai_unavailable_result": (
            "Decision: WAIT\nBias: UNKNOWN\nEvent risk: UNKNOWN\nSafe diagnostic: {reasons}\n\n"
            "The provider response was missing, incomplete, or did not satisfy the contract. "
            "A low output limit may truncate a structured response; 1000 tokens is the "
            "recommended value.\n\nNo setting or order was created or modified."
        ),
        "macro.ai_invalid_result": "The AI response does not match the expected contract.",
        "macro.news_refresh": "Refresh market analysis",
        "macro.news_refresh_tooltip": (
            "Bounded Fed/ECB, GDELT and Tavily Basic collection when configured; quota checked."
        ),
        "macro.news_refreshing": "Refreshing market metadata…",
        "macro.news_ready": (
            "{count} item(s) from {providers} provider(s) · collected {timestamp}. "
            "No market sentiment or order signal is inferred."
        ),
        "macro.news_failed": "News coverage unavailable: {reasons}",
        "macro.intelligence.events": "Normalized, deduplicated events",
        "macro.intelligence.sources": "Collected source metadata",
        "macro.intelligence.tavily_highlights": "What Tavily just added",
        "macro.intelligence.tavily_highlights_count": (
            "What Tavily just added — {count} recent result(s)"
        ),
        "macro.intelligence.no_tavily_item": (
            "No Tavily result in this collection. Check activation and refresh."
        ),
        "macro.intelligence.time_unknown": "time not provided",
        "macro.intelligence.show_raw": "Show technical metadata",
        "macro.intelligence.hide_raw": "Hide technical metadata",
        "macro.intelligence.not_collected": "No collection has run yet.",
        "macro.intelligence.contribution": (
            "Visible contribution — Tavily: {tavily} item(s) · official sources: {official} · "
            "GDELT: {gdelt}. Headlines are evidence to review, not trading advice."
        ),
        "macro.intelligence.gdelt_limited": "GDELT · TEMPORARILY RATE LIMITED (HTTP 429)",
        "macro.intelligence.gdelt_network": "GDELT · UNREACHABLE (NETWORK)",
        "macro.intelligence.gdelt_http_error": "GDELT · HTTP SERVICE ERROR",
        "macro.intelligence.gdelt_empty": "GDELT · NO RECENT RESULT",
        "macro.intelligence.gdelt_disabled": "GDELT · DISABLED",
        "macro.intelligence.tavily_empty": "Tavily · NO RECENT RESULT",
        "macro.intelligence.tavily_network": "Tavily · UNREACHABLE (NETWORK)",
        "macro.intelligence.tavily_quota": "Tavily · QUOTA EXHAUSTED",
        "macro.intelligence.tavily_http_error": "Tavily · HTTP SERVICE ERROR",
        "macro.intelligence.tavily_provider_error": "Tavily · UNUSABLE RESPONSE",
        "macro.intelligence.tavily_disabled": "Tavily · NOT CONFIGURED",
        "macro.intelligence.verification": "Verification",
        "macro.intelligence.quota": (
            "Tavily {used}/{limit} · today {today} · remaining {remaining}"
        ),
        "macro.intelligence.freshness": "Freshness · {status}",
        "macro.calendar_explanation": (
            "Tavily and GDELT search published news; they do not provide a structured future "
            "economic calendar. No future event is inferred from their headlines. A dedicated "
            "calendar connector is still required."
        ),
        "macro.context_observed": (
            "Observed factual coverage. No bullish or bearish bias is invented."
        ),
        "macro.context_coverage": (
            "{total} headline(s) across {providers} provider(s) · freshness {freshness}. The "
            "table shows covered themes; market direction stays UNKNOWN until an explicitly "
            "requested analysis."
        ),
        "macro.context.category": "Observed theme",
        "macro.context.items": "Headline count",
        "macro.news.published": "Published",
        "macro.news.source": "Source",
        "macro.news.headline": "Headline",
        "macro.news.category": "Category",
        "macro.news.importance": "Importance",
        "catalogue.busy": "A catalogue search is already running.",
        "catalogue.not_connected": "Connect the read-only DEMO account first.",
        "catalogue.invalid_query": "Search text must contain 3 to 100 characters.",
        "catalogue.context_changed": "Result ignored: the account context changed.",
        "catalogue.cache_invalid": "The local IG inventory is unreadable and was ignored.",
        "stream.start": "Follow selection live",
        "stream.stop": "Stop live feed",
        "stream.not_connected": "Connect a read-only IG account first.",
        "stream.chart_group_degraded": (
            "IG rejected the grouped chart feed; retrying each market separately."
        ),
        "stream.chart_market_unavailable": (
            "Some reference charts are not authorized for this IG account; product quotes "
            "remain active."
        ),
        "stream.price_group_degraded": (
            "IG rejected this quote batch; retrying each market separately."
        ),
        "stream.price_market_unavailable": (
            "One visible product has no stream on this IG account; the other quotes remain active."
        ),
        "stream.product_unknown": "Selection is not in the current catalogue.",
        "stream.unavailable": "The IG account does not expose a streaming endpoint.",
        "stream.state.disconnected": "Live feed stopped — select a product.",
        "stream.state.connecting": "Connecting the feed for {epic}…",
        "stream.state.connected": "Feed connected for {epic}; subscribing…",
        "stream.state.subscribing": "Subscription limited to {epic}…",
        "stream.state.subscribed_waiting_first_tick": (
            "{epic} subscribed — waiting for the first quote."
        ),
        "stream.state.live": "{epic} live — Bid/Offer/Change updated by IG.",
        "stream.state.reconnecting": "Reconnecting the {epic} feed…",
        "stream.state.stale": "The {epic} feed is stalled or stale.",
        "stream.state.failed": "The {epic} feed is unavailable.",
        "stream.state.unknown": "Feed state for {epic}: unknown.",
        "stream.coverage": (
            "IG feed: {subscribed}/39 quote(s), including {priority} permanent priority "
            "market(s), + account · {total} filtered row(s) · state {state}."
        ),
        "stream.short.disconnected": "disconnected",
        "stream.short.connecting": "connecting",
        "stream.short.connected": "connected",
        "stream.short.subscribing": "subscribing",
        "stream.short.subscribed_waiting_first_tick": "waiting for quote",
        "stream.short.live": "live",
        "stream.short.reconnecting": "reconnecting",
        "stream.short.stale": "stale",
        "stream.short.failed": "unavailable",
        "catalogue.column.name": "Market",
        "catalogue.column.live": "●",
        "catalogue.live.header_tooltip": "Quote freshness",
        "catalogue.live.updated": "Quote updated by the current IG stream.",
        "catalogue.live.not_updated": "Quote not updated by the current IG stream.",
        "catalogue.column.epic": "EPIC",
        "catalogue.column.type": "Product",
        "catalogue.column.direction": "Direction",
        "catalogue.column.asset": "Asset class",
        "catalogue.column.bid": "Bid",
        "catalogue.column.offer": "Offer",
        "catalogue.column.change": "Change",
        "catalogue.column.source": "Source",
        "catalogue.column.status": "Status",
        "macro.title": "Market context",
        "macro.empty": "Context unavailable — no data invented",
        "macro.ribbon.news_ready": (
            "Coverage available · {news} item(s) / {providers} provider(s) · "
            "AI analysis unavailable"
        ),
        "macro.ribbon.news_tooltip": (
            "Latest attested collection: {collected}\n"
            "AI status: {reasons}\n"
            "Advisory context only; no execution is triggered."
        ),
        "macro.ribbon.ai_ready": (
            "Bias {bias} · risk {risk} · confidence {confidence} · "
            "{news} item(s) / {providers} provider(s)"
        ),
        "macro.ribbon.ai_tooltip": (
            "Summary: {summary}\nValid until: {validity}\nFlags: {flags}\n"
            "Advisory context only; no execution is triggered."
        ),
        "page.empty.title": "GUI V2 foundation",
        "page.empty.body": (
            "This page is waiting for an attested projection from the single runtime."
        ),
        "page.empty.no_network": "Opening this page does not trigger any network call.",
        "settings.language": "Language",
        "ig_profiles.provider_notice": (
            "IG DEMO and IG LIVE each have a profile in Windows Credential Manager. "
            "For other providers, the credential store takes precedence over environment variables."
        ),
        "ig_profiles.identifier": "API username",
        "ig_profiles.password": "Password",
        "ig_profiles.api_key": "API key",
        "ig_profiles.show": "Show",
        "ig_profiles.hide": "Hide",
        "ig_profiles.save": "Save / replace",
        "ig_profiles.delete": "Delete",
        "ig_profiles.test": "Test read-only connection",
        "ig_profiles.configured": "Profile configured in Windows Credential Manager",
        "ig_profiles.missing": "Profile not configured",
        "ig_profiles.saved": "Saved · leave blank to keep",
        "ig_profiles.test_status": "Last test: {status} · Last success: {date}",
        "ig_profiles.untested": "Not tested",
        "ig_profiles.testing": "In progress…",
        "ig_profiles.success": "Succeeded",
        "ig_profiles.failed": "IG connection or account read failed",
        "ig_profiles.confirm_delete": "Delete the saved credentials for the IG {profile} profile?",
        "ig_profiles.required": "Enter this profile’s username, password and API key.",
        "ig_profiles.store_error": "Windows Credential Manager could not process this profile.",
        "ig_profiles.disconnect_first": "Disconnect from IG and wait for the current operation.",
        "ig_profiles.save_before_test": "Save the changes before running the test.",
        "ig_profiles.config_error": "Local settings could not be saved.",
        "ig_profiles.wait_before_close": "Wait for the IG test to finish before closing TradingIG.",
        "settings.theme": "Theme",
        "tab.overview": "Overview",
        "tab.performance": "Performance",
        "tab.simulation_monitoring": "Simulation monitoring",
        "tab.dashboard_ig_demo": "IG {ig_environment}",
        "monitor.proposals": "Logged proposals",
        "monitor.positions": "Linked simulated positions",
        "monitor.transitions": "Proposal history (UTC)",
        "monitor.filter.state": "State",
        "monitor.filter.product": "Instrument",
        "monitor.filter.strategy": "Strategy",
        "monitor.filter.period": "Period",
        "monitor.status.all": "All states",
        "monitor.status.watching": "To monitor",
        "monitor.status.executed": "Executed",
        "monitor.status.refused": "Refused or failed",
        "monitor.status.withdrawn": "Discarded before opening",
        "monitor.status.previous_review": "Previous preparations",
        "monitor.status.expired": "Expired",
        "monitor.all_products": "All",
        "monitor.all_strategies": "All",
        "monitor.period.all": "Loaded history",
        "monitor.period.today": "Today (UTC)",
        "monitor.period.7d": "Last 7 days (UTC)",
        "monitor.column.product": "Instrument",
        "monitor.column.strategy": "Strategy",
        "monitor.column.state": "State",
        "monitor.column.reason": "Reason",
        "monitor.column.updated_utc": "Updated (UTC)",
        "monitor.column.valid_utc": "Valid until (UTC)",
        "monitor.column.direction": "Side",
        "monitor.column.quantity": "Size",
        "monitor.column.entry": "Entry",
        "monitor.column.mark": "Mark / exit",
        "monitor.column.protection": "Stop / target",
        "monitor.column.pnl": "Simulated net PnL",
        "monitor.state.detected": "Detected",
        "monitor.state.watching": "Watching",
        "monitor.state.previous_review": "Previous preparation",
        "monitor.state.qualified": "Qualified",
        "monitor.state.blocked": "Blocked by risk",
        "monitor.state.rejected": "Refused",
        "monitor.state.cancelled": "Cancelled",
        "monitor.state.approved": "Confirmed",
        "monitor.state.submitted": "Submitted to simulator",
        "monitor.state.executed": "Executed",
        "monitor.state.failed": "Simulation failed",
        "monitor.state.expired": "Expired",
        "monitor.state.closed": "Closed",
        "monitor.reason.account_unconfirmed": "Account unconfirmed",
        "monitor.reason.account_inactive": "Account inactive",
        "monitor.reason.fx_incomplete": "Currency conversion unavailable",
        "monitor.reason.exposure_incomplete": "Exposure incomplete",
        "monitor.reason.invalid_equity": "Equity unavailable",
        "monitor.reason.loss_estimate_unknown": "Estimated loss unavailable",
        "monitor.reason.daily_loss_limit": "Daily loss limit reached",
        "monitor.reason.per_trade_limit": "Per-trade risk limit reached",
        "monitor.reason.reward_risk_below_minimum": "Reward-to-risk ratio below the minimum",
        "monitor.reason.ko_loss_limit": "Knock-out loss limit reached",
        "monitor.reason.global_exposure_limit": "Global position limit reached",
        "monitor.reason.underlying_exposure_limit": "Instrument position limit reached",
        "monitor.reason.duplicate_intent": "Submission already recorded",
        "monitor.reason.stale_price": "Stale price",
        "monitor.reason.market_closed": "Market closed",
        "monitor.reason.product_unsupported": "Product unsupported",
        "monitor.reason.local_simulation_proposal_detected": "Proposal detected",
        "monitor.reason.risk_inputs_attested": "Risk inputs verified",
        "monitor.reason.risk_rejected": "Risk check refused",
        "monitor.reason.local_simulation_confirmed": "Simulation confirmed",
        "monitor.reason.local_paper_broker_submission": "Ticket sent to simulator",
        "monitor.reason.local_simulation_fill_confirmed": "Simulated entry confirmed",
        "monitor.reason.local_simulation_position_closed": "Simulated exit confirmed",
        "monitor.reason.scanner_ticket_withdrawn": "Ticket discarded by the operator",
        "monitor.reason.scanner_ticket_expired": "Signal expired before submission",
        "monitor.other_reason": "See reason details",
        "monitor.direction.buy": "Buy",
        "monitor.direction.sell": "Sell",
        "monitor.direction.wait": "Wait",
        "monitor.manual_strategy": "Manual",
        "monitor.unavailable": "Simulation journal unavailable.",
        "monitor.empty": "Local simulation · No proposals logged for this account.",
        "monitor.summary": (
            "Local simulation · Showing {count}/{total} loaded proposals. "
            "Detected today (UTC) {today} · Qualified {qualified} · "
            "Blocked {blocked} · To monitor {waiting}. "
            "Linked positions without a logged exit {open}."
        ),
        "monitor.detail": "{product} · {strategy} · Detected {detected} · Valid until {expiry}",
        "monitor.previous_review.summary": (
            "Local simulation · {count} previous preparation(s) shown."
        ),
        "monitor.previous_review.detail": "{product} · {strategy} · Ticket prepared {detected} UTC",
        "monitor.previous_review.resume": (
            "To resume, prepare a ticket from a fresh signal in Watchlist → Technical analysis. "
            "Opening requires manual confirmation."
        ),
        "monitor.reference": "Proposal {proposal}",
        "monitor.scanner_origin": "Source signal {signal}",
        "monitor.review.signals": "Initial signal {initial} · Confirmed signal {final}",
        "monitor.review.unsubmitted_signals": (
            "Initial signal {initial} · Last reviewed signal {final}"
        ),
        "monitor.review.unsubmitted_heading": "Reviews of the unsubmitted ticket",
        "monitor.review.heading": "Checks before submission",
        "monitor.review.lifecycle": "Proposal lifecycle",
        "monitor.review.signal_changed": "Signal direction or strategy changed",
        "monitor.review.ticket_unavailable": "Scanner ticket unavailable",
        "monitor.review.quote_unavailable": "Product quote unavailable",
        "monitor.review.validation_blocked": "Ticket checks did not pass",
        "monitor.review.price_check_required": "Price check pending",
        "monitor.review.checks_passed": "Preparation checks passed",
        "monitor.review.unknown_reason": "Reason details unavailable",
        "monitor.close.summary": "Simulated close {position} · {reason} · Simulated net PnL {pnl}",
        "monitor.close.prices": "    Initial quantity {quantity} · Entry {entry} · Exit {exit}",
        "monitor.close.reason.manual": "Manual close",
        "monitor.close.reason.stop": "Stop reached",
        "monitor.close.reason.target": "Target reached",
        "monitor.close.reason.knockout": "Knock-out level reached",
        "monitor.risk_amounts": "    Estimated loss {loss} · Budget {budget}",
        "monitor.risk_capacity": (
            "    Positions at review {used}/{limit} · Market {market_used}/{market_limit}"
        ),
        "monitor.position_reference": "    Position {position}",
        "monitor.no_selection": "Select a proposal or a linked position.",
        "monitor.column.market": "Market",
        "monitor.column.signal": "Technical signal",
        "monitor.column.technical": "Tech. score",
        "monitor.column.deadline_utc": "Deadline (UTC)",
        "monitor.column.ticket_decided_utc": "Decision (UTC)",
        "monitor.tickets.heading": "Prepared simulation tickets",
        "monitor.tickets.empty": "No Scanner ticket prepared in this session.",
        "monitor.tickets.open": "View ticket",
        "monitor.tickets.open_tooltip": "Open the ticket in the Watchlist",
        "monitor.tickets.state.waiting": "Waiting",
        "monitor.tickets.state.blocked": "Blocked",
        "monitor.tickets.state.ready": "Ready to confirm",
        "monitor.tickets.reevaluated": "Reevaluated automatically",
        "monitor.tickets.calendar_hold": "Calendar waiting window",
        "monitor.tickets.resume": "Resume {time}",
        "monitor.tickets.valid": "Expires {time}",
        "monitor.tickets.short_time": "%m/%d %H:%M",
        "monitor.tickets.history_name": "Ticket decisions",
        "monitor.tickets.history": "Ticket decisions · {epic}",
        "monitor.scanner.heading": "Scanner signals · before submission",
        "monitor.scanner.empty": "Waiting for Scanner data.",
        "monitor.scanner.stage_summary": "{market} · {reason}\n{stage}",
        "monitor.scanner.stage.candidate": (
            "In Watchlist → Technical analysis, double-click the signal to prepare the ticket. "
            "The ticket checks the product, price and risk."
        ),
        "monitor.scanner.stage.watch": "Signal to monitor. Proposal on hold.",
        "monitor.scanner.stage.not_qualified": "Filtered out at the Scanner stage.",
        "monitor.scanner.stage.waiting": "Analysis required before preparing a proposal.",
        "monitor.scanner.context.hold_short": "Context · Calendar hold",
        "monitor.scanner.context.wait_short": "Context · Wait",
        "monitor.scanner.context.aligned_short": "Context · News supports the signal",
        "monitor.scanner.context.calendar": "Calendar · {direction}",
        "monitor.scanner.context.result": (
            "Technical · {technical} | Advisory · After filters · {direction}"
        ),
        "monitor.scanner.context.news": "News (market watch rules · 6 h) · {score}",
        "monitor.scanner.context.contribution": (
            "Contribution · {title} · {source} · {count:+d} pts"
        ),
        "monitor.scanner.context.news_unknown": "Unknown score",
        "monitor.scanner.context.reason.calendar_coverage_unknown": "Incomplete calendar",
        "monitor.scanner.context.reason.await_fresh_signal": (
            "Waiting for a fresh signal after the event"
        ),
        "monitor.scanner.context.reason.news_contradictory": "Conflicting news",
        "monitor.scanner.context.reason.news_evidence_unknown": "Insufficient news evidence",
        "monitor.scanner.context.reason.news_neutral": "Neutral news",
        "monitor.scanner.context.reason.news_confirms_technical": "News supports the signal",
        "monitor.scanner.context.reason.news_opposes_technical": "News opposes the signal",
        "watchlist.scanner_proposal.hint": "Double-click the signal to prepare the proposal.",
        "watchlist.scanner_proposal.unavailable": "This signal is unavailable for a proposal.",
        "watchlist.scanner_proposal.quote": "Wait for a usable quote for this product.",
        "watchlist.scanner_proposal.calendar_hold": "Calendar wait until {until}.",
        "watchlist.scanner_proposal.event_hold": "{title} · Wait until {until}.",
        "watchlist.scanner_proposal.post_announcement_quote": (
            "Waiting for a quote received after the wait window."
        ),
        "watchlist.scanner_proposal.scanner_levels_unavailable": (
            "The new signal lacks a usable entry zone, stop and target."
        ),
        "monitor.scanner.stage.candidate_wait": (
            "In Watchlist → Technical analysis, double-click the signal to follow its reassessment "
            "in the ticket."
        ),
        "watchlist.scanner_proposal.scanner_fresh_signal_required": (
            "Waiting for a valid signal from a new closed candle."
        ),
        "watchlist.scanner_proposal.scanner_signal_changed": (
            "The signal direction or strategy changed. Select the signal again."
        ),
        "monitor.scanner.state.disconnected": "Disconnected",
        "monitor.scanner.state.feed_unavailable": "Feed unavailable",
        "monitor.scanner.state.paused": "Paused",
        "monitor.scanner.state.warming_up": "Warming up",
        "monitor.scanner.state.evaluating": "Waiting",
        "monitor.scanner.state.unavailable": "Unavailable",
        "monitor.scanner.state.expired": "Expired",
        "monitor.scanner.state.conflict": "Conflicting",
        "monitor.scanner.state.restricted": "Filtered out",
        "monitor.scanner.state.wait": "Waiting",
        "monitor.scanner.state.watch": "Watch",
        "monitor.scanner.state.candidate": "Review",
        "monitor.scanner.candidate.buy": "Review buy",
        "monitor.scanner.candidate.sell": "Review sell",
        "monitor.scanner.watch.buy": "Watch buy",
        "monitor.scanner.watch.sell": "Watch sell",
        "monitor.scanner.reason.disconnected": "Waiting to connect to IG",
        "monitor.scanner.reason.feed_unavailable": "Waiting for the IG price feed",
        "monitor.scanner.reason.paused": "Scanner analysis is paused",
        "monitor.scanner.reason.warming_up": "Closed candles {observed}/{required}",
        "monitor.scanner.reason.evaluating": "Waiting for the Scanner evaluation",
        "monitor.scanner.reason.unavailable": "Technical evaluation unavailable",
        "monitor.scanner.reason.data_stale": "Technical data is stale",
        "monitor.scanner.reason.data_discontinuous": "Candles are missing from the series",
        "monitor.scanner.reason.missing_market_risk": "Market risk unavailable",
        "monitor.scanner.reason.expired": "The validity window has ended",
        "monitor.scanner.reason.conflict": "Strategies indicate opposite directions",
        "monitor.scanner.reason.restricted": "Scanner criteria incomplete or unmet",
        "monitor.scanner.reason.wait": "No confirmed directional signal",
        "monitor.scanner.reason.watch": "Ranking below the opportunity threshold",
        "monitor.scanner.reason.candidate": "Scanner criteria met",
        "monitor.scanner.reason.breakout_confirmed": "Breakout confirmed",
        "monitor.scanner.reason.breakout_too_extended": "Price too far past the breakout",
        "monitor.scanner.reason.event_price_and_context_confirmed": "Price response confirmed",
        "monitor.scanner.reason.no_confirmed_breakout": "No confirmed breakout",
        "monitor.scanner.reason.no_pullback_zone": "No pullback into the expected zone",
        "monitor.scanner.reason.pullback_confirmed": "Pullback confirmed",
        "monitor.scanner.reason.technical_consensus_divergent": "Strategies diverge",
        "monitor.scanner.reason.trend_confirmed": "Trend confirmed",
        "monitor.scanner.reason.trend_not_aligned": "Trend indicators disagree",
        "monitor.scanner.reason.missing_context": "Market context unavailable",
        "monitor.scanner.reason.missing_evidence": "Decision evidence incomplete",
        "monitor.scanner.reason.component_veto": "A criterion rules out the signal",
        "monitor.scanner.reason.below_watch_threshold": "Ranking below the watch threshold",
        "monitor.scanner.reason.execution_cost_input_missing": "Execution costs unavailable",
        "monitor.scanner.reason.cfd_identity_unverified": (
            "IG contract identity unverified"),
        "monitor.scanner.reason.cfd_currency_unverified": (
            "Contract or account currency unverified"),
        "monitor.scanner.reason.cfd_price_unit_unverified": (
            "Price unit unverified"),
        "monitor.scanner.reason.cfd_product_unsupported": (
            "Unsupported CFD type, unit or expiry"),
        "monitor.scanner.reason.cfd_details_invalid": (
            "Incomplete or inconsistent IG details"),
        "monitor.scanner.reason.cfd_terms_unverified": (
            "IG terms unverified"),
        "monitor.scanner.reason.cfd_point_value_missing": (
            "Missing point value"),
        "monitor.scanner.reason.cfd_fx_pair_unverified": (
            "FX pair unverified"),
        "monitor.scanner.reason.cfd_fx_rate_only": (
            "Rate received, conversion needs a verified contract"),
        "monitor.scanner.reason.cfd_fx_not_requested": (
            "FX pair not requested"),
        "monitor.scanner.reason.cfd_fx_pair_not_found": (
            "FX pair not found"),
        "monitor.scanner.reason.cfd_fx_quote_stale": (
            "Stale FX quote"),
        "monitor.scanner.reason.cfd_fx_incompatible": (
            "Incompatible FX pair or quote"),
        "monitor.scanner.reason.cfd_reference_not_followed": (
            "Analysis reference outside followed contracts"),
        "monitor.scanner.reason.cfd_commission_dated": (
            "Verify commission for this expiry"),
        "monitor.scanner.reason.cfd_commission_currencies": (
            "No verified fee for IG type CURRENCIES"),
        "monitor.scanner.reason.cfd_fx_quote_missing": (
            "FX quote not received"),
        "monitor.scanner.reason.cfd_spread_missing": (
            "Contract spread unavailable"),
        "monitor.scanner.reason.cfd_commission_unverified": (
            "Commission unverified"),
        "monitor.scanner.evaluated": "Last evaluated {time} UTC",
        "monitor.scanner.detail": "{strategy} · Product {instrument} · Valid until {expiry} UTC",
        "monitor.scanner.levels": "Zone {low} to {high} · Invalidation {stop} · Target {target}",
        "tab.ai_improvement": "AI / Improvement",
        "tab.opportunities": "Opportunities",
        "tab.long": "Long / Bullish",
        "tab.short": "Short / Bearish",
        "tab.watch": "Watch",
        "tab.catalog": "IG Catalog",
        "tab.chart": "Chart",
        "tab.technical": "Technical analysis",
        "tab.ai_analysis": "AI analysis",
        "tab.trade_plan": "Trade plan",
        "tab.market_history": "Market history",
        "tab.open_positions": "Open positions",
        "tab.pending": "Pending",
        "tab.order_history": "Order history",
        "tab.paper": "Local simulation",
        "tab.alerts": "Alerts",
        "tab.trade_journal": "Trade journal",
        "tab.pnl": "PnL",
        "tab.statistics": "Statistics",
        "tab.ai_optimization": "AI optimization",
        "tab.strategy_lab": "Strategy Lab",
        "lab.field.source": "Data",
        "lab.field.strategy": "Strategy",
        "lab.field.profile": "Parameters",
        "lab.field.environment": "Original account",
        "lab.field.market": "Market",
        "lab.field.basis": "Source price",
        "lab.field.start": "Start UTC",
        "lab.field.end": "End UTC",
        "lab.field.second": "Second market",
        "lab.field.third": "Third market",
        "lab.field.currency": "Currency",
        "lab.field.equity": "Simulated capital",
        "lab.field.cash_point": "Amount per point",
        "lab.field.spread": "Spread in points",
        "lab.field.fee": "Fee per side",
        "lab.field.slippage": "Slippage in points",
        "lab.field.mode": "Analysis mode",
        "lab.mode.point_in_time": "Point-in-time replay",
        "lab.mode.ex_post": "Full-period exploration",
        "lab.source.fixture": "Synthetic Spot Gold example",
        "lab.source.archive": "Local M1 archives",
        "lab.source.archive_windows": "M1 archives · Independent windows",
        "lab.status.windowed_period": "Select at most {days} UTC days and {limit} candles.",
        "lab.status.archive_windows": "Independent windows · Capital resets for each test.",
        "lab.run_windows": (
            "{tested}/{total} windows tested · {closures} attested closures "
            "· {other} other interruptions"
        ),
        "lab.window.archive": "Archive {number} · {fold}",
        "lab.archive.coverage": "Archive coverage",
        "lab.archive.details": "Analysis details",
        "lab.audit.heading": "Declined proposals in the Scanner journal",
        "lab.audit.summary": "Declined proposals found · {count}",
        "lab.audit.unmeasurable": "Financial outcome unavailable · Incomplete ticket terms.",
        "lab.audit.limited": "Review limited to the account’s 400 most recent proposals.",
        "lab.audit.row": "{at} · {state} · {reasons}",
        "lab.archive.window_detail": "Window {number} · {start} to {end} · {candles} M1 · {state}",
        "lab.archive.tested": "Tested",
        "lab.archive.too_short": "Insufficient sample",
        "lab.archive.break_detail": "{kind} · {start} to {end}",
        "lab.archive.break.expected_closure": "Attested market closure",
        "lab.archive.break.unknown_gap": "Unclassified interruption",
        "lab.archive.break.provider_interruption": "Provider interruption",
        "lab.archive.break.missing_candle": "Missing data",
        "lab.archive.break.rights_unavailable": "Data rights unavailable",
        "lab.archive.forced_closes": "Simulated exits at the end of the window · {count}",
        "lab.status.dataset.WINDOW_LIMIT_EXCEEDED": "Too many windows. Shorten the interval.",
        "lab.regime.summary": "{market} · News context at decision time · {detail}",
        "lab.regime.group": "{context} {decisions} dec. / {closed} closed / {pnl}",
        "lab.regime.event_hold": "Event hold",
        "lab.regime.contradictory": "Contradictory",
        "lab.regime.bullish": "Bullish",
        "lab.regime.bearish": "Bearish",
        "lab.regime.neutral": "Neutral",
        "lab.regime.unknown": "Unknown",
        "lab.regime.references": (
            "Filtered signals with a measurable technical-only result · {measurable}/{total}"
        ),
        "lab.source.capacity_fixture": "Position caps · synthetic example",
        "lab.source.capacity_archive": "Position caps · local archives",
        "lab.strategy.trend_follow": "Trend following",
        "lab.strategy.breakout": "Breakout",
        "lab.strategy.pullback": "Pullback",
        "lab.profile.standard": "Standard",
        "lab.profile.prudent": "Conservative",
        "lab.profile.reactif": "Responsive",
        "lab.profile.comparison": "Compare all three profiles",
        "lab.market.US_TECH_100": "US Tech 100",
        "lab.market.FRANCE_40": "France 40",
        "lab.market.GERMANY_40": "Germany 40",
        "lab.market.SPOT_GOLD": "Spot Gold",
        "lab.market.US_CRUDE": "US Crude Oil",
        "lab.no_third": "None",
        "lab.walk_forward": "Rolling test windows",
        "lab.run": "Run replay",
        "lab.cancel": "Stop",
        "lab.export": "Export post-mortem CSV",
        "lab.ai": "Optional AI analysis",
        "lab.csv_filter": "CSV files (*.csv)",
        "lab.saved_results": "Saved experiments · {count} result(s)",
        "lab.variant.technical_only": "Technical only",
        "lab.variant.calendar_guarded": "Technical and calendar",
        "lab.variant.calendar_and_news": "Technical, calendar and news",
        "lab.column.profile": "Profile",
        "lab.column.variant": "Filter",
        "lab.column.window": "Window",
        "lab.column.sample": "Decisions",
        "lab.column.entries": "Entries",
        "lab.column.closed": "Closed",
        "lab.column.pnl": "Simulated net PnL",
        "lab.column.drawdown": "Max drawdown",
        "lab.column.max": "Cap",
        "lab.column.markets": "Markets",
        "lab.window.full": "Exploration",
        "lab.window.test": "Test {fold}",
        "lab.run_coverage": (
            "Verified coverage · {candles} candles · Received from {first} to {last}"
        ),
        "lab.run_partitions": (
            "{windows} test window(s) · {train} training, {validation} validation "
            "and {test} test candles per window"
        ),
        "lab.sample_detail": (
            "{window} · {start} to {end} · {interval} · Version {version} "
            "· Fingerprint {dataset}\n"
            "Wait {waits} · Risk refusals {refused} · Unfilled {unfilled} "
            "· Calendar covered {calendar}/{sample} · Directional news {news}/{sample}\n"
            "Calendar holds {holds} · Contradictory news {contradictory}"
        ),
        "lab.capacity_detail": "Cap {cap} · Peak {peak} position(s) · Peak open risk {risk}",
        "lab.metrics_detail": (
            "Winning trades {win}% · Expectancy {expectancy} R · Profit factor {factor} "
            "· Uncertain trades {uncertain}"
        ),
        "lab.metrics_empty": "No simulated exits in this window.",
        "lab.reason.levels": "Stop or target breached at the open",
        "lab.reason.sample_end": "End of sample",
        "lab.reason.entry_zone": "Price outside the entry zone",
        "lab.reason.open_position": "Position already open",
        "lab.reason.exit_unknown": "Previous exit still unknown",
        "lab.reason.signal_expired": "Signal expired before the open",
        "lab.reason.technical_wait": "Insufficient technical setup",
        "lab.reason.price_gap": "Missing price before entry",
        "lab.status.idle": "Choose the data and run the offline comparison.",
        "lab.status.running": "Qualifying the data and preparing the replay…",
        "lab.status.progress": "Replay in progress · {current}/{total}",
        "lab.status.cancelled": "Replay stopped.",
        "lab.status.synthetic": "Synthetic data · Simulation results.",
        "lab.status.synthetic_exploration": "Synthetic data · Exploratory hypothesis.",
        "lab.status.exploration": "Full-period exploration · Hypothesis to be tested.",
        "lab.status.archive_done": "Local archives · Results still under validation.",
        "lab.status.capacity_synthetic": "Synthetic data · Same capital and costs for each cap.",
        "lab.status.capacity_done": "Aligned archives · Comparison with shared capital and costs.",
        "lab.status.prefilled": (
            "Date range copied from the archive index. The replay verifies continuity."
        ),
        "lab.status.account": "No original account configured for this environment.",
        "lab.status.account_changed": "Account selection changed. Result cleared.",
        "lab.status.distinct": "Select distinct portfolio markets.",
        "lab.status.period": "Enter an increasing UTC period of at most {limit} minutes.",
        "lab.status.currency": "Enter a three-letter currency code.",
        "lab.status.run": "Replay unavailable for the selected data or parameters.",
        "lab.status.dataset.EMPTY_DATASET": "No archived candles for the exact selection.",
        "lab.status.dataset.DATASET_LIMIT_EXCEEDED": (
            "The selection exceeds the supported candle limit."
        ),
        "lab.status.dataset.INSUFFICIENT_WARMUP": "Insufficient candles for this strategy.",
        "lab.status.dataset.DATASET_GAP": "The selected period contains a price feed gap.",
        "lab.status.dataset.gap_interval": (
            "First interval without attested candles · From {first} to {last} (excluded)."
        ),
        "lab.status.dataset.INVALID_RECEIPT": "Candle receipt chronology is incomplete.",
        "lab.status.export_exists": "The file already exists. Choose a new name.",
        "lab.status.export_failed": "The selected CSV file could not be written.",
        "lab.status.export_done": "Post-mortem CSV saved.",
        "lab.status.ai_unavailable": "AI preview unavailable for this result.",
        "tab.news": "News",
        "tab.calendar": "Calendar",
        "tab.global_context": "Global context",
        "tab.ai_snapshots": "AI analyses",
        "tab.service_health": "Service health",
        "tab.data_quality": "Data quality",
        "tab.strategy_research": "Strategy Lab",
        "tab.flows_quotas": "Streams / quotas",
        "tab.incidents": "Incidents",
        "tab.openai_activity": "AI requests",
        "tab.logs": "Logs",
        "tab.connections": "Connections and APIs",
        "tab.scanner_costs": "Scanner fees",
        "settings.scanner_costs.explanation": (
            "Estimated fees in the product currency, per unit and per side "
            "(opening or closing). The Scanner assesses the spread separately. "
            "Leave the field blank if the fee is unknown. Enter 0 if no additional fee applies."
            " Without a saved fee, the DEMO France 40 EUR CFD uses the standard IG France fee "
            "and the spread from its live quote."
        ),
        "settings.scanner_costs.cash_or_dfb": "CFD / DFB (excluding shares)",
        "settings.scanner_costs.barrier": "Barriers",
        "settings.scanner_costs.option": "Options",
        "settings.scanner_costs.unknown": "Unknown product type",
        "settings.scanner_costs.placeholder": "Unknown",
        "settings.scanner_costs.save": "Save fees",
        "settings.scanner_costs.saved": "Scanner fees saved.",
        "settings.scanner_costs.invalid": "Enter a nonnegative amount or leave the field blank.",
        "settings.scanner_costs.save_failed": "Could not save fees.",
        "tab.automation": "Automation",
        "settings.automation.account": "Orders for the connected IG account",
        "settings.automation.connect_account": (
            "Connect the DEMO or LIVE account in the top bar to configure its orders."
        ),
        "settings.automation.mode": "Order placement",
        "settings.automation.mode.read_only": "Read only",
        "settings.automation.mode.manual": "Manual confirmation",
        "settings.automation.mode.automatic": "Automatic",
        "settings.automation.limit": "Exposure limit",
        "settings.automation.limit.positions": "Maximum trade count",
        "settings.automation.limit.amount": "Maximum committed amount",
        "settings.automation.positions": "Positions and working orders",
        "settings.automation.amount": "Maximum gross notional ({currency})",
        "settings.automation.exposure_hint": (
            "The manual ticket remains available in automatic mode. "
            "Open positions and working orders use this limit. "
            "Gross CFD notional measures market exposure separately from margin."
        ),
        "settings.automation.strategies": "Strategies approved for automatic orders",
        "settings.automation.data": "Market watch and AI · shared by DEMO and LIVE",
        "settings.automation.data_hint": (
            "Keys in Connections and APIs. Manual requests may incur OpenAI charges "
            "even when the automatic limit is zero."
        ),
        "settings.automation.public_watch": "Start public market watch on launch",
        "settings.automation.tavily": "Authorize automatic Tavily searches",
        "settings.automation.x": "Authorize automatic X searches",
        "settings.automation.ai_daily_limit": "Automatic OpenAI requests per UTC day",
        "settings.automation.priority_hours": "Plan slots (UTC hours)",
        "settings.automation.priority_hint": (
            "Automatic plans · Each hour reserves two requests. Up to one cycle per slot, "
            "until the next slot or midnight UTC. Leave blank for the usual schedule with "
            "one priority comparison. Manual requests are outside this limit."
        ),
        "settings.automation.invalid_priority_hours": (
            "Enter increasing hours from 0 to 23 separated by commas. "
            "Allow two requests per slot or leave the field blank."
        ),
        "workspace.market_plans": "Market plans",
        "settings.automation.market_plans_enabled": "Show advisory market plans",
        "settings.automation.market_plans_automatic": (
            "Refresh market plans automatically with OpenAI"
        ),
        "settings.automation.market_plans_model": "Market plans OpenAI model",
        "settings.automation.web_timeout": "Web search timeout",
        "settings.automation.estimates": "Plans · estimated costs for CFD simulation",
        "settings.automation.estimates_hint": (
            "Slippage in points per side. Round-trip financing per contract in CFD currency. "
            "Leave both fields empty when costs are unknown."
        ),
        "settings.automation.slippage": "Slippage",
        "settings.automation.financing": "Financing",
        "settings.automation.invalid_estimates": (
            "Enter two nonnegative cost estimates for each market or leave both blank."
        ),
        "settings.automation.synthesis_timeout": "Synthesis timeout",
        "settings.automation.invalid_timeouts": "Both timeouts must total at most 180 s.",
        "settings.automation.unsaved": "Unsaved changes.",
        "settings.automation.plans_disabled": "Saved plans setting · Display and analysis off.",
        "settings.automation.plans_manual": "Saved plans setting · On demand.",
        "settings.automation.plans_insufficient_limit": (
            "Saved plans setting · Automatic refresh paused. Daily limit of {limit} request(s). "
            "A full cycle requires {required}. Manual analysis available."
        ),
        "settings.automation.plans_automatic": (
            "Saved plans setting · Automatic refresh. Daily limit of {limit} requests "
            "shared with market watch, in UTC."
        ),
        "settings.automation.market_plans_invalid_model": "Enter the OpenAI model name.",
        "settings.automation.ai_daily_scope": "All accounts share this limit.",
        "settings.automation.disabled": "Disabled",
        "settings.automation.save": "Save preferences",
        "settings.automation.saved": "Preferences saved on this computer.",
        "settings.automation.save_failed": "Could not save preferences.",
        "settings.automation.invalid_amount": "Enter a positive amount with up to two decimals.",
        "settings.automation.currency_required": "The limit requires the account currency.",
        "settings.automation.strategy_required": "Select a strategy for automatic orders.",
        "tab.markets": "Markets",
        "tab.strategies": "Strategies",
        "tab.risk": "Risk",
        "tab.ai": "AI",
        "tab.notifications": "Notifications",
        "tab.interface": "Interface",
        "tab.advanced": "Advanced",
        "strategy_lab_ai.title": "Replay AI summary",
        "strategy_lab_ai.source": (
            "Source · Aggregate statistics from the comparison selected in Strategy Lab."
        ),
        "strategy_lab_ai.payload": "Exact JSON request body",
        "strategy_lab_ai.context_unknown": (
            "Incomplete context · Wait when historical evidence is missing."
        ),
        "strategy_lab_ai.budget": (
            "Model {model} · {size} bytes · ≈ {input_tokens} input tokens · "
            "up to {output_tokens} output tokens · {estimate}"
        ),
        "strategy_lab_ai.cost": "≈ {cost} US cent(s) at the local indicative rate",
        "strategy_lab_ai.cost_unknown": "Cost depends on model pricing",
        "strategy_lab_ai.consent": "Send one request to api.openai.com?",
        "strategy_lab_ai.yes": "Yes, analyze",
        "strategy_lab_ai.no": "No",
        "strategy_lab_ai.close": "Close",
        "strategy_lab_ai.running": "Generating summary…",
        "strategy_lab_ai.consultative": "Advisory replay summary",
        "strategy_lab_ai.hypotheses": "Hypotheses to test",
        "strategy_lab_ai.limitations": "Comparison limitations",
        "workspace.title": "Dashboard",
        "workspace.read_only": "Read only",
        "workspace.manual": "Manual confirmation",
        "workspace.automatic": "Automatic",
        "workspace.tendency": "Global trend",
        "workspace.upcoming": "Next event",
        "workspace.coverage": "Monitoring and coverage",
        "workspace.unknown": "Unavailable",
        "workspace.followed": "Watchlist",
        "workspace.followed_empty": "Add a market to follow its price and scores.",
        "workspace.add_market": "Add a market",
        "workspace.pause": "Pause new orders",
        "workspace.opportunities": "Opportunities",
        "workspace.ledger": "Orders & trades",
        "workspace.all_markets": "All analysed markets",
        "workspace.review": "Review selected orders",
        "workspace.counts": "{total} proposal(s) · {ready} ready",
        "workspace.opportunity_empty": "No proposals for this filter.",
        "workspace.scanner.no_proposal": "No trade proposal at the moment.",
        "workspace.scanner.title": "Scanner market status",
        "workspace.scanner.signal_buy": "Buy signal detected",
        "workspace.scanner.signal_sell": "Sell signal detected",
        "workspace.scanner.ranking": "Ranking {score}/100",
        "workspace.scanner.ranking_threshold": "Ranking {score}/100 · threshold {threshold}/100",
        "workspace.scanner.cost_share": "Estimated execution cost {ratio}% of gross gain",
        "workspace.scanner.event_hold": "{event} · openings on hold until {time}",
        "workspace.scanner.event_date_only": "{event} · {date} · official time unavailable",
        "workspace.scanner.event_scheduled": "{event} · {time}",
        "workspace.news.neutral_short": "0/100 · neutral",
        "workspace.news.neutral_covered": "Current news coverage, no directional signal",
        "workspace.scanner.read_only": "Analysis also runs in read-only mode.",
        "workspace.scanner.market_closed": "IG reported the market closed at {time}",
        "workspace.scanner.last_closed": "Last IG status at {time} · closed",
        "workspace.scanner.await_quote": "Waiting for a reference quote",
        "workspace.scanner.reference_missing": "Reference market missing from the loaded catalogue",
        "workspace.scanner.quote_stale": "Stale reference quote",
        "workspace.scanner.quote_unverified": "Quote time could not be verified",
        "workspace.scanner.quote_delayed": "Delayed reference quote",
        "workspace.scanner.quote_at": "Last quote at {time}",
        "workspace.scanner.reference_reception_stale": "Reference chart awaiting an update",
        "workspace.scanner.reference_reception_unverified": "Reference chart reception unverified",
        "workspace.scanner.reference_reception_delayed": "Delayed reference chart",
        "workspace.scanner.reference_received_at": "Last chart update received at {time}",
        "workspace.scanner.candle_count": "{observed}/{required} closed M1 candles",
        "workspace.scanner.candles_ready": (
            "History ready ({observed}/{required} closed M1 candles)"
        ),
        "workspace.scanner.candles_missing": "{missing} still needed",
        "workspace.scanner.warming_up": "Warming up",
        "workspace.open": "Open positions",
        "workspace.pending": "Working orders at IG",
        "workspace.closed": "Closed trades",
        "workspace.missed": "Missed opportunities",
        "workspace.reconcile": "IG submissions",
        "workspace.open_empty": "No open positions to show.",
        "workspace.pending_empty": "No pending orders to show.",
        "workspace.closed_empty": "No closed trades to show.",
        "workspace.missed_empty": "No missed opportunities to show.",
        "workspace.reconcile_empty": "No submissions from proposals to show.",
        "workspace.close_detail": "Close details",
        "workspace.market_detail": "Open analysis",
        "workspace.adjust_stop": "Edit stop",
        "workspace.close_position": "Close position",
        "workspace.instrument": "Market / contract",
        "workspace.quote": "Quote",
        "workspace.technical": "Technical",
        "workspace.news": "News",
        "workspace.reason": "Reason",
        "workspace.side": "Side",
        "workspace.buy": "Buy",
        "workspace.sell": "Sell",
        "workspace.quantity": "Quantity",
        "workspace.stop_limit": "Stop / limit",
        "workspace.risk": "Risk (estimated loss)",
        "workspace.gain": "Estimated gain",
        "workspace.notes": "Tech. / news / AI",
        "workspace.status": "Status / reason",
        "workspace.entry": "Entry",
        "workspace.pnl": "PnL",
        "workspace.time": "Last updated",
        "workspace.state.candidate": "For review",
        "workspace.state.waiting": "Waiting",
        "workspace.state.ready": "Ready",
        "workspace.state.blocked": "Blocked",
        "workspace.state.open": "Open",
        "workspace.state.closed": "Closed",
        "workspace.state.reconcile": "To reconcile",
        "workspace.state.sent": "Submission confirmed by IG",
        "workspace.state.rejected": "Rejected by IG",
        "workspace.state.missed": "Missed",
        "workspace.workflow.amount_cap": "Maximum committed amount reached",
        "workspace.workflow.await_fresh_signal": "Waiting for a fresh signal after the event",
        "workspace.workflow.demo_qualification": "Qualify the first Scanner submission in DEMO",
        "workspace.workflow.expired": "The proposal expired",
        "workspace.workflow.exposure_unresolved": "An order is still awaiting reconciliation",
        "workspace.workflow.history_unavailable": "IG history unavailable",
        "workspace.workflow.ledger_unavailable": "IG account order book unavailable",
        "workspace.workflow.outside_entry": "Quote outside the signal entry range",
        "workspace.workflow.position_cap": "Maximum open positions and pending orders reached",
        "manual_demo.error.product_unsupported": "Contract lacks IG execution qualification",
        "workspace.workflow.product_unsupported": "Contract lacks IG execution qualification",
        "workspace.workflow.product_not_followed": "Contract is outside the watchlist",
        "manual_demo.error.costs_unavailable": "Contract fees are missing",
        "workspace.workflow.costs_unavailable": "Contract fees are missing",
        "manual_demo.error.cfd_currency": "Point value is unverified in account currency",
        "workspace.workflow.cfd_currency": "Point value is unverified in account currency",
        "manual_demo.error.cfd_price_unit": "Contract price scale is unverified",
        "workspace.workflow.cfd_price_unit": "Contract price scale is unverified",
        "workspace.workflow.proposal_changed": "The proposal changed and needs to be reviewed",
        "workspace.workflow.quote_changed": "The quote and order terms need to be evaluated again",
        "workspace.workflow.read_only": "Account in read-only mode",
        "workspace.workflow.strategy_unapproved": "Strategy has no automatic execution permission",
        "workspace.workflow.suspended": "New orders suspended",
        "workspace.workflow.unknown": "Status details unavailable",
        "workspace.anonymous_submission": "An order is being verified",
        "workspace.hold_until": "Review after {time}",
        "workspace.idea_detail": (
            "Strategy · {strategy}\nSignal at {signal}\nValid until {deadline}"
        ),
        "workspace.pilot_market": "France 40 EUR CFD",
        "workspace.estimated_open": "Estimated gross unrealised PnL at the fresh IG quote.",
        "workspace.open_mark_unavailable": "Position valuation unavailable.",
        "workspace.verified_closed": "IG reported result · Exit {level}",
        "workspace.related_proposal": "Linked Scanner proposal · {reference}",
        "workspace.ledger_unavailable": "Awaiting the IG order book.",
        "workspace.realized_unavailable": "IG realised result unavailable.",
        "workspace.realized_stats": (
            "IG realised over 30 days · {count} closure(s) · {wins} gain(s) · "
            "{losses} loss(es) · {flats} flat"
        ),
        "workspace.realized_truncated": "Partial history",
        "strategy_lab_ai.key_unavailable": "The enabled OpenAI key is unavailable.",
        "strategy_lab_ai.failed": "The OpenAI summary is unavailable for this request.",
    },
}

SUPPORTED_LOCALES = tuple(CATALOGS)
