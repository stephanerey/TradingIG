# TradingIG v1.0.0 · Diagnostic du 18 décembre 2026

**Après la relance de 08 h 19, le Scanner a chiffré les coûts des 200 évaluations directionnelles des quatre favoris. Aucune n’a atteint le statut de candidat.** Le journal local ne montre aucune proposition ni tentative d’envoi à IG pendant la fenêtre. La cause varie selon le marché.

Le rapport décrit la branche `docs/gui-v2-prd` et les changements depuis [3f8faf93](https://github.com/stephanerey/TradingIG/commit/3f8faf93f0fe82ef53941ab4fae121d9ea4e167d). Les liens relatifs permettent de lire le code et les preuves au même commit que ce document. La publication ne change ni les seuils, ni les stratégies, ni les préférences.

## Ce que montre la session DÉMO du matin

Du 18 décembre à **08 h 19 min 35 s inclus à 09 h 30 exclu**, heure de Paris (UTC+1). Le journal contient 576 calculs sur les quatre contrats exacts, soit 144 par contrat. On dénombre 376 évaluations sans direction et 200 avec direction. Les 240 contrôles sautés pour historique insuffisant, 60 par contrat, sont comptés à part. Le dernier calcul remonte à 09 h 29 dans cette fenêtre. Les quatre séries atteignent chacune 69 minutes consécutives.

| Contrat suivi | Évaluations directionnelles | Minutes distinctes | Sans note Scanner | Surveillance | Refus total dont sans note | Meilleure note | Coûts / gain brut |
|---|---:|---:|---:|---:|---:|---:|---:|
| US Tech 100 · IX.D.NASDAQ.IEN.IP | 52 | 41 | 52 | 0 | 52 | aucune | 10,82 à 14,89 % |
| France 40 · IX.D.CAC.IMF.IP | 45 | 41 | 38 | 0 | 45 | 58,82 | 14,28 à 62,61 % |
| Or Spot · CS.D.CFEGOLD.CEF.IP | 54 | 41 | 0 | 53 | 1 | 72,06 | 26,53 à 40,42 % |
| Pétrole US · EN.D.CL.FWE3.IP | 49 | 45 | 0 | 48 | 1 | 72,06 | 39,75 à 60,21 % |
| **Ensemble** | **200** | | **90** | **101** | **99** | **72,06** | |

[Les 200 lignes du Scanner](codex/tasks/2026-12-18_cfd-nuit/scanner-matin.csv) sont issues des événements `technical_analysis_evaluated`. Une ligne représente une évaluation par stratégie. Plusieurs stratégies peuvent réagir à la même clôture. Les minutes distinctes sont comptées par contrat sur `signal_utc`. Une cellule vide correspond à une valeur absente. La colonne `fx` indique la présence d’un taux de conversion, inutile pour les deux produits en EUR. Les frais unitaires sont exprimés par côté. Le CSV conserve les codes de motif simples, les six notes et leurs poids, le spread et le ratio de coût arrondi. Les horodatages du fichier sont en UTC.

Le [libellé « Scanner bloqué »](../src/trading_ig_assistant/ui/pages/trading_workspace_presenter.py#L121) s’affiche pour une direction assortie de blocages et sans note de classement. Le [calcul de la note](../src/trading_ig_assistant/services/setup_scoring_service.py#L69) exige toutes les composantes. Il manque le contexte dans 90 cas, dont 52 où manque aussi le risque de marché. Sur les neuf autres refus, trois ont un veto de qualité et six restent sous le seuil de surveillance. Le journal des calculs continue d’avancer pendant ces blocages.

### US Tech 100 · un même événement traité différemment

**Journal.** Dans les 52 cas, le calendrier est couvert, aucune source obligatoire du neutre ne manque et les coûts sont calculés. Pourtant les deux motifs `MISSING_CONTEXT` et `MISSING_MARKET_RISK` apparaissent ensemble. Aucune comparaison IA n’est disponible. La technique atteint 100 dans 22 cas. À 09 h 28, le dernier achat détecté obtient 75 en technique et un coût de 12,03 % du gain brut. Il reste sans note globale.

**Reconstitution.** Le rejeu des titres déjà reçus à l’heure de chaque évaluation de veille retrouve 52 fois l’échéance BEA *U.S. International Transactions and Investment Position, 3rd Quarter 2026* prévue à 14 h 30 à Paris. Elle entre dans l’horizon de six heures augmenté de la marge de 30 minutes. Le [calendrier du Scanner](../src/trading_ig_assistant/services/market_sentiment_service.py#L386) la classe à venir et non majeure, d’où un [risque inconnu](../src/trading_ig_assistant/services/market_sentiment_service.py#L448). Sans note directionnelle, [aucune preuve de risque utilisable](../src/trading_ig_assistant/app/projections/scanner_context.py#L180) ne passe. La [qualification du neutre](../src/trading_ig_assistant/app/projections/scanner_assisted_news.py#L197) exige un risque faible ou moyen.

Le [filtre des Plans](../src/trading_ig_assistant/app/projections/market_plan_inputs.py#L338) écarte cette publication. Les quatre révisions IEN ont une veille calme et un risque faible. Le choix de l’échéance est reconstitué par rejeu, car le Scanner ne conserve pas le titre retenu dans chaque ligne de calcul. Il faut distinguer cette divergence de politique d’une panne de collecte.

### France 40 · trois situations successives

1. **De 08 h 42 à 08 h 50**, sept évaluations bénéficient du contexte neutre. Cinq atteignent 58,82, sous le seuil de surveillance de 60. Deux ont un veto pour discontinuité de données et une note de 38,24.
2. **À 08 h 51 min 01 s**, une évaluation perd le contexte avant le retour de l’IA. En rejeu, quatre titres Insee reçus à 08 h 50 min 35 s deviennent pertinents sans contribution directionnelle. Leur présence suffit à [écarter le neutre](../src/trading_ig_assistant/app/projections/scanner_assisted_news.py#L208). Le calendrier retient *Production in construction* à 11 h, avec un risque moyen. Le Scanner dispose bien d’une note de risque.
3. **Après la réponse IA**, 37 évaluations portent `NEUTRAL_WITHHELD`, une comparaison à −30 et une confiance faible. La [validation directionnelle](../src/trading_ig_assistant/app/projections/scanner_assisted_news.py#L268) exige une confiance moyenne et des sources distinctes. La faible confiance suffit à l’écarter. Tant que la note reste valide, [la présence d’une direction non résolue](../src/trading_ig_assistant/app/projections/scanner_assisted_news.py#L96) empêche également d’essayer le neutre. Le retrait de cette seule condition ne prouverait pas que les titres Insee permettent le neutre. À 09 h 29, deux achats techniques à 100 et un coût de 15,72 % restent sans classement.

Le [traitement DÉMO par marché](../src/trading_ig_assistant/app/projections/scanner_assisted_news.py#L112) réserve la qualification directionnelle assistée à son marché pilote, France 40. Pour les autres marchés, cette voie vérifie la neutralité et les directions IA non résolues. Le contexte déterministe a son propre calcul.

### Or et pétrole · pourquoi 100 en technique donne 72,06

Les 103 directions ont un contexte neutre accepté, dont le poids passe à zéro. Exemple observé sur l’or à 09 h 29, également représentatif des meilleures notes du pétrole. Les poids restants totalisent 85.

| Composante | Note | Poids | Produit |
|---|---:|---:|---:|
| Technique | 100 | 30 | 3 000 |
| Contexte neutre | 50 | 0 | 0 |
| Rapport gain / risque | 50 | 20 | 1 000 |
| Risque de marché | 75 | 15 | 1 125 |
| Coût d’exécution | 0 | 10 | 0 |
| Qualité des données | 100 | 10 | 1 000 |

Le calcul donne **6 125 / 85 = 72,06** après arrondi, sous le seuil de candidature de 75. Un coût noté zéro représente ici une pénalisation pour coût élevé. À 09 h 29 sur l’or, le coût estimé absorbe 36,36 % du gain brut. Cette note maximale est celle de la fenêtre étudiée.

## IA, Plans et ordres

- La veille compte 233 lectures. Le journal de l’application contient un appel automatique de veille France 40, `watch_automatic`, modèle `gpt-6-luna`, à 08 h 51 min 25,839 s. Durée de 4,781 s. Les trois traces de départ, réponse et validation concernent ce même appel. Une réponse valide au format attendu peut avoir une confiance insuffisante pour le Scanner.
- À la borne de fin, les dix unités du quota local automatique étaient réservées, dont six pour les Plans. Neuf unités étaient déjà engagées avant la session. Un cycle recherche et synthèse requiert deux unités. Ce compteur local ne donne pas une facture. Voir [l’ordonnancement de la veille](../src/trading_ig_assistant/services/market_news_automation.py#L180) et [la recette IA](codex/tasks/2026-12-18_analyse-simulation/ia.md).
- Le journal brut contient 49 révisions de Plans. Le script attribue 44 révisions à la DÉMO. Il laisse sans attribution d’environnement quatre révisions IEN et une FWE3. Les quatre révisions IEN mentionnées ci-dessus sont identifiées par leur contrat dans le journal brut. Les 14 évaluations de simulation de 08 h 22 min 28 s à 08 h 25 min 18 s concernent **un même plan sur l’or**. Le premier motif est `M5_UNAVAILABLE`. Aucun brouillon local. Dernière révision de plan journalisée à 08 h 31 min 16 s. L’absence de révision ultérieure ne suffit pas à conclure à l’arrêt des calculs.
- Le [circuit de simulation des Plans](../src/trading_ig_assistant/services/market_plan_simulation.py#L132) produit un brouillon local ou une explication. Une activation de plan ou une réponse de veille ne crée pas directement de proposition Scanner. Aucun candidat n’a atteint l’étape de préparation d’ordre dans la fenêtre étudiée.

## Dernières modifications et validations

| Étape | Résultat et preuves |
|---|---|
| Fiches de marché et simulation | [Recette fonctionnelle et captures](codex/tasks/2026-12-18_analyse-simulation/verification.md) et [inventaire de ce lot](codex/tasks/2026-12-18_analyse-simulation/fichiers.md). Séparation des références et des contrats suivis, preuves par fiche, historique, validité de zone, planification IA et explication des refus. Le [contrôle positif](../tests/integration/test_market_plans_five.py) obtient cinq brouillons avec des données et services simulés. Sur le rejeu du 17, 39 premières activations sont bloquées et 17 manquent de preuves. |
| Catalogue DÉMO et chiffrage | [Recette des quatre favoris](codex/tasks/2026-12-18_cfd-nuit/verification.md). Vérification des devises, des commissions, des unités et de l’échéance. Archivage de minutes PRICE distinctes pour IEN et FWE3. Le [rejeu avant 01 h 47](codex/tasks/2026-12-18_cfd-nuit/controle-0147.json) emploie un change fictif explicite. Quatre candidatures Nasdaq sur deux minutes, mais prix d’achat de clôture hors zone. |
| Nuit de 01 h 55 à 07 h 58 | [Relevés de surveillance](codex/tasks/2026-12-18_cfd-nuit/surveillance-20261218.md). Le processus encore chargé refuse le change 827 fois sur or et Nasdaq. 3 303 calculs, 1 225 directions, aucune candidature. Plusieurs interruptions sur France 40. |
| Correction du change et relance | Le [contrôle du flux](../src/trading_ig_assistant/app/runtime/trading_runtime.py#L135) gère l’absence de `DELAY` sur le profil exact EUR/USD DÉMO vérifié, avec délai REST nul et état DEAL. La [qualification de la cotation](../src/trading_ig_assistant/app/projections/cfd_fx_quote.py#L73) conserve les contrôles d’échelle, de simultanéité et de fraîcheur. Après relance, les **106 évaluations directionnelles en USD** ont un change et un coût. Les difficultés résiduelles sont celles du tableau du matin. |
| Vérification avant publication | [Sortie résumée des 11 processus](codex/tasks/2026-12-18_cfd-nuit/tests-publication.txt). **2 243 tests réussis**, dont 41 intégrations, zéro tentative réseau Python interceptée. Le test désélectionné hors écran a été exécuté sous Qt Windows. Ruff a réussi sur les sources, tests et scripts de diagnostic et de rejeu concernés. |

## Vérifier les résultats

Depuis la racine du dépôt avec l’environnement Python du projet, la suite hors ligne se relance ainsi.

```powershell
.\.venv\Scripts\python.exe -u scripts/verify_daily_workspace.py --all --out .codex_artifacts/verification-publication18
```

Le CSV publié permet de vérifier les calculs sans base locale. Le script suivant lit uniquement ce fichier et recalcule chaque note disponible.

```python
import csv
from collections import Counter
from decimal import Decimal
from pathlib import Path

path = Path("docs/codex/tasks/2026-12-18_cfd-nuit/scanner-matin.csv")
with path.open(encoding="utf-8", newline="") as file:
    rows = list(csv.DictReader(file))
assert len(rows) == 200
assert Counter(r["decision"] for r in rows) == {"watch": 101, "no_trade": 99}
assert sum(not r["rank"] for r in rows) == 90
for r in rows:
    weights = {k[:-7]: Decimal(v) for k, v in r.items() if k.endswith("_weight")}
    if any(not r[k] for k in weights):
        assert not r["rank"]
    else:
        score = sum(Decimal(r[k]) * w for k, w in weights.items()) / sum(weights.values())
        assert score.quantize(Decimal("0.01")) == Decimal(r["rank"])
for epic in sorted({r["epic"] for r in rows}):
    part = [r for r in rows if r["epic"] == epic]
    print(epic, len(part), len({r["signal_utc"] for r in part}),
          Counter(r["decision"] for r in part), sum(not r["rank"] for r in part))
```

Pour un diagnostic élargi avec la base locale d’origine, le [script Scanner](../scripts/diagnose_scanner_session.py) accepte cette fenêtre. Il faut restreindre les résultats aux quatre EPIC ci-dessus et aux directions d’achat ou de vente pour comparer les populations.

```powershell
.\.venv\Scripts\python.exe scripts/diagnose_scanner_session.py --start 2026-12-18T07:19:35Z --end 2026-12-18T08:30:00Z --environment demo --account-currency EUR
```

Le [résultat agrégé sur les sept contrats](codex/tasks/2026-12-18_cfd-nuit/scanner-matin-agrege.json) recense 1 008 calculs et 347 évaluations directionnelles, dont 127 achats et 220 ventes. Les 147 directions supplémentaires concernent les références Nasdaq IFD (53), pétrole UEF (45) et Allemagne 40 IFMM (49). Toutes les 147 manquent de coûts. Ces contrats sont distincts des quatre favoris du tableau. Sur les sept contrats réunis, le script trouve zéro candidat, zéro proposition et zéro début d’ordre IG.

La reconstitution du calendrier utilise les métadonnées de veille disponibles à l’instant de chaque analyse, avec exclusion des réceptions ultérieures, la [sélection des événements](../src/trading_ig_assistant/services/market_watch_service.py#L693) et le champ de couverture enregistré. La base privée, les journaux bruts, les identifiants de compte, les clés et les messages complets de l’IA sont exclus. Le CSV permet de contrôler les notes et les motifs. Pour reproduire la sélection des titres, il faut les archives de veille d’origine.

**Limites.** Les constats de session portent sur le journal local DÉMO et les fenêtres indiquées. Aucune consultation de l’historique du courtier pour cette publication, aucun ordre de test, aucun appel payant lancé par le diagnostic. Les contrôles positifs isolés ne démontrent ni l’exécution chez IG ni la rentabilité. L’historique de nuit précède le chargement du dernier correctif. La session du matin constitue le contrôle de ce correctif.

## Points à examiner en priorité

1. Quelle règle commune appliquer à une publication datée que les Plans jugent secondaire et qui laisse le risque du Scanner indéterminé sur le Nasdaq ?
2. Sur France 40, comment séparer un avis faible, un titre pertinent sans direction et une vraie contradiction, puis rendre visible le motif déterminant et l’heure du prochain examen ?
3. À quel endroit du parcours faut-il rapprocher une fiche de Plan, sa simulation et les candidatures Scanner pour expliquer une absence de ticket sans confondre leurs critères ?
