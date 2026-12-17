"""Reproduce the two offline Windows acceptance lots without using a broker or API key."""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = (
    (
        "test_qt_market_plans_controller", "test_market_news_automation",
        "test_market_plan_preferences", "test_openai_market_plans", "test_openai_activity",
        "test_gui_v2_openai_activity", "test_market_news_analysis", "test_gui_v2_market_plans",
        "test_gui_v2_market_watch", "test_openai_web_research",
        "test_qt_market_news_analysis_controller",
    ),
    (
        "test_market_plan_sources_v2", "test_gui_v2_selected_market_stream",
        "test_market_plan_inputs", "test_market_plan_simulation", "test_market_plan_service",
        "test_market_sentiment_service", "test_market_watch_service",
        "test_official_market_watch", "test_cfd_commission", "test_scanner_neutral_news",
        "test_compare_plans_oos", "test_market_plan_journal",
    ),
)
INTEGRATION = (
    ("test_market_plans_cycle",),
    ("test_market_plan_continuity", "test_market_plans_five"),
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / ".codex_artifacts" / "plans-v2")
    options = parser.parse_args()
    output = options.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    os.environ["TRADINGIG_PROOF_DIR"] = str(output)
    os.environ["QT_QPA_PLATFORM"] = "windows" if os.name == "nt" else "offscreen"
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    denied = []

    def offline(event, args):
        # asyncio on Windows implements its wake-up pipe using a loopback socket pair.
        if event == "socket.connect" and isinstance(args[1], tuple):
            if args[1][0] in ("127.0.0.1", "::1"):
                return
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            denied.append(event)
            raise RuntimeError("Recette hors ligne")

    sys.addaudithook(offline)
    with tempfile.TemporaryDirectory() as isolated:
        for path in ("APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
            os.environ[path] = isolated
        import pytest

        cases = []
        for number, (units, integration) in enumerate(zip(GROUPS, INTEGRATION, strict=True), 1):
            cases += [f"tests/unit/{name}.py" for name in units]
            cases += [f"tests/integration/{name}.py" for name in integration]
            print(f"Lot {number} · {len(units)} suites unitaires et {len(integration)} intégrées")
        status = pytest.main(["-q", "--tb=short", *cases])
    print(f"Tentatives réseau Python interceptées · {len(denied)}")
    if denied or status:
        return int(status or 1)
    for name in (
        "sources.json", "cycle.json", "five.json", "plans-simulation.png", "plans-refus.png",
    ):
        if not (output / name).is_file():
            raise FileNotFoundError(name)
    print(f"Preuves locales · {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
