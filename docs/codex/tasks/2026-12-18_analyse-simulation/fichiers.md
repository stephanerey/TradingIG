# Fichiers du lot du 18 décembre 2026

Chemins relatifs à la racine du dépôt. M indique une modification et A un ajout local.

## Application (41)

- M `src/trading_ig_assistant/adapters/ig_manual_demo.py`
- M `src/trading_ig_assistant/adapters/openai_market_context.py`
- M `src/trading_ig_assistant/adapters/openai_market_plans.py`
- M `src/trading_ig_assistant/app/projections/catalogue.py`
- A `src/trading_ig_assistant/app/projections/market_plan_history.py`
- M `src/trading_ig_assistant/app/projections/market_plan_inputs.py`
- M `src/trading_ig_assistant/app/projections/market_plan_recommendation.py`
- A `src/trading_ig_assistant/app/projections/plan_evidence.py`
- M `src/trading_ig_assistant/app/projections/scanner.py`
- M `src/trading_ig_assistant/app/projections/scanner_assisted_news.py`
- M `src/trading_ig_assistant/app/projections/scanner_projection.py`
- M `src/trading_ig_assistant/app/projections/workspace_scanner_readiness.py`
- M `src/trading_ig_assistant/app/qt_catalogue_controller.py`
- M `src/trading_ig_assistant/app/qt_market_plans_controller.py`
- M `src/trading_ig_assistant/app/qt_market_stream_controller.py`
- M `src/trading_ig_assistant/app/qt_market_watch_controller.py`
- M `src/trading_ig_assistant/app/qt_scanner_session_controller.py`
- M `src/trading_ig_assistant/app/qt_technical_journal.py`
- M `src/trading_ig_assistant/app/runtime/trading_runtime.py`
- M `src/trading_ig_assistant/domain/market_navigation.py`
- M `src/trading_ig_assistant/domain/market_plans.py`
- M `src/trading_ig_assistant/domain/trading_preferences.py`
- A `src/trading_ig_assistant/services/cfd_catalogue_evidence.py`
- A `src/trading_ig_assistant/services/historical_timeframe_comparison.py`
- M `src/trading_ig_assistant/services/market_news_automation.py`
- M `src/trading_ig_assistant/services/market_plan_journal.py`
- M `src/trading_ig_assistant/services/market_plan_service.py`
- M `src/trading_ig_assistant/services/market_plan_simulation.py`
- M `src/trading_ig_assistant/services/market_watch_service.py`
- A `src/trading_ig_assistant/services/price_minute_archive.py`
- M `src/trading_ig_assistant/services/scanner_runtime_batch_service.py`
- M `src/trading_ig_assistant/services/technical_research_journal.py`
- M `src/trading_ig_assistant/ui/i18n/catalogs.py`
- M `src/trading_ig_assistant/ui/pages/automation_settings_panel.py`
- M `src/trading_ig_assistant/ui/pages/daily_workspace.py`
- M `src/trading_ig_assistant/ui/pages/market_plans_panel.py`
- M `src/trading_ig_assistant/ui/pages/market_plans_presenter.py`
- A `src/trading_ig_assistant/ui/pages/plan_evidence.py`
- M `src/trading_ig_assistant/ui/pages/trading_workspace_presenter.py`
- M `src/trading_ig_assistant/ui/shell/main_window_v2.py`
- M `src/trading_ig_assistant/ui/shell/trading_workspace_binding.py`

## Rejeux et contrôle (5)

- M `scripts/diagnose_scanner_session.py`
- A `scripts/replay_analysis_cases.py`
- A `scripts/replay_plan_activations.py`
- A `scripts/replay_price_minutes.py`
- A `scripts/replay_timeframes.py`

## Tests (17)

- M `tests/integration/test_market_plans_cycle.py`
- M `tests/integration/test_market_plans_five.py`
- A `tests/unit/test_cfd_catalogue_evidence.py`
- A `tests/unit/test_demo_price_minute_archive.py`
- M `tests/unit/test_gui_daily_market_context.py`
- A `tests/unit/test_historical_timeframe_comparison.py`
- M `tests/unit/test_market_news_automation.py`
- M `tests/unit/test_market_plan_inputs.py`
- M `tests/unit/test_market_plan_preferences.py`
- M `tests/unit/test_market_plan_service.py`
- A `tests/unit/test_market_plan_zone_validity.py`
- M `tests/unit/test_openai_market_plans.py`
- A `tests/unit/test_plan_activations.py`
- A `tests/unit/test_plan_evidence.py`
- M `tests/unit/test_qt_market_plans_controller.py`
- A `tests/unit/test_replay_analysis_archives.py`
- M `tests/unit/test_scanner_exact_cfd.py`

## Reprise et carte du dépôt (3)

- M `docs/CURRENT_STATE.md`
- M `docs/codex/CODEBASE_MAP.generated.md`
- M `docs/codex/CODEBASE_MAP.md`

## Preuves et rapport (22)

- A `docs/codex/tasks/2026-12-18_analyse-simulation/activations.json`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/bureau.png`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/card-france.txt`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/card-fwe3.txt`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/card-gold.txt`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/card-ien.txt`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/cases.json`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/echec-ia.png`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/favourites-panel.png`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/fichiers.md`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/ia.md`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/plans-refus.png`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/price.json`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/replay.md`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/scanner-cfd.json`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/scanner-cfd.md`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/scanner-ien.png`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/simulations.json`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/task_state.yaml`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/tests.txt`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/timeframes.json`
- A `docs/codex/tasks/2026-12-18_analyse-simulation/verification.md`
