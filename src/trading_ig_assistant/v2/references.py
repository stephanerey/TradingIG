"""Read-only, optional capital hints. Nothing here writes risk state or enables orders."""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref

from .capital import PARIS, number, periods, timestamp
from .dealing import Mode


def _saved(session, account, now):
    """The risk projection takes precedence over unadjusted operator inputs."""
    day, week = periods(now)
    book = session.risk
    with book._lock:
        state = book._state(account.scope)
    if state.get("currency", "EUR") != "EUR" or state.get("stamp", "") > timestamp(now):
        raise ValueError("État financier incohérent")
    values = {}
    for source in (state, session.settings.get("", {})):
        if source.get("week") != week:
            continue
        keys = ["week_start"]
        if source.get("day") == day:
            keys.extend(("day_start", "peak"))
        for key in keys:
            if key not in values and source.get(key) is not None:
                value = number(source[key])
                if value <= 0:
                    raise ValueError("Référence invalide")
                values[key] = value
    # Neither a high since start-up nor the current balance attests the historical peak.
    if values.get("peak", 0) < max(
        account.equity, values.get("day_start", 0), values.get("week_start", 0)
    ):
        values.pop("peak", None)
    return values


def _eligible(session, now):
    account = session.account()
    desk = session.desk
    if (
        not session.valid
        or not desk
        or not account.confirmed
        or account.environment != "DEMO"
        or account.currency != "EUR"
        or session.connection.environment is not IGEnvironment.DEMO
        or desk.scope != account.scope
        or session.valuation_issue
        or account.equity is None
        or account.equity <= 0
        or account.available is None
        or (account.valid_until and now >= account.valid_until)
    ):
        return None
    return account


def _flat_balance(session, account, now):
    desk = session.desk
    if (
        desk.mode != Mode.OBSERVE
        or not desk.connected
        or not desk.ready
        or not account.reconciled
        or now >= session.next_sync
        or desk.positions
        or desk.orders
        or desk.pending
        or session.flow
        or account.exposures
        or account.active
        or account.additional_blocks
        or account.equity != account.available
        or session.risk.commitments(account)
    ):
        return None
    header = session.runtime.read_account_header()
    if (
        header.generation_id != session.identity[0]
        or header.product_account_type != "CFD"
        or header.ig_environment != IGEnvironment.DEMO.value
        or not header.account_id
        or opaque_ig_account_ref(header.account_id) != account.account_id
    ):
        return None
    for amount, required in (
        (header.account_balance, account.equity),
        (header.account_profit_loss, 0),
        (header.margin_deposit, 0),
    ):
        if not amount or amount.estimate or amount.currency != "EUR" or amount.value != required:
            return None
        stamp = amount.provenance.received_at_utc
        if not stamp or not timedelta(0) <= now - stamp <= timedelta(minutes=2):
            return None
    return header.account_balance.provenance.received_at_utc


class ReferenceHints:
    """One bounded IG history read per poll, up to seven per Paris day in this session."""

    def __init__(self):
        self.reason = ""
        self.partial_references = {}
        self.peak_floor = None
        self._day = None
        self._reads = 0
        self._anchor = None
        self._pnl = []
        self._failure = ""
        self._reconstructed = {}
        self._as_of = None

    def annotate(self, session, account, now, refs):
        """Add provenance only to an explicit confirmation of the same stable estimate."""
        if (
            self._anchor
            != (session.identity, account.scope, now.astimezone(PARIS).date(), account.equity)
            or not self._reconstructed
            or not self._as_of
            or not _flat_balance(session, account, now)
        ):
            return
        for key, value in self._reconstructed.items():
            if refs.get(key) == value and key not in session.settings.get("", {}):
                refs["evidence"][key].update(
                    source="Solde à plat et historique IG vérifiés par l’utilisateur",
                    balance_as_of=timestamp(self._as_of),
                    history_days=1 if key == "day_start" else len(self._pnl),
                )

    def _discard(self, reason):
        if self._failure and self.partial_references:
            self._failure = "Historique incomplet · vérification manuelle"
        self._anchor = None
        self._pnl.clear()
        self.partial_references.clear()
        self._reconstructed.clear()
        self._as_of = None
        self.reason = reason

    def poll(self, session, now) -> dict[str, Decimal]:
        self.peak_floor = None
        try:
            account = _eligible(session, now)
            if account is None:
                self._discard("Compte DÉMO non vérifié ou valorisation indisponible")
                return {}
            saved = _saved(session, account, now)
            if "day_start" in saved and "week_start" in saved:
                self._discard("Références déjà enregistrées")
                result = saved
            else:
                result = self._poll(session, account, saved, now)
                after = session.clock()
                current = _eligible(session, after)
                if (
                    current is None
                    or current.scope != account.scope
                    or current.equity != account.equity
                    or after < now
                    or periods(after) != periods(now)
                ):
                    self._discard("Compte ou période modifié pendant la vérification")
                    return {}
            # A balance and the adjusted history provide only a *lower bound*.
            # Never include that bound among the proposed reference values.
            capital = session.risk.capital(account)
            self.peak_floor = max(
                account.equity,
                capital.high * capital.units if capital else 0,
                *result.values(),
                *self.partial_references.values(),
            )
            if "peak" not in result:
                self.reason += " · plus haut à vérifier sur les relevés"
            return result
        except Exception as exc:
            # Hints must never disrupt the monitoring cycle or display an API payload.
            self._discard(f"Références indisponibles · {type(exc).__name__}")
            return {}

    def _incomplete(self, saved, reason):
        """A missing prior day invalidates the week, not a fully checked current day."""
        self._failure = self.reason = reason
        if self._pnl and self._as_of and "day_start" not in saved:
            day = self._anchor[-1] - self._pnl[0]
            if day > 0:
                self.partial_references = {"day_start": day}
                self._reconstructed = dict(self.partial_references)
                self._failure = self.reason = (
                    "Début du jour estimé par solde et historique IG · "
                    "semaine à vérifier sur les relevés · " + reason
                )
                return saved
        self._discard(reason)
        return saved

    def _poll(self, session, account, saved, now):
        today = now.astimezone(PARIS).date()
        if self._day != today:
            self._day, self._reads, self._failure = today, 0, ""
        stamp = _flat_balance(session, account, now)
        if stamp is None or stamp.astimezone(PARIS).date() != today:
            self._discard("Reconstitution en Observation uniquement · compte à plat requis")
            return saved
        anchor = session.identity, account.scope, today, account.equity
        if self._failure:
            if self._anchor is not None and anchor != self._anchor:
                self._discard("Historique incomplet · vérification manuelle")
                self._failure = self.reason
            self.reason = self._failure
            return saved
        if anchor != self._anchor:
            self._discard("Vérification de la stabilité du solde")
            self._anchor = anchor
            return saved
        days = 1 if "week_start" in saved else today.weekday() + 1
        if len(self._pnl) < days:
            if self._reads >= 7:
                return self._incomplete(
                    saved, "Historique incomplet · sept lectures déjà effectuées"
                )
            date = today - timedelta(days=len(self._pnl))
            start = datetime.combine(date, time.min, PARIS).astimezone(UTC)
            end = (
                stamp if date == today else datetime.combine(date, time.max, PARIS).astimezone(UTC)
            )
            if end <= start:
                self.reason = "Première valorisation après minuit à vérifier"
                return saved
            error = ""
            try:
                with session.broker() as broker:
                    if broker.environment is not IGEnvironment.DEMO:
                        self._discard("Lecture réservée à IG DÉMO")
                        return {}
                    self._reads += 1
                    row = broker.daily_ledger(starts_at_utc=start, ends_at_utc=end, currency="EUR")
                net = number(row.net_pnl)
            except Exception as exc:
                error = f"Historique IG non vérifié · {type(exc).__name__}"
            after = session.clock()
            current = _eligible(session, after)
            if (
                after < now
                or after.astimezone(PARIS).date() != today
                or current is None
                or (session.identity, current.scope, today, current.equity) != anchor
                or _flat_balance(session, current, after) is None
            ):
                self._discard("Compte modifié pendant la lecture IG")
                return {}
            if error:
                return self._incomplete(saved, error)
            if (
                row.has_non_trade_transactions is not False
                or row.has_overnight_trade is not False
                or getattr(row, "truncated", False)
                or not 0 <= row.transaction_count < 100
                or (not row.transaction_count and net)
            ):
                return self._incomplete(saved, "Flux, position de nuit ou historique incomplet")
            if date == today:
                self._as_of = stamp
            self._pnl.append(net)
        if len(self._pnl) < days:
            self.reason = f"Historique IG · {len(self._pnl)}/{days} journée(s) vérifiée(s)"
            return saved
        day = account.equity - self._pnl[0]
        week = account.equity - sum(self._pnl)
        if min(day, week) <= 0 or saved.get("day_start", day) != day:
            self._failure = "Solde et historique incohérents · vérification manuelle"
            self._discard(self._failure)
            return saved
        self.reason = "Estimation par solde et résultats IG · à vérifier avant confirmation"
        result = {"day_start": day, "week_start": week} | saved
        self._reconstructed = {k: v for k, v in result.items() if k not in saved}
        if result.get("peak", 0) < max(result["day_start"], result["week_start"]):
            result.pop("peak", None)
        return result
