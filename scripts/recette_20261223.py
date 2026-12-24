"""Recette sans identifiants, avec profil jetable et transports externes interdits."""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

from validate_v2 import offline


def main():
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    sys.path[:0] = [str(root / "src"), str(root)]
    sys.addaudithook(offline)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    for key in list(os.environ):
        if key.startswith(("TRADINGIG_", "IG_", "OPENAI_", "TAVILY_")):
            os.environ.pop(key)
    files = [
        "tests/integration/test_v2_recette_watch.py",
        "tests/integration/test_v2_level_review.py",
        "tests/integration/test_v2_desk.py",
        "tests/integration/test_daily_desktop.py",
        "tests/unit/test_qt_technical_journal.py",
        "tests/unit/test_openai_activity.py",
        *(str(p) for p in sorted((root / "tests/unit").glob("test_v2_*.py"))),
        *(str(p) for p in sorted((root / "tests/integration").glob("test_receipt_*.py"))),
    ]
    with tempfile.TemporaryDirectory(prefix="v2-recette-") as directory:
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
            os.environ[key] = directory
        import pytest

        args = ["-q", "--tb=short"]
        if "--all" not in sys.argv:
            target = root / "docs/codex/tasks/2026-12-23_recette"
            target.mkdir(parents=True, exist_ok=True)
            os.environ["TRADINGIG_RECETTE_PROOF"] = str(target)
            args.extend(files)
        try:
            return pytest.main(args)
        finally:
            logging.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
