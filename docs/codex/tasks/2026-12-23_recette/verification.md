# Construction, preuve et reproduction

[Retour au rapport de recette](rapport.md)

## Provenance

| Élément | Valeur |
|---|---|
| Dépôt d’origine | `docs/gui-v2-prd` à `02c411dca54314f0c8a3cf3a45feefcd8d78f0b4` |
| Travail local repris | 61 fichiers modifiés et 101 non suivis, même décompte au départ et au contrôle final |
| Instance de la séance | `2.0.0+20261222.2`, démarrage le 22 à 21 h 21 min 06 s à Paris |
| Version sur disque dans l’original | `2.0.0+20261222.3` |
| Copie initiale indépendante | commit `e2b8c5c49d789442589b09d19e740115a649fbe4`, arbre `e004283bea3226250482a37c3b77494270cfc4cf` |
| Construction de recette | `2.0.0+20261223.1`, branche locale `recette-verifiee` sans distant |
| SHA du commit testé | `d8863a632e4e729f3cb13fd70a3fccdf3cbc17c1` |
| Arbre Git du code et des tests | `09bc2d1b532c15274b91c293ba80dd2e6528e212` |
| Diff | `TradingIG-2.0.0_20261223.1.patch`, 34 fichiers, dont l’extrait historique de test |
| SHA-256 du diff | `e37cc743eb9cd003e3254579c31e5a941df7cb4e15213824c86384e8b545bb8b` |

La copie indépendante intègre les fichiers locaux présents sur disque, y compris les ajouts utiles non suivis. Elle n’embarque ni les données utilisateur ni l’environnement Python. Les traces et le rapport de cette recette ont été ajoutés dans le dossier documentaire après le gel du code. L’archive contient les sources déjà corrigées, les tests, les scripts, les données de test, les annexes de cette recette et le diff. Les anciens dossiers documentaires sans utilité pour la recette et les métadonnées Git ne sont pas inclus. Le SHA désigne le dépôt de recette local. Rien n’a été publié.

Le diff est calculé par rapport à la copie de travail de départ, incluant la .3. Son application sur un index Git temporaire initialisé à cet arbre a produit exactement l’arbre de recette. Ne pas l’appliquer sur l’archive, qui contient déjà les modifications, ni sur un compte en service.

## PowerShell hors connexion

Copie de travail locale et environnement du projet sous Windows. Dans une archive extraite, remplacer uniquement la valeur de `$copie` par son dossier racine. Environnement de validation Python 3.12.8, PyQt 5.15.11, pytest 9.2.0.

```powershell
$racine = 'E:\PLDesign\IG_trading'
$copie = Join-Path $racine '.codex_artifacts\recette_20261223\studio'
$python = Join-Path $racine '.venv\Scripts\python.exe'
$ruff = Join-Path $racine '.venv\Scripts\ruff.exe'
Set-Location -LiteralPath $copie
$env:PYTHONUTF8 = '1'
& $python -B -c "import sys; sys.path.insert(0,'src'); import trading_ig_assistant as a; print(a.__version__,a.__file__)"
& $python -B scripts/recette_20261223.py
if ($LASTEXITCODE -ne 0) { throw 'Échec de la recette ciblée' }
& $python -B scripts/recette_20261223.py --all
if ($LASTEXITCODE -ne 0) { throw 'Échec de la suite complète' }
& $ruff check . --exclude scripts/codex --output-format concise
```

Le lanceur force le chargement du code local, isole les répertoires du profil dans un dossier temporaire, enlève les variables des services et utilise Qt hors écran. Le garde réseau de `scripts/validate_v2.py` interdit les connexions Python externes. Le test WATCH interdit également la résolution et les connexions par socket. Les services de courtage et d’analyse sont remplacés. Aucune commande ne demande de lancer la plateforme connectée.

Le premier lancement régénère les preuves fictives et les relectures de la fixture dans `docs/codex/tasks/2026-12-23_recette`. Les identifiants techniques, la police et le rendu peuvent varier. Les assertions portent sur les résultats métier. L’audit de la séance est un extrait historique figé, indépendant du profil de l’exécutant. Les tests ne demandent aucun accès à la base utilisateur.

Vérification optionnelle du manifeste depuis la racine d’une archive extraite, avant toute modification des sources.

```powershell
Get-Content -LiteralPath .\SHA256SUMS.txt -Encoding UTF8 | ForEach-Object {
    $somme, $nom = $_ -split '  ', 2
    if ((Get-FileHash -LiteralPath $nom -Algorithm SHA256).Hash -ne $somme) {
        throw "Empreinte différente pour $nom"
    }
}
Get-FileHash -LiteralPath .\TradingIG-2.0.0_20261223.1.patch -Algorithm SHA256
```

Dans la copie de travail locale avec historique Git exclusivement, les commandes de contrôle sont les suivantes.

```powershell
git rev-parse HEAD
git rev-parse 'HEAD^{tree}'
git -c core.whitespace=cr-at-eol diff --check HEAD~ HEAD
git diff --stat HEAD~ HEAD
```

## Résultats

| Vérification | Résultat |
|---|---|
| Recette ciblée | 254 réussites en 77,28 s |
| Suite du projet | 2 850 réussites en 295,00 s |
| Nouvelle extraction des mêmes sources et tests | 254 réussites en 53,44 s |
| Correctif appliqué à l’index de départ isolé | Arbre identique, aucune différence de code |
| Ruff hors scripts internes de méthode | Aucun écart |
| Ruff global | 484 écarts existants, tous limités à `scripts/codex`, inchangé |

Les tests ciblés font partie de la suite complète. Les totaux ne s’additionnent pas. Les [sorties finales](resultats.txt) sont conservées sans chemins personnels. La capture [Préparation](preparation.png) et les traces sont synthétiques sauf mention explicite de lecture historique.

## Cartographie des contrôles

- [Scénarios WATCH](../../../../tests/integration/test_v2_recette_watch.py) et [trace](trace_watch.json). Trajet réseau fictif, validation, Qt, déclencheur, ticket, compte, réservation, corps envoyé au double DÉMO, confirmation et reconnexion.
- [Histoire](../../../../tests/integration/test_receipt_history.py) et [extrait anonymisé](../../../../tests/fixtures/v2_receipt_anonymous.json). Rejeu chronologique du témoin et réexamen des deux dossiers France 40. Les séquences d’origine ne sont pas converties en WATCH.
- [Réexamen de niveau](../../../../tests/integration/test_v2_level_review.py). Dossier suivant, déduplication, horloge, délai de réexamen et absence de relance sur tick.
- [Préparation](../../../../tests/integration/test_receipt_preparation.py), [continuité](../../../../tests/unit/test_v2_assumption_continuity.py) et [démarrages](../../../../tests/integration/test_receipt_startup.py). Références, portée, budget, minuit, lundi, panne, dépôts, protection, reprise, absence de favori et permissions.
- [Vue de préparation](../../../../src/trading_ig_assistant/ui/pages/readiness_v2.py), [liaison de séance](../../../../src/trading_ig_assistant/ui/shell/decision_v2.py), [état calculé](../../../../src/trading_ig_assistant/v2/readiness.py), [attestations](../../../../src/trading_ig_assistant/v2/assumptions.py), [session](../../../../src/trading_ig_assistant/v2/runtime.py), [moteur du témoin](../../../../src/trading_ig_assistant/v2/benchmark.py) et [calcul de ticket](../../../../src/trading_ig_assistant/v2/risk.py).
- [Dossier et consignes](../../../../src/trading_ig_assistant/v2/analysis_packet.py), [calcul du niveau](../../../../src/trading_ig_assistant/v2/level_review.py), [historique des avis](../../../../src/trading_ig_assistant/v2/analysis_book.py), [planification](../../../../src/trading_ig_assistant/app/qt_session_feed.py) et [erreurs du journal technique](../../../../src/trading_ig_assistant/app/qt_technical_journal.py).

## Périmètre de la preuve historique

Lecture SQLite en mode lecture seule et `query_only`, bornes UTC incluses au départ et exclues à la fin. Les 709 observations sont filtrées par mode exact OBSERVE. Les 28 relevés des deux variantes virtuelles sont exclus. Les tables de protection, de cycles et de santé sont rapprochées des événements `market_indicators_v2`, `market_plan_cycle`, `openai_request_activity` et `ig.demo.cfd_catalogue.v1`. Les identifiants de compte, références d’ordre et secrets ne sont pas nécessaires. Le rapport distingue ce que la projection permet de rejouer de ce qu’elle ne peut plus prouver.
