"""One local, explicit DEMO opt-in bound to an existing confirmation in this journal."""

from __future__ import annotations

import json
import re
from datetime import datetime

from .dealing import Mode
from .ledger import source

FILE_NAME = "reprise-demo.json"


def restart_choice(log, scope, now):
    """Return (enrolled, enabled). An old Automatic preference alone is insufficient."""
    if not scope.startswith("DEMO:"):
        return False, False
    try:
        payload = json.loads((log.path.parent / FILE_NAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False, False
    except (OSError, ValueError) as exc:
        raise ValueError("Préférence de reprise DÉMO illisible") from exc
    if not (
        isinstance(payload, dict)
        and payload.get("version") == 1
        and isinstance(payload.get("confirmation"), str)
        and re.fullmatch("[0-9a-f]{64}", payload["confirmation"])
    ):
        raise ValueError("Préférence de reprise DÉMO invalide")
    with source(log.path) as db:
        initial = db.execute(
            "SELECT n,stamp,payload FROM cycle WHERE scope=? AND event=? AND stage='mode'",
            (scope, payload["confirmation"]),
        ).fetchone()
        if (
            not initial
            or datetime.fromisoformat(initial[1]) > now
            or json.loads(initial[2]).get("value") != Mode.AUTO.value
        ):
            return False, False
        # A disconnect is not a request to resume or to cancel a prior suspension.
        # Also recognize the two stop buttons of the build preceding this feature.
        for stage, stamp, body in db.execute(
            "SELECT stage,stamp,payload FROM cycle WHERE scope=? AND n>=? "
            "AND stage IN ('mode','retour en observation','suspension de reprise') "
            "ORDER BY n DESC",
            (scope, initial[0]),
        ):
            data = json.loads(body)
            if stage == "suspension de reprise" or datetime.fromisoformat(stamp) > now:
                return True, False
            if stage == "mode":
                return True, data.get("value") == Mode.AUTO.value
            if data.get("suspend_restart") or data.get("reason") in (
                "Commandes automatiques révoquées",
                "Entrées suspendues · gestion protectrice maintenue",
            ):
                return True, False
    return False, False
