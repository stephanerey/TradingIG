# Vérification

## Tests exécutés

- `pytest tests/unit/test_paper_session.py tests/unit/test_gui_v2_paper_session_controller.py -q`
  → 21 tests réussis.
- `pytest tests/unit/test_ticket_view.py tests/unit/test_ui_shell.py -q`
  → 93 tests réussis.
- Campagne ciblée preuve/persistance/journal → 114 tests réussis.
- `pytest tests/unit -q --ignore=tests/unit/test_gui_v2_selected_market_stream.py`
  → 759 tests réussis en 63,34 s.
- `python -m ruff check <fichiers Python modifiés>` → aucun défaut.
- `python -m compileall -q src` → réussi.
- `git diff --check` → réussi ; seuls les avertissements Git LF/CRLF Windows
  attendus sont affichés.
- `pytest tests/unit -q --ignore=tests/unit/test_gui_v2_selected_market_stream.py`
  après extension complète R10 → 778 tests réussis en 62,94 s.
- `pytest tests/unit/test_gui_v2_selected_market_stream.py -q`
  → 25 tests GUI/stream réussis isolément en 1,42 s ; la couverture unitaire
  cumulée atteint ainsi 803 tests réussis.
- `pytest tests/replay tests/integration -q` → 1 test réussi.
- `ruff check src tests` → aucun défaut.
- Les tests ciblés contexte historique, expériences, ordres conditionnels et
  session de simulation → 30 tests réussis.

## Limites de la campagne

- `test_gui_v2_selected_market_stream.py` reste séparé de la campagne monolithique :
  sur Windows, le teardown PyQt/Lightstreamer peut produire des exceptions COM
  parasites. Sa campagne isolée complète passe néanmoins (25/25).
- Des messages COM Windows ont aussi été imprimés pendant certains tests GUI, sans
  échec de test ni code de sortie non nul.
- Aucun ordre IG n'a été créé, aucune capacité LIVE/AUTO n'a été activée et aucun
  test réseau payant n'a été lancé.

## Validation humaine groupée restante

1. Redémarrer l'application et confirmer que les marchés suivis retrouvent leur
   historique M1 clôturé dans le même compte/environnement, sans mélange DEMO/LIVE.
2. Vérifier qu'un changement de compte, environnement ou produit invalide la preuve
   de prix et impose une nouvelle cotation fraîche.
3. En mode Simulation, préparer puis ouvrir localement une position DEMO et vérifier
   dans le journal la source, l'heure et le périmètre de la preuve ; aucun ordre IG
   ne doit apparaître.
4. Répéter uniquement la lecture/hydratation sur LIVE, toujours en Simulation, sans
   ouvrir de capacité d'exécution broker.
5. Laisser tourner une session longue et confirmer que les indisponibilités
   techniques répétées ne noient plus les transitions et signaux utiles.
6. Créer en Simulation un ordre conditionnel logiciel, sauvegarder, redémarrer,
   restaurer et confirmer qu'il reste armé mais exige une nouvelle observation
   avant confirmation.
7. Ouvrir une position locale de quantité supérieure à un, effectuer une clôture
   partielle puis totale et contrôler quantité, frais et PnL après restauration.
8. Comparer un replay `EX_POST_DISCOVERY` et `POINT_IN_TIME_REPLAY` sur le même
   dataset : aucune donnée future ne doit apparaître et l'ex-post doit rester une
   hypothèse.
9. Vérifier dans Diagnostics/History/Strategy Lab les gaps, versions de dataset,
   incertitudes et statuts de candidats, puis redémarrer sans doublons.
10. Vérifier un contexte macro aligné, conflictuel, expiré et absent : les trois
    derniers cas doivent rester `WAIT`/inconnus et ne jamais autoriser un ordre.
11. Contrôler la lisibilité en français et anglais, à 100 % et 125 % de mise à
    l'échelle, ainsi que la fluidité pendant une session longue.

