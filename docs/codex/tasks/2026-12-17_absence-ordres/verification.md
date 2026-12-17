# Pourquoi aucun ordre automatique n’est parti le 17 décembre 2026

Sur la plage du **17 décembre de 16 h 27 min 12 s à 20 h 45, heure de Paris**, la DÉMO a produit 980 évaluations d’achat ou de vente sur les quatre contrats favoris. Le Scanner en a classé 221 à surveiller et 759 sans suite. Il n’a sélectionné aucun candidat. Le journal de l’espace de travail contient zéro proposition et le journal IG zéro tentative sur cette plage. Les opérations France 40 antérieures ne sont pas incluses.

## Mesures du journal local avant correction

| Favori et contrat | Achat | Vente | Coût absent | Contexte absent | Meilleur score global |
|---|---:|---:|---:|---:|---:|
| US Tech 100 · IX.D.NASDAQ.IEN.IP | 184 | 78 | 262 | 0 | Indisponible |
| Or Spot · CS.D.CFEGOLD.CEF.IP | 196 | 51 | 247 | 247 | Indisponible |
| France 40 · IX.D.CAC.IMF.IP | 124 | 110 | 0 | 13 | 72,06 |
| Pétrole US · EN.D.CL.FWE3.IP | 128 | 109 | 237 | 237 | Indisponible |

Une évaluation correspond à une stratégie et une clôture. Plusieurs stratégies peuvent réagir à la même minute. Les causes se recoupent. Le risque de marché est renseigné dans ces évaluations. La vérification finale du risque du ticket et de la capacité du portefeuille vient plus tard, après la sélection.

- **France 40**. Sur les 64 meilleurs scores, la composante technique vaut 100, le ratio gain/risque 50, le risque de marché 75, les coûts 0 et la qualité 100. Avec les poids enregistrés et la veille neutre, le calcul donne (30 × 100 + 20 × 50 + 15 × 75 + 10 × 0 + 10 × 100) / 85 = 72,06. Le seuil reste 75. Les frais estimés, spread compris, représentaient de 21,31 % à 98,61 % du gain brut visé. Au-dessus de 20 %, cette composante vaut zéro.
- **Nasdaq et or**. Le journal contient le spread et la valeur du point en USD. Il ne contient aucun coût complet ni cours de change retenu dans ces calculs. Le journal du catalogue donne un lot de sept fiches sur sept, sans seconde lecture de paire identifiée. L’ancienne version écartait les erreurs de qualification sans conserver le champ en cause. La cause exacte côté contrat ou change ne peut pas être reconstituée.
- **Or**. La classe analytique Forex empêchait ce marché d’utiliser la veille neutre des matières premières. La correction est limitée à la référence Or Spot au comptant. Le type IG original reste celui utilisé pour le contrat et les commissions. Une fiche classée CURRENCIES ne reçoit donc pas automatiquement le tarif des matières premières.
- **Pétrole**. La valeur du point manque et le contexte reste non qualifié. Même en isolant uniquement le spread, il représente entre 34,31 % et 69,40 % du gain brut. La résolution du contrat ne garantit pas à elle seule une candidature.

Le [rapport complet](session.json) couvre les sept EPIC analysés, soit 1 723 évaluations directionnelles avec les trois autres références. Les 23 plans consultatifs distincts ayant atteint l’état actif se répartissent entre or (8), Nasdaq IFD (6), France 40 (4), Allemagne 40 (4) et pétrole UEF (1). Les références IFD et UEF diffèrent des favoris IEN et FWE3. Aucun de ces plans ne déclenche directement une ouverture chez IG. Le circuit automatique utilise le classement du Scanner et vérifie le contrat exact.

## Rejeu contrôlé du Nasdaq

Le [script de rejeu](rejeu_nasdaq.py) recalcule les 262 résultats d’origine avec le moteur de production et vérifie qu’ils correspondent au journal. Il remplace ensuite uniquement la composante de coût indisponible. Les signaux, niveaux, spreads, poids, autres composantes, veto et seuils demeurent identiques. La fiche de test a une quantité minimale de 0,50, une valeur de 1,00 USD par point et une échéance au comptant. La paire EUR/USD est fictive, 1,034 à la vente et 1,035 à l’achat. L’estimateur DÉMO existant utilise la zone d’entrée pour vérifier le notionnel. Les conditions tarifaires et le change historiques demeurent inconnus.

| Calcul | Sans suite | À surveiller | Candidats |
|---|---:|---:|---:|
| Composantes du journal | 262 | 0 | 0 |
| Avec coût simulé | 0 | 160 | 102 |

Les [102 candidatures simulées](rejeu_nasdaq.json) se répartissent sur 57 minutes. Elles montrent que l’absence du coût suffit à empêcher la sélection sur ce jeu de données. Le rejeu s’arrête au classement. Il ne prédit ni le nombre d’ordres ni la performance. Aucune proposition rétroactive n’a été injectée dans l’application.

## Correctif et vérifications

Le catalogue et le ticket reconnaissent les variantes numériques 1, 1.0 et 1.00 pour une unité de cotation non redimensionnée sur les contrats indiciels et de matières premières. Certaines écritures par baril et par once troy sont aussi comprises. Le facteur d’échelle doit toujours être cohérent. Un défaut d’unité de prix peut désormais laisser la découverte de la paire se faire lorsque la devise native est vérifiée. Le contrat reste bloqué tant que sa valorisation est inconnue. Les réponses détaillées et les données de flux sont contrôlées séparément. Les champs sont décrits dans la [fiche de marché IG](https://labs.ig.com/reference/markets-epic.html). Les variantes de texte testées sont des exemples synthétiques. Le [barème IG France](https://www.ig.com/fr/frais-et-commissions) utilisé par l’estimateur DÉMO reste inchangé.

La colonne **Situation** affiche les blocages en rouge, les scores sous le seuil en orange et les précisions au survol ou dans le panneau d’analyse. La ligne d’exécution du favori est prioritaire sur la référence du marché. Le journal des nouvelles évaluations conserve les codes de blocage. Les anciennes données restent intactes.

![Exemples dans l’espace de travail avec données de test](situation-fictive.png)

- [2 116 tests réussis](tests.txt) dont 37 tests d’intégration. Les processus de test ont bloqué les connexions externes et relevé zéro tentative. Ruff et le contrôle des espaces Git sont passés.
- [Scénarios automatiques](../../../../tests/unit/test_scanner_exact_cfd.py) avec catalogue fictif, qualification du contrat, cotation et conversion, bougies M1, contexte, Scanner puis courtier simulé. Le Nasdaq et l’or donnent un achat simulé, le pétrole une vente simulée. La seconde évaluation ne double pas la position. La perte du change ou une révocation empêchent l’ouverture.
- [Contrôles du change](../../../../tests/unit/test_workspace_cfd_price_scope.py), [classement de l’or](../../../../tests/unit/test_spot_gold_reference.py) et [affichage des motifs](../../../../tests/unit/test_workspace_scanner_readiness.py).
- Aucun ordre IG, aucune requête IA ni changement de préférences, clés ou seuils. L’application déjà ouverte est restée en service. Les formats réels des prochaines fiches et le flux de change doivent encore être observés après redémarrage.

## Reproduire en PowerShell depuis la racine du projet

```powershell
.\.venv\Scripts\python.exe scripts/diagnose_scanner_session.py --start 2026-12-17T15:27:12Z --end 2026-12-17T19:45:00Z --environment demo --account-currency EUR
.\.venv\Scripts\python.exe docs/codex/tasks/2026-12-17_absence-ordres/rejeu_nasdaq.py
.\.venv\Scripts\python.exe scripts/verify_daily_workspace.py --all --out .codex_artifacts/diagnostic-rejeu
```

Les deux premières commandes exigent le journal local de cette session et l’ouvrent en lecture seule. La troisième travaille sur des données de test.
