"""Bounded DEMO history reads for the V2 desk. No writes or subscription changes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.adapters.ig_rest import is_historical_allowance_error
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.session_archive import Supplement, expiry_since
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.services.session_history import Bar, _valid
from trading_ig_assistant.v2.analysis_packet import _h4


def _closed(series, history, minutes, since, received, issues):
    """Require the UTC field from prices v3. Never infer a timezone or an OHLC."""
    epic, expiry = history.epic, history.expiry
    if series.epic != epic or series.raw.get("expiry", expiry) != expiry:
        raise ValueError("Contrat historique différent")
    for row in series.prices:
        try:
            if row.get("epic", epic) != epic or row.get("expiry", expiry) != expiry:
                issues.add("Autre contrat exclu de l’historique IG")
                continue
            stamp = row["snapshotTimeUTC"]
            if not isinstance(stamp, str) or len(stamp) < 19 or stamp[10] not in ("T", " "):
                raise ValueError
            start = datetime.fromisoformat(stamp.replace("/", "-"))
            if start.tzinfo is None:
                start = start.replace(tzinfo=UTC)
            if (
                start.utcoffset() != timedelta(0)
                or start.second
                or start.microsecond
                or start.minute % minutes
            ):
                raise ValueError
            if since and start < since:
                continue
            # The cutoff precedes the request. An in-progress candle must never
            # become eligible simply because the response arrived after its end.
            if start + timedelta(minutes=minutes) > min(history.as_of_utc, received):
                continue
            values = tuple(
                Decimal(str(row[name + "Price"]["bid"]))
                for name in ("open", "high", "low", "close")
            )
            if not _valid(values):
                raise ValueError
            yield Bar(start, received, minutes, *values, source="REST")
        except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError, OverflowError):
            issues.add("Bougie REST sans heure UTC ou BID valide exclue")


class SessionBackfill:
    """Only accessed by the single history network worker of one desk."""

    def __init__(self, runtime, path, clock):
        self.runtime, self.path, self.clock = runtime, path, clock
        self._day = None
        self._cache = {}
        self._remaining = 0

    def _active(self, scope, history, cancelled):
        generation, env, account = scope
        if cancelled.is_set() or env != "demo" or self.runtime.generation_id != generation:
            return None
        connection = self.runtime.active_ig_connection
        if (
            not connection
            or connection.environment is not IGEnvironment.DEMO
            or not connection.current_account_id
            or opaque_ig_account_ref(connection.current_account_id) != account
            or not connection.adapter.session
            or connection.adapter.session.current_account_id != connection.current_account_id
        ):
            return None
        catalogue = self.runtime.read_catalogue()
        if catalogue.generation_id != generation or not any(
            row.exact_identity
            and row.epic == history.epic
            and row.expiry == history.expiry
            and row.product_type == "cash_or_dfb"
            for row in catalogue.rows
        ):
            return None
        return connection.adapter

    def fetch(self, scope, history, cancelled):
        adapter = self._active(scope, history, cancelled)
        if adapter is None or not history.as_of_utc:
            return None
        session = adapter.session
        key = scope[2], history.epic, history.expiry
        now = history.as_of_utc
        if self._day != now.date():
            self._day, self._remaining = now.date(), 1200
            self._cache.clear()
        if key in self._cache:
            return self._cache[key]
        needs = []
        counts = history.counts
        if (
            counts["M5"] < 24
            or counts["M15"] < 21
            or not any(b.minutes == 5 and not b.source.startswith("REST") for b in history.bars)
        ):
            needs.append(("MINUTE_5", 5, 96))
        hourly = [b for b in (*history.warmup, *history.bars) if b.minutes == 60]
        if len(_h4(hourly)) < 21:
            needs.append(("HOUR", 60, 192))
        if not needs:
            return None
        bars, issues, since = [], set(), None
        if history.expiry not in ("-", "DFB"):
            since = expiry_since(self.path, history.epic, history.expiry, now)
            if since is None:
                return Supplement(*key, issues=("Début de l’échéance IG non vérifiable",))
            issues.add(f"REST limité à {history.expiry} attesté depuis le {since:%d/%m %H:%M UTC}")
        for resolution, minutes, points in needs:
            if (
                self._active(scope, history, cancelled) is not adapter
                or adapter.session is not session
            ):
                return None
            if since:
                points = min(points, int((now - since) // timedelta(minutes=minutes)) + 1)
            if points > self._remaining:
                issues.add("Budget de lecture historique IG insuffisant")
                break
            self._remaining -= points
            label = "H1" if minutes == 60 else "M5"
            try:
                series = adapter.get_session_prices(
                    history.epic,
                    resolution=resolution,
                    points=points,
                    expected_session=session,
                )
                received = self.clock()
                if (
                    self._active(scope, history, cancelled) is not adapter
                    or adapter.session is not session
                ):
                    return None
                allowance = (series.raw.get("metadata") or {}).get("allowance") or series.raw.get(
                    "allowance"
                )
                if isinstance(allowance, dict) and type(allowance.get("remainingAllowance")) is int:
                    self._remaining = min(self._remaining, allowance["remainingAllowance"])
                rows = list(_closed(series, history, minutes, since, received, issues))
                if not rows:
                    issues.add(f"Aucune clôture REST {label} du contrat vérifié")
                bars.extend(rows)
            except Exception as exc:
                if is_historical_allowance_error(exc) or getattr(exc, "status_code", None) == 429:
                    self._remaining = 0
                    issues.add("Quota des historiques IG atteint")
                    break
                issues.add(f"Historique IG {label} indisponible")
        result = Supplement(*key, tuple(bars), tuple(sorted(issues)))
        self._cache[key] = result
        return result
