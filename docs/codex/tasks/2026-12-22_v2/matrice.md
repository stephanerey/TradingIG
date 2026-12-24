# Conservation avant la bascule

|Fonction V1|Emplacement V2|Traitement|Preuve attendue|
|---|---|---|---|
|Comptes, catalogue, favoris, streaming, REST, accès, préférences|En-tête, espace et paramètres|Conserver les clés et services, inhiber toute autorisation héritée|Tests bureau, comptes et reconnexion|
|Graphiques et outils|Espace de travail|Conserver dessin, périodes et historique|Tests graphique et navigation|
|Scanner autonome, seuils et variantes|Rejeux et journaux historiques|Retirer le pouvoir d'ouverture M1|Tests de décision et de prix limite|
|Avis, plans et ticket assisté|Plan de séance et indicateurs|Unifier le chemin vers l'ordre|Recette France 40|
|Ordres manuels et différés, modification et annulation|Ticket, ordres différés|Préserver les gestes explicites, soumettre les augmentations au risque|Tests manuels et différés|
|Positions externes et locales, protections et sorties|Positions|Conserver lecture, valorisation et commandes de réduction|Tests des positions et rapprochements|
|Résultats, alertes, exports, stratégies et simulations|Historique, alertes, simulations, santé|Conserver les outils existants, ajouter la comparaison|Tests historiques et santé|
|Diagnostics, journaux de session et traces|Diagnostics et historique|Conserver les anciens formats sans réarmement|Tests de migration et de journalisation|

## Résultats après intégration · construction 20261222.1

Les tests désignés ci-dessous ont réussi dans la suite complète hors ligne. Les noms courts renvoient à des fichiers Python sous `tests`. Les résultats décrivent les cas exercés sur jeux d'essai et les composants conservés. Une ligne verte ne certifie ni un contrat réel ni la parité d'un compte utilisateur connecté.

|Fonction V1 ou exigence|Où la retrouver|Conservation ou remplacement|Tests représentatifs|Résultat constaté hors ligne|
|---|---|---|---|---|
|Connexion et droits|En-tête et Paramètres|Accès, identités et permissions conservés, autorité d'ouverture volatile|`test_gui_v2_connection_controller`, `test_trading_preferences`, `test_v2_desk`|Observation au départ et à la reconnexion, une position conservée.|
|Flux, favoris et graphiques|Marchés, graphique, Indicateurs|Catalogue et flux réutilisés, niveaux du plan sélectionné|`test_gui_v2_catalogue`, `test_gui_v2_selected_market_stream`, `test_v2_analysis`|Cinq marchés, flux sans IA, rupture explicite et identité du contrat conservée.|
|Avis, actualités et calendrier|Indicateurs, Actualités, Diagnostics|Une réponse structurée remplace les avis concurrents|`test_v2_analysis_contract`, `test_v2_analysis`, `test_gui_v2_openai_activity`|Avis Nasdaq antérieur daté, rejet isolé puis expiration à 4/5. Les références manquantes ne donnent aucun droit.|
|Ancien déclencheur du Scanner|Marchés → Plan et ticket, historiques V1|Voie M1 retirée des ouvertures V2, relecture conservée|`test_v2_delivery.test_replay_dec22_short_and_m1`, `test_session_path`|BID 8 262,50 sous le minimum de 8 267,60, aucune vente. La géométrie 6,545 < 4 + 4 échoue.|
|Surveillance et alertes|Marchés, Journal|Plan versionné, clôtures et prix successifs|`test_v2_delivery`, `test_v2_desk`|Cassure, retest, invalidation, interruption et doublon contrôlés. Un tick de confirmation seul ne transmet rien.|
|Saisie, aperçu, modification, validation|Plan et ticket, ticket manuel|Contrôle financier commun, origine et confirmation manuelles|`test_manual_demo_panel`, `test_v2_delivery.test_manual_plan_is_local_and_requires_confirmation`, `test_v2_risk_native`|Aucune ouverture manuelle avant accord. Une révision obsolète perd son autorisation.|
|Ordres différés natifs|Ordres différés|Suivi, modification et annulation natifs sous contrôle|`test_manual_demo_working_orders`, `test_v2_risk_native`|Exécution pendant annulation rapprochée une fois. Le risque en transit reste réservé.|
|Contrôles du portefeuille|Risque, Paramètres|Profil versionné et limitations plus strictes|`test_v2_risk`, `test_v2_delivery.test_guard`|Bornes financières, concurrence, révision, compte, taux de change, suspension, pertes et changements de période vérifiés.|
|Gestion de position, PnL et sorties|Positions, Historique et Santé|Suivi V1 conservé, journal par tentative et sortie|`test_positions_price_flow`, `test_gui_v2_positions_badge`, `test_v2_delivery.test_history_through_rest_and_restart`|Deux sorties de 0,50, une position soldée à +30,00 € après relecture.|
|Incident de transport|Journal, Positions et Diagnostics|Rapprochement avant toute nouvelle émission|`test_v2_delivery.test_uncertain`, `test_v2_risk_native`|Une réponse perdue ne vaut pas rejet. Aucun deuxième envoi au redémarrage.|
|Simulations, stratégies, historiques et outils|Simulations, Historique et Santé|Anciens lecteurs et outils conservés, double simulation indépendante|`test_gui_v2_strategy_lab`, `test_simulation_monitoring_panel`, `test_v2_benchmark`, `test_v2_health`|Fenêtres 20/50/100, frais, veto, indisponibilité, correction, sorties ambiguës et quatre états de santé exercés.|
|Données, anciens journaux et préférences|Bases V1 et index de lecture V2|Stockage séparé, aucun réarmement|`test_v2_recovery`|Copie WAL, deux migrations, restauration et détection d'altération sur base synthétique.|
|Lancement et consultation|Bureau Windows V2|Barre de titre, navigation, réglages et contrôleurs réels|`test_gui_v2_trading_workspace_shell.test_real_v2_bootstrap_constructs_compact_workspace_offline`, `test_daily_desktop`, `test_v2_desk`|Démarrage hors écran, cinq onglets visités trois fois, aucun envoi supplémentaire.|

## Limites de couverture

Les fonctionnalités de fourniture distante, les tarifs individuels, le comportement d'un ordre exécuté en marché et les règles de chaque produit demandent des preuves propres au courtier. Les commandes historiques de gestion ont été conservées. Les exportations, raccourcis et personnalisations ne font pas tous l'objet d'une comparaison manuelle écran par écran. La restauration n'a pas été appliquée au profil de l'utilisateur. La disponibilité d'un sous-jacent dans Indicateurs n'atteste pas que son produit est pris en charge par l'adaptateur d'exécution.

[Rapport de livraison](livraison.md) · [Extraits des sorties de recette](preuves.txt)
