# TradingIG · Validation intraday 1.1

**Verdict du 18 décembre 2026.** D peut suivre un mouvement de 30 à 180 minutes dans la simulation historique. La médiane atteint 102 minutes et 32 des 35 sorties connues de D se situent dans cette plage. Six issues restent inconnues. L’historique ne permet de conclure ni à la rentabilité future de D ni à une exécution possible à risque égal en euros. Sans la journée du 10 décembre, le total connu de D descend à −0,366 R.

L’étude est accessible dans **Espace de travail → sélectionner un favori → Intraday simulé**, à côté du ticket dans le bureau V2. La [capture sur données fictives](vue_fictive.png) montre un achat D encore suivi à 34 minutes. Le graphique existant garde ses propres niveaux et sa propre horloge. Les niveaux de l’étude figurent dans son panneau. Les commandes et préférences du moteur connecté restent indépendantes. La simulation ne transmet aucune instruction à IG et ne demande jamais un nouvel avis.

## Périmètre et preuves

- L’archive 1.0 a pour SHA-256 `5f24ddcf51770e889407a62aaaab975fc69d29b3ad8eb67607de47f91be4ad4b`. [145 fichiers](sources_1_0.csv) ont été comparés octet par octet. Aucune différence. Le 146e élément est la notice propre au ZIP.
- Le [contrôle fourni](controle_1_0.txt) vérifie les 54 empreintes internes. Le nouveau moteur retrouve [les 12 contrôles du témoin](historique/controles.csv). Les prix, les deux niveaux, la sélection par occupation et les R connus ou manquants sont rapprochés ligne par ligne avant l’ajout de la règle 1.1. Tolérance de 0,000001 sur les valeurs arrondies des CSV et de 0,002 R sur les repères agrégés.
- Période témoin du 8 décembre à 00 h 00 UTC au 18 décembre à 14 h 57 UTC, fin exclue. Les 22 264 paires M1 proviennent de la base locale en lecture seule. La date de départ prospective a été [fixée](task_state.yaml) au 19 décembre 2026 à 00 h 00 à Paris. Les tests datés après ce départ sont fictifs et ne comptent jamais dans l’essai.
- [206 tests](tests.txt) sur le moteur, le journal, les contrôles financiers, les avis, les horaires, le bureau Qt et le parcours DÉMO existant. Ruff sur les 25 fichiers Python concernés. Aucun lancement de session IG, aucune demande IA supplémentaire. La session active au début des travaux n’a pas été relancée.

## Comparaison des parcours

1 R est la distance entre le prix d’entrée simulé et le stop initial, avec la taille supposée fractionnable. Les R incluent le spread dans les prix. Ils excluent commission, glissement, conversion, marge et financement. Un total de R ne mesure pas un rendement du compte. Les sorties inconnues sont exclues des sommes et comptées séparément.

| Mesure sur la convention différée 1.0 | B | D |
|---|---:|---:|
| Indépendants, toutes les issues connues | −6,320 R sur 59 | +3,067 R sur 35 |
| Indépendants, 30 entrées communes entièrement documentées | +1,845 R | +2,168 R |
| Autres issues connues | −8,165 R sur 29 | +0,900 R sur 5 |
| Synchronisés, 41 entrées communes | +1,886 R sur 38 | +3,067 R sur 35 |
| Synchronisés, 35 paires complètes | +4,886 R | +3,067 R |

En synchronisé, les trois résultats supplémentaires de B sont trois pertes de 1 R sur l’or. Les retirer quand D manque fait changer le classement. En indépendant, B reprend plus souvent une place libérée. Les résultats sur les mêmes entrées et les effets d’occupation doivent être lus séparément. Les [indépendants 1.0](historique/convention_1_0/independants.csv) et [synchronisés 1.0](historique/convention_1_0/synchronises.csv) restent consultables.

**Réentrée 1.1.** La clôture du nouveau signal M5 doit être strictement postérieure à la libération connue de la place. Une lacune réserve la place jusqu’à l’échéance prévue. Le [rapprochement](historique/effet_reentree.csv) montre quatre décisions modifiées pour B sur l’or. Les ouvertures du 11 à 09 h 17 UTC et du 14 à 10 h 37 sont écartées. Deux créneaux du 11 à 09 h 22 et 09 h 52 deviennent libres. Chacune des quatre trajectoires concernées perd 1 R. Le total de B est identique, la médiane passe de 37 à 32 minutes et le nombre de durées de 30 à 180 minutes de 32 à 31. D et les parcours synchronisés conservent leurs entrées.

### Parcours indépendants 1.1

| Marché | Candidats | B connues / inconnues | B net | Médiane B | D connues / inconnues | D net | Médiane D | D 30–180 min |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| France 40 | 49 | 17 / 0 | −3,172 R | 30 min | 11 / 0 | +2,477 R | 89 min | 10 |
| Or Spot | 116 | 42 / 2 | −3,148 R | 34,5 min | 24 / 5 | +0,590 R | 103 min | 22 |
| US Tech 100 | 0 | 0 / 0 | — | — | 0 / 0 | — | — | — |
| Pétrole US | 1 | 0 / 1 | — | — | 0 / 1 | — | — | — |
| Total | 166 | 59 / 3 | −6,320 R | 32 min | 35 / 6 | +3,067 R | 102 min | 32 |

[Tableau indépendant](historique/convention_1_1/independants.csv) · [Entrées, exclusions, niveaux, réservations et sorties](historique/convention_1_1/theorie_R.csv). Sur les 166 candidats, D en retient 41 et en trouve 125 occupés. B en retient 62, en trouve 102 occupés et en écarte 2 pour réutilisation d’une clôture.

### Parcours synchronisés 1.1

| Marché | Entrées | B connues / inconnues | B net | D connues / inconnues | D net | R de B sur paires complètes | R de D sur paires complètes |
|---|---:|---:|---:|---:|---:|---:|---:|
| France 40 | 11 | 11 / 0 | +0,478 | 11 / 0 | +2,477 | +0,478 | +2,477 |
| Or Spot | 29 | 27 / 2 | +1,408 | 24 / 5 | +0,590 | +4,408 | +0,590 |
| US Tech 100 | 0 | 0 / 0 | — | 0 / 0 | — | — | — |
| Pétrole US | 1 | 0 / 1 | — | 0 / 1 | — | — | — |
| Total | 41 | 38 / 3 | +1,886 | 35 / 6 | +3,067 | +4,886 | +3,067 |

Le [contrôle synchronisé](historique/convention_1_1/synchronises.csv) garde la position restante jusqu’à sa propre sortie. Les [témoins hors ligne](historique/convention_1_1/temoins.csv) donnent +0,615 R sur 46 issues connues et 6 inconnues en C, plafond 90 minutes. Le M1 filtré M15 avec niveaux D donne +3,860 R sur 42 connues et 5 inconnues, soit +0,092 R par sortie connue. Ce témoin M1 est maintenu dans sa convention initiale et n’ouvre aucune place M5.

## Origine et chronologie

| Contrat exact | Source | M1 | Jours vus | Ruptures | Fenêtres 90 min | Fenêtres 180 min | Entrées € admissibles | Décisions modifiées par GPT |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| France 40 · IX.D.CAC.IMF.IP | CHART | 10 248 | 9 | 248 | 1 318 | 912 | 0 / 49 | 0 / 49 |
| Or Spot · CS.D.CFEGOLD.CEF.IP | CHART | 10 262 | 9 | 26 | 3 787 | 3 166 | 0 / 116 | 0 / 116 |
| US Tech 100 · IX.D.NASDAQ.IEN.IP | PRICE | 877 | 1 | 3 | 0 | 0 | — | — |
| Pétrole US · EN.D.CL.FWE3.IP | PRICE | 877 | 1 | 3 | 0 | 0 | 0 / 1 | 0 / 1 |

Les [fenêtres glissantes](historique/convention_1_1/fenetres.csv) comptent les départs M1 permettant d’observer toute la durée après 24 M15 complètes alignées, avant les coupures. Elles se chevauchent. La présence d’un candidat pétrole avec une issue inconnue est compatible avec zéro fenêtre complète. Les [ruptures](historique/convention_1_1/interruptions.csv) incluent des pauses possibles. Aucun autre contrat, prix médian ou autre série PRICE ne comble une lacune. La profondeur se reconstruit avec le suffixe continu exact. Au test de relecture de l’archive à 14 h 57 UTC, ce suffixe comptait 456 M1 par contrat CHART et 50 par contrat PRICE. Une nouvelle série PRICE redémarre la profondeur.

1. Les M1 BID/ASK sont reçues clôturées, datées en UTC et traitées par ordre de réception. La réception d’une M1 valide se situe entre sa fin incluse et la minute suivante exclue. La clôture M5 fixe le sens et la zone BID. Les conflits de sens sont écartés. Le choix de stratégie et les calculs suivent 1.0. Sur les dernières M15 entièrement fermées, EMA 9 doit être au-dessus de l’EMA 21 montante sur trois bougies pour l’achat. Conditions inverses à la vente.
2. La minute qui commence à la clôture du signal doit finir sans toucher l’invalidation ou la cible propres au signal. Il faut connaître la réception de cette minute, du signal et du M15. En flux, l’instant de décision inclut aussi la fin du calcul local. Une cotation reçue pendant le calcul ne peut déclencher l’entrée.
3. La première paire fraîche ultérieure est contrôlée une fois. Le BID doit être dans la zone, le spread positif et au plus égal à la moitié de l’ATR M5. La validité du signal est conservée. Achat à l’ASK et sortie au BID, vente au BID et sortie à l’ASK. Le centre de zone est translaté du spread à la vente. Stop à 1,5 ATR 14 et cible à 3 ATR 14, sur M5 pour B et M15 pour D. Le gain doit couvrir le risque positif pour les deux géométries.
4. Le rejeu de bougies utilise l’ouverture M1 reconstituée strictement suivante et exige la présence de l’ouverture précédente. Pour une clôture à 10 h 00 et une attente reçue à 10 h 01 min 00,1 s, il essaie 10 h 02. La médiane historique de cette attente supplémentaire est de 59,910 s. Le flux peut observer une paire plus tôt et à un autre prix. Les prix observés ne constituent aucune confirmation de courtage.
5. Les extrêmes de la bougie historique ne servent à la sortie qu’à réception de la bougie. Le stop prime en cas de double contact. Un saut défavorable prend le cours franchi, une limite franchie reste plafonnée à la cible. En flux, seuls les cours effectivement reçus valorisent la sortie. À échéance, une cotation observée avant l’échéance ne peut justifier une liquidation temporelle. Une interruption ou un prix manquant laisse une issue inconnue. Une sortie avant 30 minutes est possible. Aucune inversion sur deux M1.

Les [signaux UTC](historique/convention_1_1/signaux.csv), [réceptions](historique/convention_1_1/clotures.csv) et [contrôles des prix](historique/convention_1_1/decisions.csv) permettent de reconstituer la chronologie. Les 20 h et 21 h de Paris sont respectivement la limite d’entrée et la coupure de l’étude. Il manque le calendrier attesté de chaque contrat, y compris les fermetures particulières et le financement. Aucune conclusion d’exécution réelle ou d’absence de frais au jour le jour n’en découle.

## Or O3, 18 décembre à 15 h 19 de Paris

Le [cas reconstitué](historique/or_O3.csv) donne un BID de 3 641,71 puis 3 641,22. Le contrôle historique vérifie la répétition de la stratégie et du sens, d’où le libellé **Même signal sur deux clôtures M1**. Le test appelle la décision historique et retrouve la confirmation d’achat. La M15 est vendeuse. La dernière M5 clôturée à 15 h 15 donnait une vente. À 15 h 17, le BID reconstitué de 3 641,34 était hors de la zone 3 637,35–3 638,37. À 15 h 19, aucune nouvelle M5 ne se forme. Après réception de sa minute d’attente, le témoin M1 écarte aussi l’achat contraire à M15.

## Deux journaux, trois variantes financières

L’application conserve par compte DÉMO un fichier de simulation local `intraday-1.1-<empreinte>.sqlite3` à côté de la base utilisée pour les archives. Le fichier contient les observations utiles au rejeu dans `inputs`, les décisions théoriques dans `theory` et les vérifications financières dans `money`. Les cours sans effet hors position peuvent être omis. Les observations de contrôle, leurs heures et les décisions sont conservées. Les instantanés locaux peuvent contenir des montants de compte. Ne pas publier cette base. Les CSV fournis ne contiennent ni identifiant de compte ni clé.

Le moteur contrôle séparément D, B et D assisté avant de réserver une place en euros. Il vérifie le contrat, le budget daté, les bornes, le pas et les distances, le point, la commission, le change, les réserves, la couverture et les expositions. Il arrondit la taille vers le bas et ramène les distances financières au pas vers l’entrée. Le spread figure déjà dans les prix. Les réserves supplémentaires de spread ou de glissement sont isolées du résultat. Le plafond de risque existant ne vaut pas budget imposé. Un rejet laisse la place libre. Les positions des autres contrats du même portefeuille comptent dans la marge, les plafonds et le résultat latent. Une issue monétaire inconnue bloque de nouvelles admissions dans ce portefeuille pour la journée concernée.

- Dans les [166 contrôles D historiques](historique/convention_1_1/faisabilite_EUR.csv), les preuves complètes manquent. Chaque ligne distingue une absence de pièce, un minimum trop élevé, des frais excessifs et un refus attesté. Zéro refus IG observé dans ce parcours sans transmission. Les archives partielles de taille minimale restent analysées dans le [rapport 1.0 sur le risque](../2026-12-18_duree/risque/rapport.md).
- Le flux projeté actuellement ne fournit pas de façon complète le budget daté d’une opération, les barèmes de couverture, les distances autorisées et l’ensemble des engagements. Le panneau peut donc suivre D en R tout en affichant « À vérifier » en euros. Cette limite empêche de valider la capacité monétaire réelle avec les seules observations actuelles.
- La [preuve financière fictive](fictif_faisabilite_EUR.csv) utilise 360 minutes de tendance puis une M1 d’attente. Décision à 09 h 01 min 01,500 s UTC. Le cours reçu à 01,250 s est trop tôt. À 02 s, achat à 100,10, stop 98,40, limite 103,21, quantité 3,4 pour un budget de 10,00 €. Commission aller-retour de 0,68 €, perte estimée de 6,46 €, réserve additionnelle de 3,40 €, total réservé de 9,86 €. Le spread de 0,34 € est inclus. L’issue artificielle atteint la limite et donne 9,89 € nets de commission. Ce saut volontaire sur trois secondes teste le traitement d’une limite franchie. Il est exclu des statistiques historiques et prospectives.

## Avis et protections

D technique et D assisté ont chacun leurs places et leur portefeuille. Le flux existant fournit les avis de l’EPIC et du compte courants. La date de réception et l’expiration d’origine sont conservées. Le biais requiert un sens explicite, des sources, un fait et une invalidation. Le format testé hors ligne comporte `epic`, `side` (LONG ou SHORT), `as_of_utc`, `expires_at_utc`, `horizon_minutes`, `sources`, `fact` et `invalidation`. L’heure de réception locale et les sources préalablement reconnues sont contrôlées indépendamment. Aucun prompt ni quota existant n’a été changé.

Une protection commune prioritaire suspend le sens concerné. Sans avis exploitable, la décision technique subsiste. Un avis favorable conserve le risque et les niveaux. Une opposition motivée diffère uniquement D assisté. Après levée, la clôture du signal doit être nouvelle. Une expiration ne liquide aucune position. Le journal garde le contexte et les sources, la décision avant et après intervention, puis distingue le changement immédiat et les différences d’occupation ultérieures.

[Couverture historique](historique/couverture_historique.csv) · [comparaison D et D assisté](historique/convention_1_1/assiste.csv) · [couverture par marché](historique/convention_1_1/couverture.csv). Zéro plan actif sur 166 candidats. Aucune suspension enregistrée couvrant la période témoin. Les 205 observations « QUOTA » du [journal historique 1.0](../2026-12-18_duree/resultats/causal/gpt_decisions.csv) sont ponctuelles. On ne peut en déduire une durée d’épuisement du quota. Les colonnes de temps non attestées restent vides dans la synthèse. **Apport IA non mesurable.** Le [cas fictif opposé](fictif_theorie_R.csv) permet de vérifier le report de D assisté. Le suivi en direct compte les minutes M1 reçues avec avis ou quota signalé et les décisions réellement modifiées.

## Reproduire sous PowerShell

Depuis le poste d’étude, les commandes suivantes lisent les archives et écrivent des fichiers de rapport. Aucune connexion IG n’est requise.

```powershell
Set-Location -LiteralPath 'E:\PLDesign\IG_trading'
.\.venv\Scripts\python.exe -B scripts\replay_intraday_11.py --phase historique
.\.venv\Scripts\python.exe -B scripts\replay_intraday_11.py --phase prospectif
.\.venv\Scripts\python.exe -B docs\codex\tasks\2026-12-18_intraday_1_1\preuve_fictive.py
```

Le premier calcul nécessite le ZIP 1.0, les sources et les données locales de la période. Le deuxième traite les journées de Paris terminées depuis le départ, avec les bougies et les témoins hors ligne. Pour relire les **vraies observations de la vue** incluant les cotations, les avis et les protections effectivement reçus, utiliser la commande ci-dessous une fois qu’un journal 1.1 existe. En présence de plusieurs comptes, ajouter `--journal` suivi du chemin de la seule base 1.1 choisie. Les positions non terminées restent ouvertes dans ce bilan. Les sorties de rapports vont par défaut dans le dossier du présent document, sous le nom de la phase. L’option `--sortie` permet d’en choisir un autre.

```powershell
.\.venv\Scripts\python.exe -B scripts\replay_intraday_11.py --phase journal
```

Les deux dernières phases d’observation acceptent `--seances` suivi d’un CSV UTF-8 attesté dont les colonnes sont `epic,start,end,timezone,source`. Fournir toutes les plages datées du contrat, début inclus, fin exclue, décalages explicites et fuseau IANA cohérent. Le calcul vérifie les plages et les minutes reçues. L’origine des horaires reste à vérifier indépendamment. Les plages n’influencent jamais une décision. Le [compteur initial](prospectif/2026-12-17/bilan_20.csv) est à 0/20. Chaque marché et les dates complètes communes aux quatre sont décomptés séparément. La vingtième date commune indique « Bilan à examiner ». Aucune bascule automatique.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$tests = (Get-ChildItem 'tests/unit/test_intraday*.py').FullName
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider $tests tests/unit/test_demo_review_workspace.py tests/unit/test_gui_v2_trading_workspace_shell.py tests/unit/test_gui_v2_selected_market_stream.py tests/unit/test_demo_decision_path.py
Remove-Item Env:QT_QPA_PLATFORM
```

## Points de contrôle dans le code

- Le calcul commun se trouve dans `src/trading_ig_assistant/services/intraday_signal.py` (118, 195) et `intraday_engine.py` (134, 226, 306, 364, 429). Les calculs financiers et l’adaptation des avis résident dans `intraday_money.py` (147) et `intraday_context.py` (79, 128).
- Le bureau reçoit les observations dans `ui/shell/intraday_binding.py` (204) et affiche `ui/pages/intraday_panel.py` (25). Le traitement et les accès disque sont isolés dans `app/intraday_monitor.py` (129) et `app/intraday_journal.py` (77, 162, 202, 214). La reconnexion réutilise le suffixe conforme, invalide les entrées en attente et réserve une position interrompue jusqu’à son échéance. Un changement de favoris préserve les positions des contrats suivis en continu.
- Les commandes utilisent `scripts/replay_intraday_11.py` (25, 69, 436) et `scripts/intraday_sessions.py` (76). Les tests `tests/unit/test_intraday_*.py` couvrent aussi le redémarrage sans doublon, le rejet avant réservation, les deux sens, la suspension, l’expiration, les plafonds, les calendriers et l’absence d’envoi. Le test du flux complet interdit les connexions réseau et remplace les points d’envoi DÉMO et d’analyse par des sentinelles.
