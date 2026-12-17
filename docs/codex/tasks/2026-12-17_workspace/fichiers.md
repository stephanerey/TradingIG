# Périmètre de la deuxième étape

Comparaison du contenu local avant travaux et à la livraison, hors fins de lignes et marque UTF-8. Les fichiers déjà modifiés ou présents localement incluent les travaux de l’étape 1. Le diff Git depuis e040316 englobe les deux étapes. Aucun fichier du moteur, des services, du stockage, des adaptateurs ou des contrôleurs de négociation ne change durant cette étape.

| Fichier | Avant cette étape | Étape 2 |
|---|---|---|
| [src/trading_ig_assistant/app/projections/order_ticket.py](../../../../src/trading_ig_assistant/app/projections/order_ticket.py) | absent | nouveau |
| [src/trading_ig_assistant/app/projections/workspace_scanner_readiness.py](../../../../src/trading_ig_assistant/app/projections/workspace_scanner_readiness.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/chart_view.py](../../../../src/trading_ig_assistant/ui/chart_view.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/i18n/catalogs.py](../../../../src/trading_ig_assistant/ui/i18n/catalogs.py) | déjà modifié localement | adapté |
| [src/trading_ig_assistant/ui/models/market_selection.py](../../../../src/trading_ig_assistant/ui/models/market_selection.py) | absent | nouveau |
| [src/trading_ig_assistant/ui/pages/daily_workspace.py](../../../../src/trading_ig_assistant/ui/pages/daily_workspace.py) | absent | nouveau |
| [src/trading_ig_assistant/ui/pages/demo_barrier_panel.py](../../../../src/trading_ig_assistant/ui/pages/demo_barrier_panel.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/diagnostics_page.py](../../../../src/trading_ig_assistant/ui/pages/diagnostics_page.py) | déjà modifié localement | adapté |
| [src/trading_ig_assistant/ui/pages/history_page.py](../../../../src/trading_ig_assistant/ui/pages/history_page.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/ledger_panel.py](../../../../src/trading_ig_assistant/ui/pages/ledger_panel.py) | absent | nouveau |
| [src/trading_ig_assistant/ui/pages/macro_page.py](../../../../src/trading_ig_assistant/ui/pages/macro_page.py) | déjà modifié localement | adapté |
| [src/trading_ig_assistant/ui/pages/manual_demo_history_panel.py](../../../../src/trading_ig_assistant/ui/pages/manual_demo_history_panel.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/manual_demo_panel.py](../../../../src/trading_ig_assistant/ui/pages/manual_demo_panel.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/manual_demo_positions_panel.py](../../../../src/trading_ig_assistant/ui/pages/manual_demo_positions_panel.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/manual_demo_working_orders_panel.py](../../../../src/trading_ig_assistant/ui/pages/manual_demo_working_orders_panel.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/market_plans_panel.py](../../../../src/trading_ig_assistant/ui/pages/market_plans_panel.py) | déjà modifié localement | adapté |
| [src/trading_ig_assistant/ui/pages/market_plans_presenter.py](../../../../src/trading_ig_assistant/ui/pages/market_plans_presenter.py) | déjà modifié localement | adapté |
| [src/trading_ig_assistant/ui/pages/market_watch_panel.py](../../../../src/trading_ig_assistant/ui/pages/market_watch_panel.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/order_ticket.py](../../../../src/trading_ig_assistant/ui/pages/order_ticket.py) | absent | nouveau |
| [src/trading_ig_assistant/ui/pages/plan_alerts_page.py](../../../../src/trading_ig_assistant/ui/pages/plan_alerts_page.py) | absent | nouveau |
| [src/trading_ig_assistant/ui/pages/positions_page.py](../../../../src/trading_ig_assistant/ui/pages/positions_page.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/scanner_page.py](../../../../src/trading_ig_assistant/ui/pages/scanner_page.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/trading_workspace.py](../../../../src/trading_ig_assistant/ui/pages/trading_workspace.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/pages/trading_workspace_presenter.py](../../../../src/trading_ig_assistant/ui/pages/trading_workspace_presenter.py) | déjà modifié localement | adapté |
| [src/trading_ig_assistant/ui/pages/watchlist_page.py](../../../../src/trading_ig_assistant/ui/pages/watchlist_page.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/shell/account_header.py](../../../../src/trading_ig_assistant/ui/shell/account_header.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/shell/main_window_v2.py](../../../../src/trading_ig_assistant/ui/shell/main_window_v2.py) | déjà modifié localement | adapté |
| [src/trading_ig_assistant/ui/shell/nav_sidebar.py](../../../../src/trading_ig_assistant/ui/shell/nav_sidebar.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/shell/page_router.py](../../../../src/trading_ig_assistant/ui/shell/page_router.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/shell/page_specs.py](../../../../src/trading_ig_assistant/ui/shell/page_specs.py) | identique au commit | adapté |
| [src/trading_ig_assistant/ui/shell/trading_workspace_binding.py](../../../../src/trading_ig_assistant/ui/shell/trading_workspace_binding.py) | déjà modifié localement | adapté |
| [tests/integration/test_daily_desktop.py](../../../../tests/integration/test_daily_desktop.py) | absent | nouveau |
| [tests/integration/test_market_plans_cycle.py](../../../../tests/integration/test_market_plans_cycle.py) | déjà présent localement | adapté |
| [tests/integration/test_market_plans_five.py](../../../../tests/integration/test_market_plans_five.py) | déjà présent localement | adapté |
| [tests/unit/test_gui_daily_market_context.py](../../../../tests/unit/test_gui_daily_market_context.py) | absent | nouveau |
| [tests/unit/test_gui_v2_account_review.py](../../../../tests/unit/test_gui_v2_account_review.py) | absent | nouveau |
| [tests/unit/test_gui_v2_catalogue.py](../../../../tests/unit/test_gui_v2_catalogue.py) | identique au commit | adapté |
| [tests/unit/test_gui_v2_market_plans.py](../../../../tests/unit/test_gui_v2_market_plans.py) | déjà modifié localement | adapté |
| [tests/unit/test_gui_v2_trading_workspace_shell.py](../../../../tests/unit/test_gui_v2_trading_workspace_shell.py) | déjà modifié localement | adapté |
| [tests/unit/test_workspace_order_ticket.py](../../../../tests/unit/test_workspace_order_ticket.py) | absent | nouveau |
| [scripts/verify_daily_workspace.py](../../../../scripts/verify_daily_workspace.py) | absent | nouveau |
| [docs/codex/CODEBASE_MAP.generated.md](../../../../docs/codex/CODEBASE_MAP.generated.md) | déjà modifié localement | adapté |
| [docs/CURRENT_STATE.md](../../../../docs/CURRENT_STATE.md) | déjà modifié localement | adapté |

Le présent dossier ajoute le relevé avant intervention, le suivi de tâche, les résultats, le guide de vérification et les captures sur données fictives. Les traces de la recette antérieure sont régénérées dans un sous-dossier distinct.
