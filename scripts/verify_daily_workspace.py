"""Run the desktop acceptance suites in isolated Qt processes without remote access."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NATIVE = (
    "manual_demo_panel", "gui_v2_paper_ticket_preparation", "gui_v2_market_plans",
    "gui_v2_optimization", "simulation_monitoring_panel", "workspace_order_ticket",
    "gui_daily_market_context", "gui_v2_account_review",
)
FOUNDATION = "test_v2_shell_has_eight_lazy_pages_and_navigation_does_not_change_runtime"


def worker(cases: list[str]) -> int:
    import pytest

    denied = []

    def offline(event, args):
        if event == "socket.connect" and isinstance(args[1], tuple):
            if args[1][0] in ("127.0.0.1", "::1"):  # asyncio wake-up pipe
                return
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            denied.append(event)
            raise RuntimeError("Recette hors ligne")

    sys.addaudithook(offline)
    status = pytest.main(["-q", "--tb=short", *cases])
    print(f"Tentatives réseau Python interceptées · {len(denied)}")
    return int(status or bool(denied))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / ".codex_artifacts" / "daily")
    parser.add_argument("--all", action="store_true", help="Include the rest of the unit suite")
    opts = parser.parse_args()
    output = opts.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONUTF8="1")
    for key in ("DAILY_PROOF", "TICKET_PROOF", "REVIEW_PROOF_DIR", "PROOF_DIR"):
        env["TRADINGIG_" + key] = str(output)
    env["TRADINGIG_MARKET_PLAN_SCREENSHOT"] = str(output / "france-0827.png")
    native = "windows" if os.name == "nt" else "offscreen"
    isolated = [f"tests/unit/test_{name}.py" for name in NATIVE]
    batches = [
        (native, ["tests/integration"]),
        (native, isolated[5:]),
        (native, ["tests/unit/test_gui_v2_trading_workspace_shell.py",
                  "tests/unit/test_gui_v2_catalogue.py"]),
    ]
    if opts.all:
        # Some Windows Qt plugins cannot create a QMessageBox with the offscreen driver.
        batches = [
            ("offscreen", ["tests/unit", *(f"--ignore={file}" for file in isolated),
                           "-k", f"not {FOUNDATION}"]),
            *((native, [file]) for file in isolated),
            (native, [f"tests/unit/test_gui_v2_foundation.py::{FOUNDATION}"]),
            (native, ["tests/integration"]),
        ]
    result = 0
    for platform, cases in batches:
        print(platform, *cases, flush=True)
        with tempfile.TemporaryDirectory() as isolated_home:
            for path in ("APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
                env[path] = isolated_home
            env["QT_QPA_PLATFORM"] = platform
            child = subprocess.run(
                [sys.executable, __file__, "--worker", *cases], cwd=ROOT, env=env, check=False,
            )
            result |= bool(child.returncode)
    return int(result)


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    raise SystemExit(worker(sys.argv[2:]) if sys.argv[1:2] == ["--worker"] else main())
