# Recette des Plans de marché · 17 décembre 2026

[Résultats et limites](findings.md) · [Sorties de tests](results.txt) · [Fichiers concernés](fichiers.md) · [Comparaison hors échantillon](comparaison.md)

## Reproduire sans IG et sans clé OpenAI

Dans PowerShell avec l’environnement de développement déjà installé, exécuter ces deux commandes.

```powershell
Set-Location 'E:\PLDesign\IG_trading'
.\.venv\Scripts\python.exe -X utf8 scripts\verify_market_plans_v2.py
```

Le [lanceur](../../../../scripts/verify_market_plans_v2.py) utilise le moteur Qt Windows, une configuration et des bases temporaires. Il exécute les deux groupes de contrôles, injecte des flux et réponses fictifs dans les scénarios, et interdit les connexions Python externes. La boucle locale reste disponible pour asyncio. Résultat attendu de cette version, **364 réussites, 0 tentative réseau externe interceptée**. Les nouvelles pièces vont dans `.codex_artifacts\plans-v2`. Pour les conserver ailleurs, ajouter `--out` suivi du chemin d’un nouveau dossier. Les identifiants générés et les durées réelles des tests peuvent varier.

### Éléments à vérifier

| Contrôle | Résultat observé | Preuve |
| --- | --- | --- |
| Clic manuel aux plafonds 0, 1, atteint, après réservation récente et en attente de bougies | Origine manuelle conservée, aucun décompte automatique. Aucun envoi en double, y compris au chevauchement avec le planificateur. | [Contrôleur](../../../../tests/unit/test_qt_market_plans_controller.py) · [Budget](../../../../tests/unit/test_market_news_automation.py) |
| Échec Web, nouveau clic immédiat, 65 s puis 20 s simulées | TIMEOUT à 110 s, aucune synthèse après cet échec, cycle suivant complet. Le modèle fictif peut s’abstenir sur les cinq valeurs. | [Trace Qt avec identifiants](cycle.json) · [Scénario](../../../../tests/integration/test_market_plans_cycle.py) |
| Expiration à 180 s, changement de compte, nouveau fait, échec de synthèse | Résultat obsolète écarté. Une reprise compatible reconstruit le dossier. | [Contrôles de reprise](../../../../tests/unit/test_qt_market_plans_controller.py) |
| 401, 403, 429, 5xx, DNS, TLS, déconnexion, JSON et schéma incorrects | Transport et validation distingués. Les traces ne recopient pas les corps d’erreur. | [Transport](../../../../tests/unit/test_openai_market_plans.py) · [Journal](../../../../tests/unit/test_openai_activity.py) |
| Case des Plans, navigation, échec de sauvegarde et réouverture | Brouillon et mode actif visibles. Le réglage enregistré est relu et appliqué, la suspension des ordres est préservée. | [Brouillon](plan-settings-draft.png) · [Après sauvegarde](plan-settings-saved.png) · [Test](../../../../tests/unit/test_market_plan_preferences.py) |
| Tri de la veille inversé, panne d’une source | Huit pistes pertinentes sur 25 événements, cinq marchés représentés. La défaillance reste visible. | [Demande Web sérialisée](sources.json) · [Dossier comparatif](five.json) |
| Cours en retard, refus de souscription, M1 manquante, M5 à reconstruire | Un historique seul ne suffit pas. Le motif, la référence et les conditions du rétablissement apparaissent. | [Continuité](../../../../tests/integration/test_market_plan_continuity.py) · [Flux](../../../../tests/unit/test_gui_v2_selected_market_stream.py) |
| Contrats et signaux issus de la collecte fictive | Cinq scénarios attendent la cotation, puis cinq tickets locaux indépendants, puis cinq refus. Aucun envoi IG. | [Essai intégré](../../../../tests/integration/test_market_plans_five.py) · [Tickets](plans-simulation.png) · [Refus](plans-refus.png) |
| Simulation dans les deux sens, données de coûts absentes, limites de risque | Dix cas chiffrés avec hypothèses, dix refus avec coûts incomplets. Portefeuille déjà exposé et capital insuffisant testés à part. | [Simulation](../../../../tests/unit/test_market_plan_simulation.py) · [Hypothèses](settings-and-simulation.md) |

La [fenêtre de bureau](bureau.png) et les [deux étapes dans Diagnostics](diagnostics.png) viennent de Qt. Le test alimente le contrôleur des Plans et actionne le bouton de la fenêtre. La barre de connexion IG et la liste du Scanner peuvent rester vides dans cette fenêtre isolée. Elles ne constituent pas une preuve de connexion au courtier. Les sources Web et les réponses du fournisseur sont simulées, la sélection, la validation et la qualification sont exécutées par le code de l’application.

## Avant et après

- Avant le lot 1, 158 contrôles ciblés réussissaient déjà. La [sonde fournie avant modification](before.txt) révélait néanmoins l’inversion du biais, une thèse ramenée à 15 minutes, la disparition de la prudence après le FOMC et la priorité accordée au titre administratif de la Banque du Japon sur l’or.
- Après stabilisation du lot 1, 92 contrôles ciblés réussis avant de passer au lot 2.
- [Sonde finale](after.txt) avec le même script. Biais M5 stable, thèse de 60 minutes, prudence maintenue de T−5 à T+14 inclus et levée à T+15 dans le cas isolé. Le titre administratif a une priorité nulle. Le cas d’annonces chevauchantes est contrôlé séparément. La sonde laisse les coûts inconnus bloquants et le contrôle isolé hors pilote en attente. La neutralité DEMO exige une couverture réelle qualifiée.
- Suite finale de **1 789 tests distincts**. Les 1 709 tests unitaires hors écran sont complétés par 50 tests unitaires Qt exécutés sous Windows et 30 tests d’intégration. Le test de navigation exclu de la première passe a été exécuté séparément sous Windows. Les 364 contrôles de recette sont inclus dans le total. [Sorties des quatre passes](results.txt).

La collecte indépendante retrouve 1 789 tests. Le contrôle SR 4.1, le diff Git et Ruff sur le code applicatif, les tests et les trois scripts ajoutés passent. Ruff sur toute la racine relève 484 diagnostics dans 23 scripts hors des fichiers modifiés. Le détail par fichier figure dans [les sorties](results.txt).

Pour refaire les contrôles historiques depuis la racine du dépôt, utiliser les commandes suivantes.

```powershell
.\.venv\Scripts\python.exe -X utf8 "$HOME\Downloads\TradingIG_v1_0_0_reproduction.py"
.\.venv\Scripts\python.exe -X utf8 scripts\replay_france_0824.py
.\.venv\Scripts\python.exe -X utf8 scripts\replay_market_plans.py
```

Le premier script reste dans Téléchargements. Le deuxième ouvre l’archive locale en lecture seule et exige les événements du 17 décembre. L’option `--db` permet d’indiquer une copie de la base. Le dernier reproduit la géométrie du 15 décembre. [Archive du 17 à 08 h 24](france-0824.txt) · [Reconstruction du 15 à 08 h 27](france-0827.json) · [Capture du refus](france-0827.png) · [Incident OpenAI distinct de 08 h 42](incident-0842.json).

## Valider ensuite un cycle réel en DEMO

**Ce contrôle reste à faire par l’utilisateur.** Les appels OpenAI réels peuvent être facturés, même avec un plafond automatique à zéro.

1. Relancer la version locale. Avant de connecter IG DEMO, vérifier que les nouveaux ordres sont désactivés ou suspendus pour ce compte. Garder la suspension pendant tout l’essai. Rester en DEMO.
2. Dans **Paramètres → Connexions et API**, vérifier le service OpenAI. Dans **Automatisation**, afficher les Plans, laisser leur actualisation automatique décochée pour cet essai manuel, enregistrer puis vérifier le mode effectif. Un plafond automatique à zéro convient. Les préférences IA sont communes aux environnements.
3. Dans **Tableau de bord → Plans de marché**, contrôler l’âge des prix, les deux côtés Bid/Ask, les bougies et la couverture. Cliquer une fois sur **Analyser mes marchés maintenant**. Dans **Outils → Diagnostics → Requêtes IA**, vérifier une recherche Web et une synthèse manuelles avec le même identifiant de cycle et deux identifiants de requête différents. Si la recherche échoue, relever le motif et vérifier que la relance est disponible. Ne pas multiplier les appels.
4. Revenir aux cinq fiches. Vérifier la priorité, les faits et sources, la thèse contraire, la zone, le déclencheur, l’invalidation, l’objectif, les échéances et le premier obstacle éventuel. Une abstention expliquée est valide. Pour un ticket simulé, il faut notamment un CFD exact suivi, des coûts justifiés, un prix frais et un déclencheur. [Unités et limites](settings-and-simulation.md).
5. Pour vérifier ensuite le fonctionnement automatique, cocher l’actualisation, prévoir au moins deux unités automatiques disponibles, enregistrer et rouvrir l’application. Vérifier la case, le quota et l’échéance. Cette étape facultative autorise des appels potentiellement facturés. Conserver la suspension des ordres.

Pour évaluer les performances, suivre le [protocole des trois simulations sur les mêmes séances](comparaison.md). La recette logicielle ne mesure pas leur rentabilité.
