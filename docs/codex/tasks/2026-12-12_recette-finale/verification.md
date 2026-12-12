# Recette finale TradingIG

## Lancement de l’application

Depuis PowerShell, pour la recette en simulation et IG DEMO.

```powershell
Set-Location 'E:\PLDesign\IG_trading'
.\.venv\Scripts\python.exe -m trading_ig_assistant.main gui --ui v2
```

Le parcours d’ordre réel du pilote LIVE est accessible avec un
lancement dédié.

```powershell
Set-Location 'E:\PLDesign\IG_trading'
.\.venv\Scripts\python.exe -m trading_ig_assistant.main gui --ui v2 --enable-live-manual
```

Le lancement dédié donne accès au panneau LIVE du CFD France 40 EUR.
L’armement des ouvertures se fait par compte et session. Toute mutation
demande ensuite une confirmation individuelle identifiant le compte réel.

## Couverture de la recette

| Parcours | Preuve locale | Reste à vérifier |
|---|---|---|
| Scanner, calendrier et dashboard de simulation | Tests de report, de réévaluation, de confirmation et du journal | Scénario sur les archives et cotations de la session |
| Strategy Lab et post-mortem | Replays déterministes, fenêtres indépendantes, exports et smoke Qt sur SQLite temporaire | Comparaison hors échantillon et validation financière sur les archives retenues |
| Veille et surprise PIB | Couverture, retard, provenance du consensus et publications X sur réponses fictives | Continuité des sources en séance et connexion X avec un compte habilité |
| CFD et ordres en attente DEMO ou LIVE | Transport fictif, vérification du compte, changement de stop, clôture, ordres STOP/LIMIT et réconciliation | Acceptation broker et observation des déclenchements au marché ouvert |
| Barrières et KO | Lecture des métadonnées et séparation des comptes | Documentation IG de sélection du KO à l’envoi |

### Contrôles effectués

- **1 352 tests réussis** sous Windows. La campagne se répartit en
  1 295 tests unitaires, 30 tests d’intégration et du flux de l’instrument
  sélectionné, puis 27 tests du panneau manuel.
- Ruff, compilation Python, `git diff --check` et les deux contrôles
  du projet SR Method 4.1 passent.
- Interface Qt native à 100 % et 125 % pour le ticket LIVE et le dialogue
  de confirmation, avec un compte fictif. Le dialogue identifie le compte
  réel et sélectionne **Annuler** par défaut. Les tests exercent FR et EN.
- Une tentative groupée avec le moteur Qt `offscreen` forcé a rencontré
  un plantage natif dans un test du dialogue. Le même groupe passe avec
  Qt Windows natif. Les groupes ci-dessus utilisent ce moteur.
- Les données, l’acceptation d’un ordre authentifié et les performances
  en conditions réelles relèvent des essais de recette.
  [Précontrôle LIVE](live-final-preflight.md)
  [Vérification de la veille](market-watch-verification.md)

## Parcours à vérifier en séance

1. Refaire le scénario de collecte en continu et après reconnexion.
   Vérifier les bougies M1, les interruptions et les horodatages de veille.
2. Observer, sur un signal Scanner, la mise en attente avant une
   annonce et la réévaluation après celle-ci. Retrouver la décision,
   les détails de risque et l’historique après relance.
3. Ouvrir le Strategy Lab depuis Diagnostics, choisir **Historique M1 ·
   Fenêtres séparées** et une plage sur plusieurs séances, puis comparer
   les variantes à coûts communs. Ouvrir **Détails de l’analyse** pour
   vérifier la couverture des fenêtres et l’échantillon hors réglage.
4. Sur IG DEMO, vérifier la vente au marché, le resserrement du stop,
   la limite et la clôture. Vérifier ensuite création, modification,
   déclenchement et annulation d’ordres en attente.
5. Vérifier le lancement normal en lecture seule LIVE. Dans le
   lancement dédié, contrôler le compte, le ticket et l’annulation
   par défaut. Toute confirmation effective constitue un ordre réel.
6. Vérifier les métadonnées Barrière sur un contrat exact dans le
   compte choisi. La recette de soumission Barrière dépend du contrat IG.

Les interruptions sans calendrier de fermeture attesté sont indiquées
comme non qualifiées. Le post-mortem conserve les motifs des propositions
écartées dont les paramètres historiques sont incomplets et indique
l’impossibilité de mesurer leur résultat.

Les éléments de recette R10 et R11 restent regroupés avec ce lot.
[Recette R11](../2026-12-10_suite-r11/verification.md)
[Recette des ordres en attente](../2026-12-10_demo-ko-ordres/verification.md)
