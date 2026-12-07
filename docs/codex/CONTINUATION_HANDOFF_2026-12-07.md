# TradingIG — reprise sur un autre PC

Date du checkpoint : 2026-12-07
Dépôt : `https://github.com/stephanerey/TradingIG`
Branche de continuité : `docs/gui-v2-prd`
Base R10 vérifiée : `9abbd8ed80bec39868964ce913d4a0172932757a`

## État fiable du projet

- R10 est implémentée et testée hors ligne, mais reste
  `implemented_pending_grouped_validation`.
- Baseline R10 documentée : 803 tests unitaires réussis au total, replay/intégration
  réussi et `ruff check src tests` vert.
- Les validations Windows/IG en marché ouvert, les sessions longues, la fidélité
  des hypothèses de fill et la pertinence financière restent humaines.
- AUTO et toute mutation du compte broker sont désactivés. LIVE reste en lecture
  seule ; les opérations de trading sont exclusivement locales en Simulation.
- R11 n'est pas commencée. Son instruction complète est désormais versionnée dans
  `docs/prd/02_tasks/phases/R11_strategy_lab_postmortem_dashboard.md`.

## Ce qui est versionné dans GitHub

- le code source, les tests, les migrations et la documentation SR 4.1 ;
- toute la mémoire de développement utile sous `docs/codex/tasks/` ;
- l'état produit dans `docs/CURRENT_STATE.md` ;
- le prompt R11 complet et le présent document de reprise.

Ne jamais committer la base runtime, les logs, la configuration réelle, les
identifiants IG ou les clés de fournisseurs.

## Données locales privées transportées séparément

L'archive privée suivante a été construite depuis
`%USERPROFILE%\.trading_ig_assistant` avec l'API de sauvegarde SQLite :

- fichier : `TradingIG-runtime-private-2026-12-07.zip` ;
- taille : 62 166 686 octets ;
- SHA-256 : `3ed54bcd85672ee6566e9e6c181a2043548778383168fcd53b439a75be1c528a` ;
- contrôle SQLite : `PRAGMA quick_check` = `ok` ;
- contenu principal : 10 953 bougies, 37 884 évaluations de stratégie,
  134 088 événements de journal, caches locaux et configuration anonymisée.

L'archive ne contient aucun secret ni les logs bruts. Les logs représentaient
environ 1,46 Go et sont redondants avec les tâches/rapports déjà versionnés ; un
inventaire de leurs tailles est conservé dans l'archive. Les secrets restent dans
le Gestionnaire d'identifiants Windows de l'ancien PC et doivent être ressaisis.

## Installation sur le nouveau PC

```powershell
git clone https://github.com/stephanerey/TradingIG.git
cd TradingIG
git switch --track origin/docs/gui-v2-prd
git pull --ff-only

py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[secure-store,dev]"
```

Si la branche locale existe déjà :

```powershell
git switch docs/gui-v2-prd
git pull --ff-only
```

## Restauration privée du runtime

Fermer TradingIG. Extraire l'archive, puis sauvegarder toute base déjà présente
sur le nouveau PC avant de restaurer celle du checkpoint :

```powershell
$runtimeHome = Join-Path $env:USERPROFILE ".trading_ig_assistant"
$restoreRoot = "C:\chemin\vers\TradingIG-runtime-private-2026-12-07"
New-Item -ItemType Directory -Force -Path (Join-Path $runtimeHome "data") | Out-Null

$targetDb = Join-Path $runtimeHome "data\trading_ig_assistant.sqlite"
if (Test-Path -LiteralPath $targetDb) {
    Copy-Item -LiteralPath $targetDb -Destination "$targetDb.before-restore" -Force
}
Copy-Item -LiteralPath (Join-Path $restoreRoot "data\trading_ig_assistant.sqlite") `
    -Destination $targetDb -Force
```

La restauration des caches est facultative : recopier le contenu de
`runtime_files/` sous `%USERPROFILE%\.trading_ig_assistant\` en conservant les
chemins relatifs. `config.sanitized.json` est uniquement une référence : les
identités y sont remplacées par des marqueurs et ce fichier ne doit pas remplacer
directement la configuration active.

Réouvrir ensuite Settings et ressaisir :

- identifiants, mot de passe et clé API IG DEMO/LIVE ;
- clés OpenAI/Tavily ou autres fournisseurs réellement utilisés ;
- toute autre valeur stockée dans le keyring Windows.

## Vérification de reprise

```powershell
python -m pytest tests/unit -q --ignore=tests/unit/test_gui_v2_selected_market_stream.py
python -m pytest tests/unit/test_gui_v2_selected_market_stream.py -q
python -m pytest tests/replay tests/integration -q
python -m ruff check src tests
python -m compileall -q src
git diff --check
trading-ig-assistant gui
```

La suite PyQt/Lightstreamer reste isolée sous Windows à cause d'exceptions COM de
teardown déjà documentées. Un échec nouveau ne doit pas être masqué.

## Codex Cloud et continuité multi-PC

Codex Cloud peut charger le dépôt GitHub dans un environnement isolé et poursuivre
une tâche depuis le web, le desktop ou le mobile. Il convient très bien aux lots
R11 hors ligne, aux tests et à la documentation. Il ne voit pas automatiquement :

- la base SQLite privée de 62 Mo ;
- le Gestionnaire d'identifiants Windows ;
- une session IG/Lightstreamer locale ;
- les validations visuelles réelles PyQt sous Windows.

Ne pas ajouter ces éléments privés au dépôt pour les rendre visibles au cloud. Les
tests cloud doivent utiliser les fixtures déterministes du dépôt. Les validations
IG et Windows restent à exécuter localement.

Une tâche créée dans un environnement Codex Cloud publié peut être continuée sur
les appareils pris en charge. Une conversation Codex locale existante n'est pas
pour autant une source de vérité portable : GitHub et les documents ci-dessus le
sont.

## Prompt de reprise prêt à coller

```text
Reprends le projet TradingIG depuis la branche docs/gui-v2-prd.
Lis AGENTS.md, docs/codex/CONTINUATION_HANDOFF_2026-12-07.md,
docs/CURRENT_STATE.md, docs/codex/tasks/2026-11-14_r10-reliability-history/
et docs/prd/02_tasks/phases/R11_strategy_lab_postmortem_dashboard.md.

Confirme le HEAD et le worktree avant toute modification. R10 reste
implemented_pending_grouped_validation : ne la déclare pas validée et ne touche
pas aux garde-fous LIVE/AUTO. Commence par R11-00 : établis la matrice
déjà présent / incomplet / absent, exécute la baseline hors ligne, puis propose et
implémente le premier lot borné de R11-01 en réutilisant les services R10.

Contraintes : aucun ordre IG réel, aucune mutation broker, aucune donnée future,
aucun secret ou compte réel dans Git, SQLite local et migrations additives,
fixtures déterministes pour le cloud. Conserve la suite PyQt/Lightstreamer Windows
isolée. Mets à jour la mémoire SR 4.1, les tests, les limites et le commit de chaque
lot.
```

## Prochaine décision de développement

L'action normale n'est pas d'attendre les marchés. Le prochain lot est R11-00 puis
R11-01 hors ligne. Les onze validations humaines R10 de
`docs/codex/tasks/2026-11-14_r10-reliability-history/verification.md` seront reprises
en semaine, en parallèle, sans bloquer les fondations Strategy Lab.
