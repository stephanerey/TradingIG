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
    with tempfile.TemporaryDirectory(prefix="v2-recette-") as directory:
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
            os.environ[key] = directory
        import pytest

        args = ["-q", "--tb=short"]
        if "--all" not in sys.argv:
            target = root / "docs/codex/tasks/2026-12-24_decision_v2"
            if "--p0" in sys.argv:
                target = root / "docs/codex/tasks/2026-12-24_p0/preuves"
            target.mkdir(parents=True, exist_ok=True)
            if "--proof" in sys.argv:
                os.environ["TRADINGIG_PROOF_24"] = str(target)
            args.extend(
                [arg for arg in sys.argv[1:] if arg not in ("--proof", "--p0")]
                or [str(p) for p in (root / "tests").rglob("test_v2*.py")]
            )
        try:
            return pytest.main(args)
        finally:
            logging.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
