# TradingIG · recette de l’espace de travail du 17 décembre 2026

**1 836 tests sur 1 836 réussis** dans le projet Windows. Le rejeu des contrôles de l’étape 1 et les tests à 125 % recouvrent une partie de cette suite. Les trois exécutions ont bloqué les connexions Python externes et enregistré zéro tentative. Aucun ordre IG émis, aucun service IA payant contacté. Les cotations, les comptes et les réponses IA des démonstrations sont fictifs.

[Correspondance des fonctions et limites](findings.md) · [Inventaire par rapport à la copie locale initiale](fichiers.md) · [Sorties des tests](resultats.txt)

## Preuves dans l’interface

| Parcours | Constat et pièces |
|---|---|
| Accueil | [Cinq favoris à 1 280 × 1 024](espace.png), [petite fenêtre à 960 × 680](petite-fenetre.png), [Qt à 125 %](zoom125/espace.png). Les tests mesurent la position de la cinquième ligne et le défilement pour 33 contrats. La fenêtre réduite utilise la navigation repliée. |
| Choix du contrat | [Scénario de bureau](../../../../tests/integration/test_daily_desktop.py). Un vrai double-clic Qt dans la recherche ouvre une fiche sans ajout. L’ajout explicite émet une seule modification. Le clavier, le tri, la réponse d’une ancienne session, celle d’un ancien catalogue et la bougie tardive sont exercés. Deux contrats US Tech 100 restent distincts et le sous-jacent seul laisse le ticket sans contrat. |
| Signal sous le seuil | [Scanner France 40](scanner-bloque.png). Dans ce cas de présentation, le test injecte un résultat du Scanner à 67,65 pour le seuil de configuration de 75 et un coût estimé de 39,96 % du gain brut. Il s’agit du coût d’exécution disponible, sans l’attribuer au seul spread. Aucune proposition n’est fabriquée. Les données M5 proviennent des bougies fictives collectées. |
| Chiffrage sans droit d’envoi | [Ticket dans la fenêtre](ticket-integre.png) et [même ticket à 125 %](zoom125/ticket-integre.png). Après la préparation explicite et la saisie manuelle, le résumé reste en vue. Le compte en lecture seule ne propose aucun envoi. |
| Commandes manuelles | [CFD](ticket-cfd.png), [différé](ticket-differe.png), [Barrière](ticket-barriere.png). Les [tests du ticket](../../../../tests/unit/test_workspace_order_ticket.py) vérifient les montants, les onglets visibles, le retour sur un brouillon, une réponse tardive, la révocation et l’annulation par défaut de la confirmation du vrai contrôleur avec un courtier simulé et SQLite temporaire. |
| Suivi | [Positions](positions-fenetre.png), [ordres différés](ordres-differes.png), [historique IG](historique-ig.png). Deux ordres confirmés et un envoi incertain dans un autre onglet. La consultation n’active pas l’outil manuel. Les [tests du carnet](../../../../tests/unit/test_gui_v2_account_review.py) vérifient les modes, l’action de rapprochement, le retour en consultation, les origines et la vue de stratégie unique. |
| Actualités et alertes | [Calendrier filtré](calendrier.png) et [alertes locales](alertes.png). Les [contrôles de contexte](../../../../tests/unit/test_gui_daily_market_context.py) excluent une alerte sur l’or d’une analyse du Nasdaq ainsi que les révisions remplacées et les alertes expirées. Le risque du calendrier est affiché quand l’évaluation intrajournalière le rattache à l’annonce. |
| Relance IA | [Échec dans les favoris](echec-favoris.png), [détail de l’échec en mode automatique](echec-ia.png), [après relance](relance.png), [journal du cycle](cycle.json), [diagnostics](diagnostics.png). Première requête Web en échec, aucune synthèse. Le clic suivant hors quota automatique lance une recherche et une synthèse uniques. Le résultat technique est conservé. Une réponse valide peut donner zéro plan exploitable. |

## De la collecte au ticket simulé

Le [scénario à cinq marchés](../../../../tests/integration/test_market_plans_five.py) injecte les champs bruts BID et OFR de 245 bougies M1 par marché, puis une nouvelle minute et des cotations. Les services existants enregistrent les bougies dans une base temporaire, préparent les horizons, les sources et les contrats. Les réponses Web et IA sont scénarisées. Le moteur calcule les niveaux, contrôle le nouveau prix, le risque et les frais. Le mock de synthèse référence des zones du moteur sans fournir de prix d’ordre.

| Étape | Observation |
|---|---|
| Réponse initiale | Cinq scénarios conditionnels en attente d’une nouvelle cotation, aucun ticket immédiat. |
| Retour dans la zone | [Cinq tickets simulés](bureau.png) et [trace structurée](five.json). Achat sur US Tech 100, Allemagne 40 et pétrole US. Vente sur France 40 et or. Pour chaque série de ce jeu symétrique, 246 M1 et 49 M5, perte estimée de 11,44 EUR et gain net estimé de 40,45 EUR dans la simulation locale avec hypothèses de frais explicites. Le ticket de simulation est indépendant de l’ouverture IG. |
| Contre-épreuve | En portant le spread des cotations fictives à 20 points, les cinq scénarios sont écartés au prix proposé. [Capture des refus](plans-refus.png). En retirant la couverture du calendrier pétrole, la simulation pétrole reste bloquée. Les seuils restent identiques. |

Ces données vérifient le parcours fonctionnel. Elles ne mesurent ni la fréquence des occasions réelles ni la rentabilité. Les tests de Plans isolés alimentent directement le contrôleur des Plans. Le Scanner peut alors afficher une attente de connexion sur leurs captures. Les vues des favoris et du ticket intégré passent aussi par le runtime simulé. Le classement du cas France 40 est une donnée de test distincte du scénario des cinq marchés.

## Comparaison des montants

| Cas fictif | Référence existante et résultat du nouveau ticket |
|---|---|
| France 40, 0,5 contrat, stop 30, limite 60 | 15,00 EUR de perte brute, 30,00 EUR de gain brut, ratio 2,00, identiques à la projection du pilote dans les deux sens. Achat à 8 100,5 avec stop 8 070,5 et limite 8 160,5. Vente à 8 099,4 avec stop 8 129,4 et limite 8 039,4. |
| Spread et glissement | 1,1 point de spread, soit 0,55 EUR déjà pris en compte dans les prix. Réserve de glissement de 0,50 EUR affichée séparément. La couverture et les frais non documentés restent inconnus. |
| Différé, stop absent, limite optionnelle ou prix périmé | Les niveaux du différé partent du niveau d’entrée. Stop obligatoire, limite facultative. Sans limite, gain et ratio indisponibles. Prix périmé, le ticket conserve les distances calculables et retire les niveaux au marché. Une devise étrangère reste séparée. |
| Barrière Call et Put | L’estimation existante et le panneau donnent une prime de 306,00 EUR, une perte au knock-out de 306,00 EUR hors frais et un gain brut de 80,00 EUR pour deux contrats à 153 points, 1 EUR par point et une revente à 193. Aucun envoi ni limite de revente déposée. |

## Commandes de vérification

Commandes PowerShell exécutées avec la venv du projet. Les sorties finales sont conservées dans [resultats.txt](resultats.txt). Les dossiers de preuves peuvent être remplacés par des répertoires temporaires pour un nouveau passage.

```powershell
Set-Location 'E:\PLDesign\IG_trading'
$env:PYTHONUTF8='1'
$env:QT_SCALE_FACTOR='1'
.\.venv\Scripts\python.exe scripts/verify_daily_workspace.py --all --out docs/codex/tasks/2026-12-17_workspace
$env:QT_SCALE_FACTOR='1.25'
.\.venv\Scripts\python.exe scripts/verify_daily_workspace.py --out docs/codex/tasks/2026-12-17_workspace/zoom125
Remove-Item Env:QT_SCALE_FACTOR
.\.venv\Scripts\python.exe scripts/verify_market_plans_v2.py --out docs/codex/tasks/2026-12-17_workspace/etape1
.\.venv\Scripts\python.exe -m pytest --collect-only -q tests
.\.venv\Scripts\ruff.exe check src tests scripts/verify_daily_workspace.py --output-format concise
git diff --check
```

- Caractérisation avant travaux, 59 tests réussis. Suite finale, 1 800 tests unitaires et 36 d’intégration réussis. Le cas désélectionné dans le premier groupe est exécuté explicitement dans le groupe Windows de fondation.
- Échelle Qt Windows de 125 %, 143 réussites. La capture de 1 280 × 1 024 unités logiques produit 1 600 × 1 280 pixels. Rejeu de l’étape 1, 365 réussites. Ruff et contrôle des espaces Git réussis. Git signale quatre conversions LF/CRLF à venir sur des fichiers déjà modifiés avant cette étape.
- Le pilote Qt hors écran de cette machine plante lors de l’ouverture de certaines boîtes de dialogue. Le défaut a été reproduit avec PyQt5 seul. Le [lanceur](../../../../scripts/verify_daily_workspace.py) exécute les tests concernés avec le pilote Windows et isole les processus et les répertoires applicatifs. Les tests ne modifient pas le réglage de zoom de Windows.

## Parcours manuel Windows restant

1. Pour reproduire la recette sans identifiants, exécuter le lanceur précédent. Pour le contrôle visuel interactif, lancer la GUI V2 dans un profil de test hors connexion avec `.\.venv\Scripts\python.exe -m trading_ig_assistant.main gui --ui v2`. L’ouverture normale de l’application conserve les autorisations et automatismes du profil utilisé.
2. Contrôler le titre, le menu, la persistance du séparateur, la langue et l’accès à Paramètres hors session. Sur un poste de test, comparer l’affichage à 100 % et 125 % et le passage entre deux écrans.
3. Sur données de démonstration isolées, essayer le double-clic catalogue, l’ajout explicite, le tri, la sélection au clavier et l’annulation du changement de valeur avec un brouillon. Vérifier le contrat et l’échéance dans les trois zones.
4. Comparer les chiffres des captures, vérifier que les ordres incertains restent séparés et que la consultation ne change pas le mode. S’arrêter à Annuler. Utiliser les simulations fournies pour les relances IA et les actions sensibles.

La qualité d’une réponse IA réelle, la latence du flux IG, les autorisations effectivement accordées par IG, le passage d’un ordre et le fonctionnement continu sur une journée n’ont pas été testés. Aucun redémarrage de la session de travail de l’utilisateur, aucune publication GitHub.

