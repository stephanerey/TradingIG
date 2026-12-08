# Vérification R11

## Baseline environnement

- `python --version` : Python 3.12.8.
- `python -m pip check` : aucune dépendance cassée.
- imports PyQt5, PyQtGraph, keyring, Lightstreamer et package : réussis.
- `pytest tests/unit -q --ignore=tests/unit/test_gui_v2_selected_market_stream.py`
  : 778 réussis en 43,57 s.
- `pytest tests/unit/test_gui_v2_selected_market_stream.py -q` : 25 réussis en
  1,24 s.
- `pytest tests/replay tests/integration -q` : 1 réussi en 0,04 s.
- `ruff check src tests` : réussi.
- `compileall -q src` et `git diff --check` : réussis.

## Vérification du lot R11-01

- Campagne ciblée stockage/recherche/replay : 38 tests réussis en 0,69 s.
- Campagne unitaire principale : 785 tests réussis en 37,67 s.
- Suite GUI/Lightstreamer isolée : 25 tests réussis en 1,03 s.
- Replay/intégration : 1 test réussi en 0,03 s.
- `ruff check src tests`, `compileall -q src` et `git diff --check` : réussis.
- Smoke Windows GUI V2 sans credentials : Dashboard, Scanner, Valeurs suivies,
  Positions, Historique/Strategy Lab, Diagnostics et Paramètres ouverts ; aucun
  ordre, aucune connexion IG et aucun appel IA déclenchés.
- SQLite runtime locale neuve : `PRAGMA quick_check = ok`, `user_version = 7`.
- Commit R11-01A `1d5adcdc138eb9ac434918eace1642374b643bbe` publié sur
  `origin/docs/gui-v2-prd` ; le HEAD distant a été relu et correspond exactement.

## Limites restantes

- R11-01A qualifie le dataset mais ne lance pas encore le cycle complet d'une
  stratégie jusqu'au fill/sortie Paper.
- Strategy Lab demeure en lecture seule dans la GUI ; sélecteurs, progression,
  annulation, comparaison et export restent à implémenter.
- Les validations humaines R10 marché ouvert, long-run, DPI et financières restent
  inchangées.
