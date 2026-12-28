"""Durées observées seulement, sans extrapolation des coupures de collecte."""

from collections import Counter

from trading_ig_assistant import __version__


def duration(seconds):
    m, s = divmod(int(seconds), 60)
    return f"{m // 60:02}:{m % 60:02}:{s:02}"


class ObservedReadiness:
    def __init__(self):
        self.previous = None
        self.last_record = None
        self.last_saved = None
        self.totals = Counter()

    def sample(self, desk, data, now):
        keys = set()
        if getattr(data, "connected", desk.connected and desk.account.confirmed):
            keys.add("connexion")
            if getattr(data, "armed", False):
                keys.add("armée")
                if data.ready_contracts and not data.planned:
                    keys.add("attente de plan")
            if data.authorized:
                keys.add("compte")
                keys.update(item.epic for item in data.contracts if item.qualified)
        changed = True
        if self.previous:
            then, past = self.previous
            seconds = (now - then).total_seconds()
            if 0 < seconds <= 5:
                for key in past & keys:
                    self.totals[key] += seconds
            changed = past != keys or seconds > 5
        if hasattr(data, "record"):
            record = data.record()
            if record != self.last_record:
                desk.log.append(desk.scope, now, "préparation", **record)
                self.last_record = record
        if changed or not self.last_saved or (now - self.last_saved).total_seconds() >= 60:
            self.last_saved = now
            desk.log.append(
                desk.scope,
                now,
                "disponibilité",
                build=__version__,
                account=desk.scope[-6:],
                available=sorted(keys),
                seconds={k: int(v) for k, v in self.totals.items()},
            )
        self.previous = now, keys
        order = ["connexion", "compte"]
        if hasattr(data, "armed"):
            order += ["armée", "attente de plan"]
        return {
            k: duration(self.totals[k]) for k in (*order, *(row.epic for row in data.contracts))
        }
