TRADINGIG — INSTRUCTION CODEX / PHASE R11
Strategy Lab opérationnel, analyses post-mortem et dashboard de supervision
Date de cadrage : 14 novembre 2026
Dépôt : https://github.com/stephanerey/TradingIG
Branche de travail connue : docs/gui-v2-prd
Commit R10 vérifié : 9abbd8ed80bec39868964ce913d4a0172932757a

## OBJECTIF
Continuer le développement sans attendre la réouverture des marchés IG. R10 a livré les fondations du stockage M1 SQLite, du journal de recherche, des propositions et transitions, de la simulation Paper, des ordres conditionnels, du replay future-blind, du contexte Macro/IA historisé et des expériences Strategy Lab. Ces fondations sont implémentées mais pas encore validées en longue session Windows/IG. La phase R11 doit les rendre réellement exploitables pour la recherche quantitative, l'analyse post-mortem et la supervision, tout en préservant les validations R10 à effectuer sur marché ouvert.

L'objectif produit final est simple : l'utilisateur doit surtout pouvoir surveiller un dashboard montrant (1) les trades proposés et leur justification, y compris ceux refusés ou manqués, et (2) les positions réellement ouvertes / effectivement exécutées, avec leur état et leurs résultats. Les données historiques doivent permettre de rejouer des marchés entiers, même sans trade passé, et de tester des stratégies alternatives, ainsi que les effets des règles de risque.

## CONTRAINTES NON NÉGOCIABLES
- Aucun ordre réel IG. LIVE REST/Streaming : lecture seule. AUTO et toute mutation de compte broker restent désactivés. Les parcours d'exécution sont exclusivement Paper / Simulation locale.
- Pas de fournisseur d'historique payant, pas de backfill IG obligatoire, pas de nouveaux appels IA facturés sans consentement explicite.
- SQLite local demeure le moteur principal ; réutiliser SQLiteStore, repositories, schéma et migrations additives R10. Ne pas installer PostgreSQL/MySQL ni multiplier les DB sans nécessité démontrée.
- Ne pas modifier en silence les seuils des stratégies, le RiskEngine, les garde-fous d'ordre, les bindings EPIC ni les règles de collecte M1 validées par le code. Tout correctif de bug doit être isolé et testé.
- Respecter strictement la provenance et le temps de disponibilité des données : aucune fuite future (« look-ahead »), aucune fabrication de bougie, de quote, de contexte IA, de fill ou de gain.
- Séparer : trading IG réel observé en lecture seule, opérations Paper réellement simulées, opportunités hypothétiques contrefactuelles et découvertes ex-post. Aucun mélange de PnL ni de statuts.
- Éviter toute conclusion de rentabilité fondée sur un jeu synthétique, une capture isolée ou un échantillon insuffisant.
- Préserver la réactivité Qt (QThread/workers, signaux/slots), la compatibilité Windows/Python 3.12, PyQt5/PyQtGraph, le français/anglais et les données de travail existantes.
- Pas de secrets, identifiants de compte, bases brutes, logs confidentiels ou corps d'articles tiers dans GitHub ou Rooms. Partage via exports anonymisés explicitement approuvés.

## ÉTAPE R11-00 — AUDIT ET BASELINE (OBLIGATOIRE)
1. Reprendre la méthode SR 4.1, AGENTS.md et les documents PRD existants ; ne pas créer une architecture parallèle.
2. Inspecter le HEAD local, le diff non commité et les commits en avance sur le checkpoint 9abbd8e. Ne jamais écraser des modifications locales.
3. Examiner les modules R10 :
   - services/research_experiment_service.py, replay_* et strategy research,
   - services/research_read_model_service.py, research_projection_service.py,
   - services/proposal_lifecycle_service.py, paper_session.py, pending_order_engine.py,
   - services/historical_context_recorder.py, historical_context_replay_service.py,
   - persistence/sqlite_store.py et repositories.py,
   - ui/pages/dashboard_page.py, history_page.py, diagnostics_page.py,
   - docs/codex/tasks/2026-11-14_r10-reliability-history/{completion_matrix,verification}.md.
4. Établir une matrice « déjà présent / incomplet / absent » pour chaque exigence R11, avant de coder. Réutiliser les DTO et les interfaces R10 existants.
5. Baseline tests : pytest ciblé et régression. Sur Windows, conserver isolée la suite PyQt/Lightstreamer qui présente des soucis COM de teardown. Ruff, compileall, git diff --check.
6. R10 demeure « implemented_pending_grouped_validation » ; ne pas déclarer R10 validé sans essai de marché ouvert.

## R11-01 — STRATEGY LAB UTILISABLE HORS LIGNE (P0)
Construire un parcours de bout en bout, entièrement local, permettant de sélectionner :
- un dataset SQLite/version/empreinte, une période UTC, un instrument/EPIC/source de prix, un environnement et un timeframe ;
- une stratégie EXISTANTE : BREAKOUT, PULLBACK, TREND_FOLLOW (EVENT_DRIVEN uniquement si preuves historiques réellement disponibles) ;
- ses paramètres explicitement versionnés, un mode de gestion Paper, les hypothèses de coûts, le régime/filtre ;
- le mode EX_POST_DISCOVERY ou POINT_IN_TIME_REPLAY, avec libellés sans ambiguïté.

Le moteur doit :
1. Lire par plages bornées les bougies clôturées et vérifiées, sans charger toute la base en RAM ; détecter trous et préchauffage ; refuser un dataset incohérent ou dégradé pour une expérience nécessitant la continuité.
2. Réutiliser le replay R08/R10 et les moteurs de stratégies sans leur permettre de voir les bougies ni publications futures. Les décisions sont prises à une date d'observation reproductible.
3. Simuler le cycle signal -> proposition -> contrôle de risque -> entrée (si données et règles le permettent) -> suivi -> stop/TP/expiration/clôture, avec un état distinct pour chacun. Ne pas interpréter un signal BUY comme un fill acquis.
4. Utiliser BID/ASK, spread, valeur par point, frais, slippage, gaps et devises dans la mesure où ils sont attestés ; si la simulation de barrière (prime/KO) n'est pas suffisamment fondée, la marquer NON SIMULABLE plutôt que fabriquer un prix. Quand stop et objectif sont atteints dans la même bougie sans ordre intrabougie connu, résultat ambigu / hypothèse conservatrice explicitée.
5. Exécuter un petit balayage de paramètres borné et déterministe (grille avec nombre maximal de configurations et budget mémoire/CPU), avec progression, annulation et absence de gel GUI. Ne pas créer de moteur d'optimisation autonome illimité.
6. Assurer une identité déterministe des expériences (dataset/version, période, stratégie/version, paramètres, code revision, fill model, frais, mode). Persister les résultats et les réutiliser sans doublons ; un changement de dataset ou de règles crée une autre expérience.
7. Produire les métriques avec tailles d'échantillon : nombre de signaux, propositions, refus, entrées exécutées, trades clos, taux de réalisation, PnL net simulé, expectancy en R, profit factor, win rate, drawdown, MFE, MAE, temps de détention, coûts et cas ambigus/inexploitables. Ne pas annoncer de métriques si les données ne les justifient pas.
8. Séparer in-sample de OOS/walk-forward chronologiques ; verrouiller les partitions avant recherche de paramètres. Le classement d'un résultat ex-post reste HYPOTHESIS ; OOS_VALIDATED ne peut être revendiqué que si les critères explicites pré-enregistrés sont remplis et que la taille d'échantillon est suffisante. Les « 3 folds positifs » ne constituent pas à eux seuls une preuve de robustesse : afficher incertitudes, sensibilité aux paramètres et multiplication des essais.
9. Exposer une interface Strategy Lab minimale, lisible, dans la GUI V2 : choix dataset/période/stratégie, lancer/arrêter, liste d'expériences, tableau comparatif, détail reproductible, avertissement SYNTHETIC DATA s'il s'agit d'un dataset de test ; CSV/Parquet seulement en export explicite.

ACCEPTATION R11-01 : un dataset de fixture fixé et une configuration fixée donnent deux exécutions strictement identiques (résultats, identités et transitions), sans usage d'information future. Les données absentes n'entraînent pas de performance inventée. Le résultat est visible dans Strategy Lab et exportable.

La passe du 10 décembre relie le replay local au Strategy Lab de la GUI.
La sélection d’archives M1, les trois profils bornés, l’exploration sur la
période, les fenêtres de test glissantes et les résultats comparatifs sont
accessibles depuis l’onglet. La preuve financière hors échantillon repose
sur une campagne ultérieure. [Vérification](../../../codex/tasks/2026-12-10_bloc-r11/verification.md)

La suite étend la fenêtre contiguë à 8 000 bougies M1 pour un marché
et 4 000 par marché pour un portefeuille. Les plages qualifiées et
les fenêtres de test sont affichées. Diagnostics peut préremplir le
formulaire avec le compte, l’EPIC et la base de prix de la série.
[Vérification](../../../codex/tasks/2026-12-10_suite-r11/verification.md)

## R11-02 — POST-MORTEM ET CONTREFACTUEL (P0)
Objectif : analyser les propositions même lorsqu'aucun trade n'a été ouvert et comprendre les opportunités manquées, avec suffisamment de rigueur pour ne pas confondre mouvement favorable a posteriori et trade réellement possible.

1. Corréler par identifiant stable : observation/indicateurs -> signal -> proposition -> décision RiskEngine -> ordre conditionnel -> entrée/fill Paper -> position -> modifications -> clôture -> résultat.
2. Conserver les propositions REFUSED/BLOCKED/EXPIRED/CANCELLED/NOT_FILLED et le motif exact : plafond de positions, risque par trade/jour, contexte macro, source périmée, produit non supporté, spread excessif, hors heures, manque de chandeliers, confirmation non reçue, etc. Les raisons de refus ne doivent pas être déduites après coup.
3. Produire des rapports par instrument, timeframe, stratégie/version, régime et fenêtre temporelle : propositions générées, éligibles, rejetées et réellement exécutées ; motifs fréquents ; erreurs d'entrée, stops précoces, TP, signaux tardifs et signaux non exécutables.
4. Calculer, seulement lorsque les données permettent un replay crédible, l'issue hypothétique d'une proposition refusée : entrée véritablement atteignable, costs/fills, stop/TP et résultat ; afficher « non mesurable » sinon. Cette issue est un CONTREFACTUEL, jamais un gain réel manqué confirmé.
5. Cas prioritaire demandé : « limite X positions simultanées ». Journaliser le plafond, les positions/risques déjà engagés et l'heure de décision. Comparer X=1, X=2, X=3, etc. par un REPLAY DU PORTEFEUILLE CHRONOLOGIQUE ENTIER, en tenant compte des chevauchements, du capital, des réservations, corrélations, coûts et sorties. Ne PAS additionner naïvement les PnL hypothétiques de chaque refus.
6. Comparer la performance des stratégies et du RiskEngine indépendamment (qualité du signal vs exécution possible vs gestion du trade). Mettre en évidence les biais de sélection et les situations où les données ne permettent pas de conclure.
7. Prévoir un rapport post-mortem consultable et exportable sans transmettre des données sensibles IG.

ACCEPTATION R11-02 : scénario synthétique déterministe avec 3 propositions simultanées et limite de 2 positions : le motif de blocage et les transitions sont visibles ; les portefeuilles contrefactuels X=1/2/3 sont recalculés chronologiquement ; absence de double-comptage ou de profit fictif.

Premier lot livré le 9 décembre 2026. Le post-mortem des trois variantes est
consultable en console et exportable en CSV. Le cas de capacité vérifie les
trois plafonds sur des bougies fictives alignées. Les rapports par régime et
la validation multi-marché sur archives demandent une couverture plus longue.
[Vérification du lot](../../../codex/tasks/2026-12-09_replay-postmortem/verification.md)

L’application expose aussi les motifs dans le résultat sélectionné et
compare les plafonds de positions sur deux ou trois archives exactes et
alignées. Les tickets Scanner écartés ou expirés hors temporisation
attestée entrent dans le journal de simulation avec leurs motifs.
[Vérification groupée](../../../codex/tasks/2026-12-10_bloc-r11/verification.md)

## R11-03 — DASHBOARD DE SUPERVISION (P0)
Vision utilisateur à terme : ouvrir TradingIG et surveiller principalement deux fenêtres/panneaux, sans devoir consulter en permanence tous les onglets techniques.

A. PANNEAU « PROPOSITIONS DE TRADES »
Pour chaque opportunité, afficher au minimum :
- horodatage et durée de validité ; instrument ; LONG/SHORT ; stratégie/version/timeframe ;
- état : DETECTED, WATCH, QUALIFIED, WAITING_CONFIRMATION, BLOCKED_BY_RISK, EXPIRED, CANCELLED, PAPER_EXECUTED, NOT_EXECUTABLE (adapter aux enums existants, sans multiplication arbitraire des états) ;
- 2 à 4 indicateurs clés, niveaux envisagés entrée/stop/objectif, risque estimé, état/fraîcheur des données et contexte Macro/IA quand disponible ;
- phrase courte et intelligible : pourquoi proposé, pourquoi refusé, pourquoi en attente ;
- en cas de plafond atteint : « Max positions simultanées 2/2 » et éventuellement exposition courante ;
- lien vers l'historique complet et, s'il existe, l'ordre/position Paper corrélé(e).
Filtres : toutes, à surveiller, exécutées, refusées, expirées ; instrument, stratégie, période. Historiser les transitions, pas seulement le dernier état.

B. PANNEAU « POSITIONS EFFECTIVEMENT PASSÉES »
Afficher les positions Paper ouvertes/fermées, quantité, prix d'entrée et dernier prix, stop/TP, PnL NET SIMULÉ, stratégie, risque et état. Un clic retrouve la proposition d'origine et les transitions. Les positions IG réelles consultées en lecture seule sont identifiées et séparées : ne jamais les assimiler à des fills Paper ni les lier sans preuve explicite.

C. SYNTHÈSE EN TÊTE
Propositions du jour ; qualifiées ; bloquées par risque ; en attente ; positions Paper ouvertes ; PnL Paper réalisé/latent ; santé du marché et qualité/fraîcheur des données. Ne pas utiliser de valeurs factices en exploitation.

D. ERGONOMIE
Utiliser des QAbstractTableModel, des mises à jour incrémentales et des vues compactes, sans ralentir la réception des flux ; FR/EN et DPI 100 %/125 %. Les codes techniques restent accessibles dans un panneau détail, et non en texte brut sur la page principale. Les deux tableaux sont prioritaires ; ne pas réécrire le shell GUI V2.

ACCEPTATION R11-03 : la même proposition est visible successivement comme détectée, refusée au plafond 2/2 ou exécutée Paper, sans doublon ; la position et le motif sont corrélés avec son identifiant. La GUI affiche explicitement SIMULATION et aucun bouton ne soumet d'ordre IG réel.

Premier lot de supervision livré le 9 décembre 2026. **Tableau de bord →
Suivi simulation** expose le cycle de vie des tickets soumis, leurs motifs
et les positions corrélées. La même vue affiche les signaux du Scanner de
la session avant soumission. Le rattachement durable de ces signaux et le
compteur d’exposition exact au moment du refus restent à instrumenter.
[Vérification du lot](../../../codex/tasks/2026-12-09_supervision-proposals/verification.md)
[Vérification du suivi Scanner](../../../codex/tasks/2026-12-09_scanner-supervision/verification.md)

Le 10 décembre 2026, les tickets Scanner préparés ont reçu une vue de
suivi avant soumission. Le détail du brouillon montre ses transitions
horodatées, les motifs et les chiffres attestés par le contrôle de risque,
dont les compteurs d’exposition disponibles. Une soumission après
confirmation manuelle rattache ces étapes à la proposition journalisée.
Les clôtures simulées journalisées ajoutent les prix, le motif et le
résultat net attestés au dossier de la position. La validation en séance
reste à effectuer.
[Vérification de la chronologie](../../../codex/tasks/2026-12-10_ticket-decision-history/verification.md)
[Vérification du journal](../../../codex/tasks/2026-12-10_journal-simulation/verification.md)

Le suivi de simulation s’ouvre en premier. Les compteurs résument
les préparations actives et les positions simulées ouvertes. Les
anciennes observations des tickets sont consultables après relance.
L’action d’ouverture exige une évaluation courante et la confirmation.
[Vérification](../../../codex/tasks/2026-12-10_suite-r11/verification.md)

## R11-04 — POST-MORTEM MACRO/IA CONSULTATIF (P1)
1. Réutiliser les faits structurés et les snapshots Macro/IA historiques R10 : disponibilité réelle à la date, instrument, horizon, modèle et version de prompt, source/provenance, validité et codes d'incertitude.
2. Exposer des expériences sur les MÊMES données, fenêtres, stratégie, hypothèses de fill et coûts : TECHNICAL_ONLY versus MACRO_GUARDED. Conserver les cas où le contexte historique est absent comme UNKNOWN/WAIT ; ne jamais reconstruire a posteriori une opinion IA disponible « à l'époque ».
3. Permettre une analyse post-mortem IA OPTIONNELLE sur statistiques agrégées et faits structurés autorisés. Prévisualiser précisément les données sortantes, les sources, les tokens/budget et recueillir un consentement explicite ; fonctionnement hors ligne sans IA par défaut.
4. L'IA peut suggérer une hypothèse (« un filtre de volatilité aurait réduit les faux signaux »), jamais modifier automatiquement une stratégie ni déclarer son efficacité. La suggestion devient une expérience versionnée, à tester ensuite hors échantillon.
5. Ne pas aspirer les textes intégraux des articles tiers ni transmettre les identifiants de compte, positions privées ou clés.

ACCEPTATION R11-04 : deux comparaisons déterministes, l'une avec contexte contemporain attesté et l'autre sans ; aucun futur dans la première, WAIT explicite dans la seconde. Aucun appel réseau/IA pendant les tests unitaires.

L’analyse IA facultative part du comparatif agrégé dans Strategy Lab.
Le contenu, le modèle et la limite de jetons sont affichés avant
confirmation. Le résultat est présenté sous forme d’hypothèses à vérifier.

## R11-05 — QUALITÉ, DOCUMENTATION ET HANDOFF R10/R11 (P0 POUR CLÔTURE)
1. Ajouter de véritables tests de replay/integration avec plusieurs fixtures déterministes (y compris gaps, stop et TP dans la même M1, session fermée, changement environnement/EPIC, positions simultanées, partiels, redémarrage, provenance Macro/IA, stress config).
2. Vérifier 100 % et 125 % DPI, FR/EN et navigation des tableaux ; smoke UI sans serveur et fixtures locales ; aucun gel Qt pendant une expérience bornée.
3. Conserver le contournement de teardown COM PyQt/Lightstreamer en suite isolée Windows ; ne pas masquer les exceptions inattendues.
4. Vérifier `pytest`, `ruff check src tests`, `compileall`, `git diff --check`, migrations additives et sauvegardes, tests d'isolation de comptes et vérification de non-mutation du broker.
5. Mettre à jour `docs/CURRENT_STATE.md`, le PRD R11, un tableau de couverture et un rapport de vérification : CODE / TEST HORS LIGNE / VALIDATION WINDOWS / VALIDATION IG MARCHÉ OUVERT / VALIDATION FINANCIÈRE. Préserver les étapes R10 non validées.
6. Produire une procédure R10 de reprise des cotations à exécuter en semaine, sans la présenter comme déjà accomplie : recharge M1, continuité, droits DEMO/LIVE, fraîcheur, observation des conditionnels restaurés, PnL Paper, journal long-run et captures Windows.
7. Après revue et tests, commiter les modifications sur une branche claire, sans pousser de DB/logs secrets ou fixtures contenant de vrais comptes. Conserver les résultats de test exacts et nommer les limites.
8. Une publication dans Rooms peut être préparée avec résumé non sensible et liens de commits, mais uniquement après revue/confirmation du partage selon les contrôles Rooms ; ne pas contourner les protections du navigateur.

## ORDRE D'EXÉCUTION / AUTONOMIE CODEX
- Commencer par R11-00, puis R11-01. Ne pas attendre le prochain jour de marché pour implémenter et valider les fonctions hors ligne.
- Après R11-01, poursuivre R11-02 et R11-03 par lots testables, en réutilisant le code existant. R11-04 est conditionnel à la qualité des fondations Macro/IA réellement disponibles ; R11-05 clôture les vérifications.
- Documenter les hypothèses de marché qui restent impossibles à vérifier hors ligne. Ne pas s'arrêter uniquement parce que les marchés sont fermés.
- Ne demander un arbitrage humain que si une décision de sécurité, un coût externe, une migration destructive ou un changement important des spécifications apparaît. Aucune autorisation d'ordre réel n'est donnée.
- À chaque sous-lot : périmètre, décisions, fichiers touchés, tests et résultats, limites, commit, ce que l'utilisateur pourra effectivement vérifier. Ne pas confondre fondation codée avec fonctionnalité opérationnelle validée.

## CRITÈRE GLOBAL DE SUCCÈS
Depuis la GUI V2, en restant hors ligne et en Simulation, je peux sélectionner un historique réellement disponible ou une fixture explicitement synthétique, exécuter une expérience répétable sur une stratégie existante, comparer plusieurs configurations, examiner les propositions non exécutées et leurs causes, simuler l'effet d'une limite de positions simultanées, et visualiser distinctement propositions, décisions et positions Paper dans le Dashboard. Le tout est traçable dans SQLite et sans aucun appel broker de mutation.

NE PAS DÉCLARER « STRATÉGIE RENTABLE » NI « PRÊT POUR LIVE » : ces conclusions exigent ensuite les validations marché ouvert et des données suffisantes hors échantillon.

## Passe finale de recette du 12 décembre 2026

Le parcours **Historique M1 · Fenêtres séparées** emploie des segments
indépendants, réinitialise leur préchauffage et leur capital et expose
fermetures attestées et interruptions inconnues. Les comparaisons
technique, calendrier et actualité détaillent leurs résultats par
fenêtre et par contexte disponible à la date. Le post-mortem relit
les refus Scanner journalisés. Il indique l’absence de mesure si les
paramètres historiques de la proposition sont incomplets.

La recette groupée distingue les preuves hors ligne, l’interface
Windows, le marché ouvert et la validation financière. Le parcours
R11 demeure en simulation. Le pilote LIVE manuel relève de la
[phase R07](R07_ig_demo_and_supervised_gate.md).
[Recette de la dernière passe](../../../codex/tasks/2026-12-12_recette-finale/verification.md)
