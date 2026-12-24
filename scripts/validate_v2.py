"""Lance la recette sans autoriser de connexion sortante dans le processus de test."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        address = args[0] if event == "socket.getaddrinfo" else args[1]
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise PermissionError("Réseau externe désactivé pour la recette TradingIG")


def main():
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / "src"))
    sys.addaudithook(offline)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    with tempfile.TemporaryDirectory(prefix="tradingig-tests-") as directory:
        for name in tuple(os.environ):
            if name.startswith(("TRADINGIG_", "OPENAI_", "TAVILY_", "IG_")):
                os.environ.pop(name)
        for key in ("APPDATA", "LOCALAPPDATA"):
            os.environ[key] = directory
        if "--captures" in sys.argv:
            target = root / "docs/codex/tasks/2026-12-22_v2/captures"
            os.environ["TRADINGIG_PROOF_V2"] = os.environ["TRADINGIG_INDICATORS_PROOF"] = str(
                target
            )
        import pytest

        args = ["-q", "--tb=short"]
        if "--all" not in sys.argv:
            args.extend(str(f) for f in sorted((root / "tests").rglob("test_v2_*.py")))
        if "--details" in sys.argv:
            args.append("-s")
        return pytest.main(args)


if __name__ == "__main__":
    raise SystemExit(main())
