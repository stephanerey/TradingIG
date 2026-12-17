# Recette Windows du bureau TradingIG · 17 décembre 2026

**2 086 tests réussis** sous Windows, incluant la suite d’intégration. Le test écarté du premier processus a été exécuté séparément avec le pilote Qt Windows. Sur les onze processus, l’intercepteur a dénombré zéro tentative de connexion réseau externe. Ruff et la vérification Git passent.

Au premier essai à 125 %, Qt a subi une violation d’accès dans la recherche récursive du panneau de marché depuis le test. Le test utilise désormais directement le panneau installé et vérifie son type, son nom, sa fenêtre et sa visibilité. Il y a eu [156 réussites au rejeu du bureau à 125 %](bureau-125.txt) puis, après les changements de réactivité, [70 réussites ciblées à 125 %](reactivite-125.txt). Ces exécutions supplémentaires recouvrent des tests de la suite principale.

**Essais hors ligne avec données fictives.** Les tests connectent l’interface aux services du projet et à des réponses simulées. Les requêtes d’écriture des scénarios s’arrêtent à une passerelle en mémoire. Aucun ordre n’est adressé à IG, aucun accès au compte du client et aucun appel payant aux services IA. L’analyse du journal existant et du plan de requête SQLite est effectuée en lecture seule.

[Résultats de la suite](resultats.txt) · [Observations et limites](findings.md) · [Mesures de réactivité](reactivite.txt)

## Clics, cours et clôtures

| Contrôle | Résultat observé |
|---|---|
| Menu « Sous-graphe » | Avant correction, suppression des lignes à la première mise à jour. Après correction, le survol clavier reste sur ATR pendant 13 rafales et le compteur passe de 22 à 35 M5 clôturées. Entrée valide ATR. MACD est ajouté après fermeture. Échap conserve « Aucun ». Un clic à la souris choisit MACD après une autre rafale. |
| Journal volontairement bloqué | [Le scénario Qt](../../../../tests/unit/test_qt_technical_journal.py) attend sur le fil d’écriture, demande six changements d’écran et vérifie que chacun s’affiche avant de lever le blocage. Temps relevés de 8 à 19 ms sur cette exécution. La fermeture attend les deux lots, avec deux comptes distincts et six événements conservés. Une erreur d’écriture est signalée. |
| Cinq historiques de 10 000 bougies déjà en mémoire | [Le test asynchrone](../../../../tests/unit/test_qt_scan_queue.py) rend la main au bout de 220 ms et fournit le résultat complet en 1 105 ms. [Le calcul synchrone de référence](../../../../tests/unit/test_scanner_chart_batch.py) occupe le fil pendant 1 090 ms pour la rafale complète. Les résultats et les données du Scanner sont identiques. Les historiques sont préchargés. Les écritures de clôtures sont réelles sur SQLite temporaire. |
| Concurrence et changements de session | Le calcul travaille sur les bougies de la minute reçue. Le changement de compte, de connexion ou de génération et la réinitialisation empêchent la publication d’un ancien résultat. [Le journal incrémental](../../../../tests/unit/test_technical_research_incremental.py) est testé avec écritures concurrentes, restauration, doublons et retour arrière après erreur SQL. |
| 605 contrats, 5 valeurs suivies, 100 mises à jour juste avant un clic | Délai d’attente avant traitement de 134 à 139 ms [avant](navigation-avant.txt) et de 92 à 97 ms [après](navigation-apres.txt). Avec traitement du changement et deux passages de boucle Qt, de 99 à 111 ms après correction. Le [rejeu](mesure_navigation.py) mesure aussi le premier accès et les visites suivantes. Le modèle du ticket reçoit la dernière cotation sans attendre le rafraîchissement du tableau. |

Ces temps décrivent des scénarios précis et varient avec la charge. L’ancien gel d’au moins cinq secondes est documenté sur la session initiale. La session connectée n’a pas été relancée pendant les essais. L’hydratation initiale et l’enregistrement des cours peuvent encore peser sur le premier accès, notamment avec un disque saturé.

## Tickets et décisions

| Parcours | Résultat et preuve |
|---|---|
| Favoris en mode Automatique | [Fenêtre de travail](favoris-automatique.png) et [tests du ticket](../../../../tests/unit/test_workspace_order_ticket.py). Les quatre CFD France 40, Or Spot, US Tech 100 et pétrole US ouvrent une préparation manuelle. Le scénario de lecture des favoris va jusqu’à la confirmation en interdisant toute écriture. |
| Marché et ordre différé | [Achat DÉMO](manuel-demo-buy.png), [vente LIVE simulée](manuel-live-sell.png), [différé DÉMO](manuel-demo-pending.png), [différé LIVE simulé](manuel-live-pending.png). Après consentement simulé, la passerelle reçoit une seule demande sur le bon contrat. Un refus, un changement de règles, une perte d’autorisation ou une session durablement occupée produisent zéro envoi. |
| Devise différente | [Or fictif en USD, compte EUR](manuel-demo-fx.png) et [confirmation](confirmation-fx.png). Les chiffres utilisent des hypothèses de test. [Les essais de cotation](../../../../tests/unit/test_workspace_cfd_price_scope.py) couvrent recherche EUR/GBP et GBP/EUR, coexistence avec EUR/USD, échelles et expiration indépendante. La perte du taux après préparation annule l’envoi. |
| Scanner automatique | [Rejeu du Scanner](../../../../tests/unit/test_scanner_exact_cfd.py). Des prix et des bougies fictifs conduisent à un signal, à un ticket, puis à une position confirmée chez le courtier simulé. Les cas incluent achat et vente, favoris historiques et autres CFD. Un second passage ne duplique pas la position. Retirer le favori ou perdre le taux nécessaire bloque l’envoi. Le scénario du pétrole utilise une réponse EIA locale. |
| Exclusions explicites | Les états fermés ou suspendus, l’absence de preuve, les frais inconnus, les plafonds, la lecture seule et les produits sans voie d’exécution vérifiée restent contrôlés. [Barrière simulée](ticket-barriere.png). Les cas DÉMO et LIVE du banc de test ne constituent pas une recette avec IG. |

## Reproduire depuis la racine Windows

Les scripts utilisent le Python du projet, un répertoire temporaire, des comptes fictifs et une interception des connexions réseau externes. Le scénario de navigation est autonome. Les mesures ciblées recouvrent des cas déjà inclus dans la suite complète.

```powershell
$env:PYTHONUTF8 = '1'
$env:QT_SCALE_FACTOR = '1'
.\.venv\Scripts\python.exe scripts\verify_daily_workspace.py --all --out .codex_artifacts\verification-contrats
$env:QT_QPA_PLATFORM = 'windows'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
.\.venv\Scripts\python.exe scripts\verify_daily_workspace.py --worker -s docs\codex\tasks\2026-12-17_contrats\mesure_navigation.py
.\.venv\Scripts\python.exe scripts\verify_daily_workspace.py --worker -s -v tests/unit/test_qt_scan_queue.py tests/unit/test_qt_technical_journal.py tests/unit/test_scanner_chart_batch.py tests/unit/test_technical_research_incremental.py tests/unit/test_gui_v2_catalogue.py::test_watchlist_keeps_indicator_popup_stable_while_bars_arrive
.\.venv\Scripts\ruff.exe check src tests scripts/verify_daily_workspace.py docs/codex/tasks/2026-12-17_contrats/mesure_navigation.py
git diff --check
$env:QT_SCALE_FACTOR = '1.25'
.\.venv\Scripts\python.exe scripts/verify_daily_workspace.py --worker -s -v tests/unit/test_qt_scan_queue.py tests/unit/test_qt_technical_journal.py tests/unit/test_scanner_chart_batch.py tests/unit/test_technical_research_incremental.py tests/unit/test_gui_v2_catalogue.py::test_watchlist_keeps_indicator_popup_stable_while_bars_arrive tests/integration/test_daily_desktop.py::test_ticks_do_not_queue_a_full_favourites_redraw_before_each_navigation tests/unit/test_workspace_order_ticket.py
```

