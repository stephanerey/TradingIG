# TradingIG · Recette du bureau V2 et de la décision DÉMO

**Résultat du lot local du 18 décembre 2026** — Les deux sens aboutissent à un ticket et à une confirmation fictive sur les quatre favoris lorsque les contrôles sont satisfaits. Le rejeu du créneau de référence produit quatre ouvertures fictives. Les trois sorties mesurables sont perdantes. Ces essais vérifient le fonctionnement de la chaîne. Ils ne démontrent aucune rentabilité.

**2 345 tests réussis**, dont 41 tests d’intégration, sur onze processus isolés. Zéro tentative de réseau externe relevée par le contrôle Python. Les 41 cas normalisés du kit sont un contrôle distinct.

Base de comparaison `docs/gui-v2-prd` à `0e4ce6f1f1c7c9df528b5224b91fc5010c81a4fa`. Modifications locales. Aucun secret, compte activé, réglage personnel modifié, ordre transmis à IG, appel IA payant ou publication pendant les essais. L'instance déjà lancée n'a pas été redémarrée. Le code du nouveau profil prend effet au redémarrage du bureau V2. Une DÉMO déjà en automatique peut alors transmettre de véritables demandes d'ouverture à IG DÉMO. Le profil de décision assistée ne donne aucune autorisation LIVE.

## Lecture rapide du bureau

Sélectionner un favori dans **Espace de travail**. L'onglet **Analyse TradingIG** distingue le signal technique, l'avis GPT, la décision et le ticket. Un chiffre sur 100 mesure la force technique. Le sens est indiqué en toutes lettres. En mode manuel, **Propositions Scanner** présente les tickets à confirmer. Un clic sur l'analyse, le signal ou les indicateurs ne transmet rien. En lecture seule le bureau affiche la décision sans préparer d'ouverture.

| Preuve | Résultat et accès direct |
|---|---|
| Graphique Windows | Sélecteur vide sur [l’ancienne version](graphique/avant.png), puis vente IEN visible en [MID](graphique/mid.png) et niveaux exacts en [BID](graphique/apres.png). [Recette visuelle](graphique/verification.md) |
| Ticket sur le même signal | [Vente à confirmer](graphique/decision.png), puis [retrait sous alerte](graphique/suspension.png). Le compteur passe de 0 à 1 puis à 0 |
| Décision normalisée | [41 états observés](traces/observations.json) conformes à la table fournie, comparés par le contrôleur du kit |
| GPT | [Dossier, tests du transport simulé et des comptes](gpt/README.md). Cinq marchés, 40 sources locales et 24 citations dans le test de charge, 95 090 octets sur 96 000 |
| Courtier | [Chiffrage, révocation, réconciliation et origine](execution/verification.md) |
| Archives | [Détail par contrat, sens, épisode et motif](rejeu/verification.md), [CSV](rejeu/decisions.csv), [résultats JSON](rejeu/summary.json), [paramètres résolus](parametres.json) |
| Vérifications | [Journal des contrôles](controles.txt). Les tests ciblés sont aussi inclus dans la suite générale et ne sont pas additionnés deux fois |

## Rejeu hors ligne

Les heures suivantes sont celles de Paris. Les fenêtres sont indépendantes et la borne de fin est exclue. Le capital fictif est séparé par contrat. Ces hypothèses ne reproduisent pas les interactions entre positions d'un portefeuille partagé.

| 18 décembre | 08 h 19 min 35 s à 09 h 30 | 09 h 30 à 14 h |
|---|---:|---:|
| Lignes directionnelles | 200 | 1 229 |
| Couples contrat-minute | 168 | 975 |
| Lignes candidates selon le classement historique | 0 | 4 |
| Minutes autonomes techniquement | 136 | 892 |
| Minutes candidates après les contrôles initiaux | 136 | 854 |
| Épisodes candidats | 12 | 43 |
| Ouvertures confirmées par le faux courtier | 4 | 19 |
| Sorties mesurables | 3 stops | 8 limites, 7 stops et 1 fin d'observation |
| Issues indéterminées | 1 hors fenêtre | 3 premières minutes partielles |

La référence retrouve les 90 lignes sans note, 101 à surveiller et 9 autres refus. Les ventes Nasdaq de 08 h 46 et 08 h 48 ont chacune un ticket admissible en préparation isolée. Elles prolongent la vente de 08 h 45 en séquence. À 08 h 55, l'achat fictif de 0,20 à 27 180,00 est confirmé avec stop 27 167,70 et limite 27 197,20. Il sort au stop pour −2,31 €. Les deux autres résultats connus du matin sont −2,40 € sur France 40 et −2,35 € sur Nasdaq. Le pétrole rencontre surtout des distances de limite et des rapports nets insuffisants. Sur l'or, le spread du dernier couple M1 diverge parfois de celui de l'évaluation.

Le journal d'origine comporte aussi une ouverture DÉMO sur l'or, confirmée à **10 h 24 min 07 s**, après la première fenêtre et avant ces travaux. Elle appartient à l'ancienne voie. L'écart entre le spread du journal et celui de la bougie empêche d'en reconstituer le prix exact. Les confirmations du faux courtier sont comptées séparément.

Trois analyses de Plans de l'ancien format v3 sont disponibles. L'effet historique des avis v4 reste **non vérifiable**. Les comparaisons prospectives sont enregistrées dans le journal local `demo_decision_v1` avec la même bougie, les deux états, la couverture, les dates, le modèle et l'empreinte de l'avis. Le rejeu ne crée aucun avis a posteriori. Les niveaux de support et de résistance des vingt M1 précédentes servent uniquement à la comparaison descriptive. La plage postérieure est sur la même journée. Plusieurs séances hors réglage restent nécessaires pour étudier une performance.

## Deux parcours reproductibles sur cours synthétiques

Le 8 décembre à 10 h 00 UTC est une horloge d'essai. Le contrat est `IX.D.NASDAQ.IEN.IP`. Les tests construisent les 30 M1 clôturées et la M1 en formation, puis sollicitent le véritable Scanner. La note historique est absente dans les deux exemples. Aucun candidat n'est injecté. Les deux tests utilisent un compte et un change EUR/USD fictifs, sans accès à un compte personnel.

| Étape | [Achat avec collecte et analyse automatique](traces/cycle-auto-BUY.json) | [Vente autonome](traces/autonome-SELL.json) |
|---|---|---|
| Cotation BID / ASK | 8 001,00 / 8 001,90 | 7 985,50 / 7 986,40 |
| Zone de déclenchement BID | 8 000,20 à 8 001,80 | 7 984,70 à 7 986,30 |
| Élément décisif | Baisse de taux fictive publiée à 09 h 59 min 30 s, reçue à 09 h 59 min 45 s. Avis v4 reçu à 10 h 00, favorable et corroboré par le communiqué | Deux M1 successives de même sens et de même stratégie, sans fait, calendrier ni avis |
| Sans avis → avec contexte disponible | WAIT_CONFIRMATION → DEMO_ELIGIBLE | DEMO_ELIGIBLE → DEMO_ELIGIBLE |
| Révision de la décision | `eab0401c8ac3…` | `8d78482f0beb…` |
| Entrée et quantité | Achat 0,50 à l'ASK 8 001,90 | Vente 0,50 au BID 7 985,50 |
| Stop et limite | 7 993,00 et 8 017,00 au BID | 7 994,40 et 7 970,40 à l'ASK |
| Perte estimée au stop / gain net à la limite | 4,34 € / 7,24 € | 4,34 € / 7,24 € |
| Ratio net et risque réservé | 1,67 et 5,26 € | 1,67 et 5,26 € |
| Transport | Une ouverture fictive confirmée | Une ouverture fictive confirmée, aucune réémission |

Le spread de 0,90 point entre dans le prix effectif. La commission aller-retour du test est de 0,00 €. Les réserves de spread et de glissement de 0,44 € et 0,49 € participent au budget de risque. Elles ne sont pas déduites à nouveau du gain net. Les calculs se font avant arrondi. Le financement nocturne et le risque d'écart à l'exécution ne sont pas simulés. Le ticket indique quand la couverture IG n'est pas fournie.

La [demande manuelle d'analyse](traces/cycle-manuel-BUY.json) suit la même vérification qu'une demande automatique. Les deux phases fictives de recherche et de synthèse ont achevé leur travail avant la moindre écriture au courtier. Seul le cycle d'exécution déjà autorisé a ensuite envoyé la demande fictive. Autres contrôles disponibles pour [l'achat autonome](traces/autonome-BUY.json), [l'achat confirmé par avis](traces/avis-BUY.json) et [la vente confirmée par avis](traces/avis-SELL.json).

## Règles et décisions d'implémentation

- Le profil `demo-m1-bid:1` conserve les paramètres de tendance, repli et cassure de l'archive. La note de classement et l'ancienne obligation de contexte n'autorisent ni n'interdisent la nouvelle voie. L'ancien profil est encore testé séparément. Les données de prix, de change, de coût et de risque indispensables demeurent obligatoires.
- L'arbitrage utilise les stratégies actives avant sélection. Une opposition des sens impose une attente. À sens égal, le nombre de confirmations prime, suivi de l'ordre des stratégies autorisées puis de l'identifiant stable. Une stratégie interdite ne confirme pas une autre stratégie. Entre contrats éligibles, le rapport gain net sur perte estimée départage les tickets, puis l'EPIC et l'identifiant du signal. Le minimum initial est de 1 et une exigence plus stricte est conservée.
- Une confirmation peut venir de deux M1 successives, d'une deuxième stratégie à la même clôture ou des EMA 9/21 M5 avec pente de l'EMA 21 sur trois bougies. Tendance et repli peuvent être corrélés. Le journal conserve les noms des stratégies. H1 et M15 décrivent le contexte. Les résumés de séances sans calendrier attesté utilisent des fenêtres UTC avec leur couverture réelle.
- Un avis GPT à lui seul ne crée aucun signal. Une affirmation exploitable doit être reliée à une source locale vérifiable et datée. Les critères sont conservateurs et ne reconnaissent pas tous les événements possibles. La confirmation d'un choc utilise des formulations explicites de suspension, d'interruption pétrolière, de décision de taux d'urgence ou d'embargo, avec une source primaire reconnue ou deux publications distinctes concordantes. Les chocs ainsi retenus sont traités comme un risque bilatéral sur les marchés concernés. Les rumeurs sont des pistes à vérifier.
- Les annonces majeures horodatées sont protégées de 30 minutes avant à 15 minutes après. La série trimestrielle BEA sur les transactions internationales reste informative. Une date sans heure n'ouvre aucune fenêtre. La vérification à 07 h 59 puis 08 h 00 inclut un FOMC plus tardif et confirme que ce dernier conserve sa propre protection.
- Après un choc, réexamen à cinq minutes. Pour ce profil initial j'ai fixé les critères de stabilisation à un spread au plus égal à 0,5 ATR et une amplitude de dernière M1 au plus égale à 2 ATR, sous cotation fraîche et série continue. Un défaut prolonge la protection de cinq minutes avec son motif. Une levée ou un démenti authentifié impose un signal postérieur. Ces paramètres sont des hypothèses à valider.
- Avec une force technique de 100/100, une alerte avant préparation, après préparation ou pendant l'attestation finale a donné **zéro appel d'ouverture**. Dans le dernier cas, la réservation `ig_demo_started` est suivie d'une annulation locale. Le contrôle final relit les preuves sous le verrou partagé avec la veille. Une réponse perdue après transport exige une réconciliation. L'origine `scanner_workspace_demo_v2` reste exclue de la qualification LIVE.
- La détection d'un titre ne peut intervenir qu'après sa réception par la collecte. Aucune promesse de temps réel entre la publication et le prochain passage d'une source. Les essais n'évaluent ni la qualité rédactionnelle d'un modèle distant, ni les délais du réseau, ni l'acceptation du ticket par IG.

## Fichiers et vérification

Le [diff du code, des tests et des repères de documentation](../../../../.codex_artifacts/TradingIG_reprise_20261218.patch) est vérifié sur l'index temporaire de la révision de référence. Les preuves sont distribuées séparément. L'index de travail est resté intact.

| Point à inspecter | Emplacement dans le dépôt |
|---|---|
| Choix du signal, correspondance et indicateurs | `ui/pages/watchlist_page.py`, méthodes `_row_for_epic` et `_compatible_chart_signal`, `ui/pages/chart_options.py`, `ui/chart_view.py` |
| Détection et décision | `services/demo_technical.py`, `services/demo_decision.py` fonctions `decide` et `evaluate`, `app/projections/demo_workspace.py` |
| Sources et avis | `services/demo_calendar.py`, `services/demo_guard.py`, `services/market_plan_history_packet.py`, `services/market_plan_advice.py`, `app/qt_market_plans_controller.py` |
| Transmission | `app/qt_trading_workspace_controller.py` méthodes `_ideas` et `_check_ticket`, `services/trading_workflow.py`, `services/manual_demo_execution.py` |
| Lecture du résultat | `ui/pages/demo_review.py`, `ui/shell/trading_workspace_binding.py`, `ui/pages/daily_workspace.py` |

Les chemins du tableau sont relatifs à `src/trading_ig_assistant`. Les commandes suivantes s'exécutent depuis la racine du dépôt dans une console PowerShell dédiée. Le kit externe sert uniquement au contrôle des observations.

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:QT_QPA_PLATFORM = 'windows'
$env:TRADINGIG_DEMO_PROOF = 'docs/codex/tasks/2026-12-18_reprise/traces'
.\.venv\Scripts\python.exe -B scripts/verify_daily_workspace.py --worker tests/unit/test_demo_full_cycle.py tests/unit/test_demo_decision_path.py tests/unit/test_demo_watch_path.py tests/unit/test_demo_review_workspace.py
.\.venv\Scripts\python.exe -B .codex_artifacts/reprise-kit/controle_kit.py --resultats "$env:TRADINGIG_DEMO_PROOF/observations.json"
.\.venv\Scripts\python.exe -m scripts.replay_demo_decision --out .codex_artifacts/rejeu-controle
.\.venv\Scripts\python.exe scripts/verify_daily_workspace.py --all --out .codex_artifacts/recette
.\.venv\Scripts\python.exe -m ruff check src tests scripts/replay_demo_decision.py
git diff --check
```

Le module facultatif `jsonschema` est absent. Le kit a comparé les 41 états, le schéma a été comparé directement et les tests du décodeur vérifient les réponses malformées. Une exécution ciblée regroupant plusieurs fenêtres Qt hors écran a rencontré une violation d'accès native lors de l'initialisation de PyQtGraph. La même sélection a ensuite réussi. Le banc de test maintient maintenant une application Qt unique pour la série de fenêtres et libère chaque fenêtre fermée. Les nouvelles exécutions ont réussi. La stabilité d'une session prolongée avec des flux réels reste à vérifier.
