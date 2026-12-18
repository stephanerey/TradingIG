# TradingIG · correction du Scanner DÉMO et des simulations du 18 décembre 2026

**Les quatre contrats suivis sont reconnus dans le rejeu.** L'or et le Nasdaq ont en commun une devise USD unique que le catalogue ne marque pas par défaut. La fiche du change annonce aussi un facteur de 10 000 alors que ses cours REST sont déjà décimaux. Le traitement précédent rejetait cette combinaison. En DÉMO, le nouveau contrôle attend que PRICE confirme l'échelle et fournisse un couple EUR/USD récent. Ce dernier point reste à vérifier en séance après relance.

> Cette recette précède la [surveillance de nuit](surveillance-20261218.md) et le [contrôle après relance](../../../TradingIG_Diagnostic_20261218.md). Le journal du matin confirme la prise en compte du change sur les deux favoris en USD.

## Périmètre et méthode

Horaires de Paris, UTC+1. Lecture locale SQLite en mode lecture seule, sans redémarrage du processus de l'utilisateur. Aucun envoi à IG, aucune demande IA, aucun changement de compte, de préférence, de permission, de seuil ou de stratégie. Les essais de préparation emploient un faux courtier qui refuse toute méthode autre que GET. Le journal de test est temporaire.

- De minuit à 01 h 14 min 27 s, les quatre favoris comptent 642 évaluations, dont 219 directionnelles et zéro candidature. Il y a 77 directions sur IEN, 55 sur l'or, 60 sur France 40 et 27 sur FWE3. Les fiches du catalogue et les séries PRICE de la session suivante n'étaient pas archivées dans cette période. Aucun prix ni contrat ultérieur n'y a été injecté.
- De **01 h 14 min 27 s à 01 h 47 exclue**, sept fiches publiques des quatre contrats sont disponibles, puis une fiche de change à 01 h 14 min 44 s. [Résultats complets](controle-0147.json). Le [rapport de la première fenêtre](rejeu.md) et [ses données](rejeu.json) s'arrêtent à 01 h 38, avant les signaux du Nasdaq. Les deux fenêtres se recouvrent.
- Le contrôle reproduit les 67 classements directionnels historiques puis recalcule leur composante de coût avec les fiches déjà reçues, le spread du signal et les contrôles de commission. La base ne conserve aucun cours PRICE EUR/USD pour cet intervalle. **1,034 / 1,035 est un change fictif de test**, jamais écrit dans l'application. La fiche REST du change sert à contrôler les unités uniquement. Sans les deux ticks du contrat, le contrôle du notionnel du Scanner utilise la borne d'entrée BID et le spread archivé. Le contrôle complémentaire ci-dessous repart des clôtures.

## Résultats du Scanner

Les 192 évaluations comprennent 125 signaux sans direction. Les 180 contrôles sautés pour historique insuffisant sont comptés à part. Toutes les directions classées ont une veille neutre. Un même mouvement peut être détecté par plusieurs stratégies. Les trois colonnes de contrôle portent sur les seules évaluations directionnelles.

| Favori DÉMO | Évaluations | Directions / minutes distinctes | Avant | Candidat | Surveillance | Refus | Meilleure note de contrôle |
|---|---:|---:|---|---:|---:|---:|---:|
| Or Spot CEF | 96 | 36 / 29 | 36 refus | 0 | 36 | 0 | 72,06 |
| Nasdaq IEN | 33 | 11 / 9 | 11 refus | 4 | 7 | 0 | 77,94 |
| France 40 IMF | 30 | 9 / 7 | 8 surveillances, 1 refus | 0 | 8 | 1 | 72,06 |
| Pétrole FWE3 | 33 | 11 / 9 | 11 refus | 0 | 10 | 1 | 72,06 |

Seuil de candidature inchangé à 75. Pour France 40, les frais étaient déjà qualifiés. Le statut initial OFFLINE et la minute de 01 h 17 manquante sont documentés dans le [premier relevé](rejeu.md). Aucun trou n'a été comblé artificiellement. Sur le pétrole, la vérification porte précisément sur l'échéance JAN-27 et l'unité d'un cent par baril. Un changement d'échéance ou de spécification impose une nouvelle qualification du produit.

### Nasdaq · de la bougie à la préparation

Le [test de rejeu des minutes IEN](../../../../tests/unit/test_demo_night_pricing.py) réinjecte séparément les 24 puis 25 bougies PRICE complètes, en BID, du contrat suivi. Les bougies sont translatées sur l'horloge de test, sans utilisation de la bougie suivante. Le flux contient 13 652 observations appariées sur 31 minutes complètes dans la fenêtre étendue. Aucune bougie de la référence IFD n'est substituée. La première minute partielle du graphique d'origine n'existe pas dans l'archive PRICE, ce qui décale légèrement les bornes. La veille neutre et le change sont contrôlés.

| Heure | BID / ASK à la clôture PRICE | Haut de zone archivé | Haut de zone recalculé | Décision au prix de clôture |
|---|---|---:|---:|---|
| 01 h 39 | 27 189,20 / 27 191,70 | 27 190,50 | 27 190,53 | Achat hors zone |
| 01 h 40 | 27 191,50 / 27 194,00 | 27 192,78 | 27 192,80 | Achat hors zone |

Dans les deux calculs, `pullback` et `trend_follow` atteignent 77,94 aux deux minutes. Le prix d'achat est supérieur à la borne de chaque zone. Les quatre préparations ont renvoyé `outside_entry` aux cours de clôture. L'essai positif distinct simule un retour de l'ASK au centre de la zone avec le même spread de 2,50 points. La préparation réussit sur les deux fenêtres avec une taille de 0,20, puis s'arrête avant l'envoi. Le test ne prouve ni le retour réel du cours dans la zone ni une exécution durant la nuit.

### Or · circuit indépendant des Plans

Huit activations de **deux plans d'achat** ont été bloquées par `CFD_UNVERIFIED`. L'un provient de l'IA et l'autre du moteur technique. Après correction, l'archive seule ne fournit pas le portefeuille. Les huit contrôles sans taux ou sans estimations restent bloqués. Avec un portefeuille fictif de 10 000,00 EUR, le change de test, 0,10 point de glissement par côté et 0,25 de financement par unité, huit réévaluations indépendantes acceptent un brouillon. Le premier donne une taille de 0,10, une entrée à 3 689,39, un stop à 3 683,38, une cible à 3 697,88, une perte estimée de 0,62 EUR et un gain estimé de 0,78 EUR. [Détail des huit passages](rejeu.md). Ces résultats conditionnels ne se cumulent pas.

Les estimations de glissement et de financement sont actuellement vides dans **Paramètres → Plans · coûts estimés pour la simulation CFD**. Cela empêche de chiffrer les brouillons locaux des Plans. Le Scanner utilise son propre circuit, indépendant de ces deux champs. Le contrôle sur le pétrole a aussi vérifié qu'un essai fictif dépassant le budget conserve son refus de risque.

## Fichiers et vérifications

- [Catalogue et qualification du contrat](../../../../src/trading_ig_assistant/adapters/ig_manual_demo.py#L174), [normalisation EUR/USD](../../../../src/trading_ig_assistant/app/projections/cfd_fx_quote.py#L73) et [contrôle de la session PRICE](../../../../src/trading_ig_assistant/app/runtime/trading_runtime.py#L421). Les variantes DÉMO exigent un contrat précis et des unités cohérentes. Les cotations périmées, retardées ou d'une autre session sont rejetées.
- [Coûts du Scanner](../../../../src/trading_ig_assistant/app/qt_scanner_session_controller.py#L485), [commission](../../../../src/trading_ig_assistant/services/cfd_commission.py) et [préparation](../../../../src/trading_ig_assistant/services/manual_demo_execution.py#L759). Un montant configuré reste prioritaire. L'estimation sans commission distincte conserve le contrôle du minimum de 300,00 EUR et le spread. À la préparation, le contrôle inclut aussi le stop et la cible. Les conventions utilisées s'appuient sur les [frais IG France](https://www.ig.com/fr/frais-et-commissions), les [conditions des matières premières](https://www.ig.com/fr/portail-d-aide/articles/839569-quelles-sont-les-conditions-de-trading-d-ig-sur-les-matieres-premieres) et les [contrats à échéance](https://www.ig.com/fr/portail-d-aide/articles/839564-quels-sont-les-frais-appliques-aux-contrats-futures-ou-a-terme). Le coût réel dépend des conditions du compte.
- [Entrées des Plans](../../../../src/trading_ig_assistant/app/projections/market_plan_inputs.py#L369), [conversion](../../../../src/trading_ig_assistant/services/market_plan_service.py#L530), [simulation](../../../../src/trading_ig_assistant/services/market_plan_simulation.py) et [motif présenté](../../../../src/trading_ig_assistant/ui/pages/plan_evidence.py). Le change est contrôlé à l'instant de l'évaluation. Les pertes et les gains prennent les côtés opposés et la provision de conversion standard déjà utilisée par le Scanner. Le journal de simulation conserve les cours de conversion utilisés.

Depuis la racine du dépôt sous PowerShell, les deux premières commandes Python relisent la base existante. Les tests fonctionnent avec leurs propres données, y compris les 25 minutes anonymisées IEN.

```powershell
$env:PYTHONPATH = "$PWD\src"
$env:PYTHONUTF8 = "1"
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
.\.venv\Scripts\python.exe -B -m scripts.replay_demo_night
.\.venv\Scripts\python.exe -B -m scripts.replay_demo_night --extended
.\.venv\Scripts\python.exe scripts/verify_daily_workspace.py --worker tests/unit/test_demo_night_pricing.py tests/unit/test_demo_night_cfd_details.py tests/unit/test_replay_demo_night.py tests/unit/test_cfd_fx_quote.py tests/unit/test_workspace_cfd_price_scope.py
```

## Bilan de la recette

**2 243 tests réussis**, dont 41 intégrations, avec `scripts/verify_daily_workspace.py --all`. Les 11 processus ont chacun signalé zéro tentative réseau Python. Le test Qt retiré de la passe hors écran a réussi dans son processus Windows séparé. Ruff sur les sources, les tests et le script de rejeu, ainsi que `git diff --check`, ont réussi. Les deux rejeux recalculés donnent les mêmes objets JSON que les pièces jointes.

Lors de cette première recette, l'application de l'utilisateur n'avait pas encore été relancée. Le couple PRICE EUR/USD et son échelle restaient à confirmer. La configuration enregistrée autorise le mode automatique. Les validations de cet essai se sont arrêtées à la préparation des tickets.


## Surveillance à partir de 01 h 55 · seconde correction

La nouvelle session a confirmé que les frais et la devise du contrat d'or sont identifiés, mais a conservé le motif `CFD_FX_INCOMPATIBLE`. Pendant la surveillance autorisée, une lecture directe de PRICE sur le seul environnement DÉMO a reçu un instantané suivi de 14 mises à jour EUR/USD complètes, fraîches et décimales. Le champ DELAY est nul sur les 15 lectures. Un second instantané a confirmé le statut DEAL complété d'espaces. La sonde a utilisé l'adaptateur IG en lecture seule et s'est déconnectée. Les tests applicatifs restent hors ligne.

[Le contrôle de délai](../../../../src/trading_ig_assistant/app/runtime/trading_runtime.py#L135) traite désormais cette omission sur le profil exact EUR/USD DÉMO à délai REST nul, avec compte EUR, devise USD et état DEAL. La fraîcheur, le prix double, le statut, l'environnement et l'échelle restent vérifiés. Un indicateur explicite de retard, un état suspendu, un instantané ou un prix périmé restent refusés. Les [tests du flux](../../../../tests/unit/test_workspace_cfd_price_scope.py#L408) et le [rejeu Nasdaq](../../../../tests/unit/test_demo_night_pricing.py) couvrent le format observé.

La suite ciblée a passé 347 tests sans tentative réseau. Ruff et la vérification du diff ont réussi. Cette seconde correction attend la relance de l'application. Windows s'est verrouillé après la connexion de 01 h 55. La surveillance poursuit les relevés locaux.
