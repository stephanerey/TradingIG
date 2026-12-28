"""Read-only capital hints and independently reconciled Paris midnight receipts."""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from socket import gaierror
from urllib.error import HTTPError, URLError

from trading_ig_assistant.adapters.ig_manual_demo import DemoProtocolError, DemoScopeError
from trading_ig_assistant.adapters.ig_rest import IGAPIError
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.trading_preferences import TradingMode

from .capital import PARIS, number, periods, timestamp
from .dealing import Mode

# Only idempotent reads are retried. Never sleep in the session worker.
_RETRY_SECONDS = (2, 4)
_TRANSIENT_HTTP = (408, 500, 502, 503, 504)
_IG_STATUS = {
    f"IG manual REST request failed with HTTP {code}.": code
    for code in (*_TRANSIENT_HTTP, 401, 403, 429)
}


def _read_issue(error):
    """Translate only known transport errors. Never expose the exception or HTTP body."""
    exc = error
    for _ in range(4):
        if isinstance(exc, DemoScopeError):
            return "Identité du compte IG à vérifier", False
        # IGManualDemoAdapter strips response data and suppresses exception display.
        # Recognise only the fixed, sanitised statuses of the pinned GET adapter.
        code = None
        if isinstance(exc, HTTPError):
            code = exc.code
        elif isinstance(exc, IGAPIError) and len(exc.args) == 1 and isinstance(exc.args[0], str):
            code = _IG_STATUS.get(exc.args[0])
        if code in _TRANSIENT_HTTP:
            return "Service de relevés IG temporairement indisponible", True
        if code in (401, 403):
            return "Accès au relevé refusé · vérifier la connexion au compte DÉMO", False
        if code == 429:
            return "Limite de lecture IG · contrôler le relevé manuellement", False
        if isinstance(exc, HTTPError):
            break
        if isinstance(exc, URLError):
            exc = exc.reason
        if isinstance(exc, (TimeoutError, ConnectionError, gaierror)):
            return "Connexion interrompue pendant la lecture du relevé", True
        if not isinstance(exc, IGAPIError):
            break
        exc = exc.__cause__ or exc.__context__
    if isinstance(error, DemoProtocolError):
        return "Relevé IG incomplet ou non vérifiable · contrôler le relevé détaillé", False
    return "Historique IG non vérifié · contrôle manuel requis", False


def _confirmed_peak(proof, scope, now):
    """A prior day's high needs a dated, non-expiring receipt for this account."""
    if proof.get("scope") != scope or proof.get("valid_until") is not None:
        return False
    try:
        return datetime.fromisoformat(proof.get("verified_at")) <= now
    except (TypeError, ValueError):
        return False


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
        keys = []
        if source.get("week") == week:
            keys.append("week_start")
        if source.get("day") == day:
            keys.append("day_start")
        # A proven flow-adjusted peak has no expiry at midnight or on Monday.
        if (
            source is state
            or source.get("day") == day
            or _confirmed_peak(source.get("evidence", {}).get("peak", {}), account.scope, now)
        ):
            keys.append("peak")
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


def can_prepare_references(session):
    """Only suggest missing day/week anchors while the DEMO desk cannot open."""
    if session.desk.mode == Mode.OBSERVE:
        return True
    budget = getattr(session, "budget", None)
    return (
        session.desk.mode == Mode.AUTO
        and session.connection.environment is IGEnvironment.DEMO
        and session.preferences().mode == TradingMode.AUTOMATIC
        and budget is not None
        and not budget.ok
    )


def _flat_balance(session, account, now, *, boundary=False):
    desk = session.desk
    if (
        (not boundary and not can_prepare_references(session))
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


class Boundary:
    """Two fresh flat DEMO valuations bracketing Paris midnight, reconciled by history."""

    def __init__(self, log, scope, now):
        self.reason = ""
        self.before = None
        self.checked = None
        self._attempt_day = None
        self._retry_after = None
        self._retries = 0
        rows = log.rows(scope, ["avant minuit"], limit=1)
        if rows and rows[0]["stamp"] <= timestamp(now):
            payload = rows[0]["payload"]
            self.before = datetime.fromisoformat(payload["observed"]), number(payload["balance"])

    def poll(self, session, now):
        from .assumptions import confirmed_references, current_references

        day, week = periods(now)
        midnight = datetime.combine(now.astimezone(PARIS).date(), time.min, PARIS).astimezone(UTC)
        tomorrow = datetime.combine(
            now.astimezone(PARIS).date() + timedelta(days=1), time.min, PARIS
        ).astimezone(UTC)
        window = timedelta(minutes=2)  # Existing account valuation validity.
        refs = session.settings.get("", {})
        current = current_references(refs, now)
        if len(current) == 3:
            self.reason = ""
            if tomorrow - now > window:
                return
        elif "peak" not in current or self.checked == day:
            return
        elif now - midnight > window or self.before is None:
            self.reason = "Continuité à minuit non attestée · vérifier le relevé de frontière"
            return
        account = _eligible(session, now)
        stamp = account and _flat_balance(session, account, now, boundary=True)
        if not stamp:
            self.reason = "Valorisation à plat de minuit absente ou non rapprochée"
            return
        if len(current) == 3:
            if stamp >= tomorrow - window and self.before != (stamp, account.equity):
                self.before = stamp, account.equity
                session.log.append(
                    account.scope, now, "avant minuit", observed=stamp, balance=account.equity
                )
            return
        prior, amount = self.before
        if not midnight - window <= prior < midnight <= stamp or amount != account.equity:
            self.reason = "Trou de valorisation ou variation à minuit · rapprochement requis"
            return
        if self._attempt_day != day:
            self._attempt_day, self._retry_after, self._retries = day, None, 0
        if self._retry_after and now < self._retry_after:
            return
        acquired = False
        try:
            with session.broker() as broker:
                acquired = True
                if broker.environment is not IGEnvironment.DEMO:
                    raise ValueError
                history = broker.daily_ledger(
                    starts_at_utc=prior.astimezone(UTC),
                    ends_at_utc=stamp.astimezone(UTC),
                    currency="EUR",
                )
            after = session.clock()
            check = _eligible(session, after)
        except Exception as exc:
            error, temporary = _read_issue(exc)
            if (
                not acquired
                and type(exc) is RuntimeError
                and exc.args == ("manual_demo.error.busy",)
            ):
                error, temporary = "Compte occupé", True
            after = session.clock()
            self.reason = "Historique de minuit · " + error
            if temporary and self._retries < len(_RETRY_SECONDS):
                delay = _RETRY_SECONDS[self._retries]
                due = after + timedelta(seconds=delay)
                if now <= after and due <= midnight + window:
                    self._retry_after = due
                    self._retries += 1
                    self.reason += f" · nouvelle lecture dans {delay} s"
                    return
            if temporary:
                self.reason += " · vérifier le relevé de frontière"
            self.checked = day
            session.log.append(account.scope, after, "frontière refusée", reason=self.reason)
            return
        self.checked = day
        try:
            if (
                history.transaction_count != 0
                or history.has_non_trade_transactions is not False
                or history.has_overnight_trade is not False
                or history.net_pnl != 0
                or getattr(history, "truncated", False)
                or not now <= after <= midnight + window
                or not check
                or check.scope != account.scope
                or check.equity != amount
                or _flat_balance(session, check, after, boundary=True) != stamp
            ):
                raise ValueError
            values = {"day_start": amount, "peak": max(amount, current["peak"])}
            if day == week:
                values["week_start"] = amount
            verified = confirmed_references(account.scope, after, values, refs)
        except Exception:
            self.reason = "Historique de minuit incohérent · vérifier le relevé de frontière"
            session.log.append(account.scope, after, "frontière refusée", reason=self.reason)
            return
        for key in values:
            if verified[key] != current.get(key):
                verified["evidence"][key].update(
                    source="Solde DÉMO à plat de part et d’autre de minuit · historique IG vide",
                    observed_before=timestamp(prior),
                    observed_after=timestamp(stamp),
                )
        session.log.append(
            account.scope,
            after,
            "références",
            day=day,
            week=week,
            values={k: verified[k] for k in ("day_start", "week_start", "peak")},
            evidence=verified["evidence"],
        )
        session.settings[""] = verified
        self.reason = "Références de minuit rapprochées"


def start_prospective(session, expected_scope, now):
    """A dated baseline for the local simulation only. Never write the DEMO anchors."""
    account = _eligible(session, now)
    if (
        not account
        or account.scope != expected_scope
        or not account.reconciled
        or not session.desk.ready
        or not session.desk.connected
        or session.desk.mode != Mode.OBSERVE
        or now >= session.next_sync
        or session.flow
        or session.desk.simulated
        or account.additional_blocks
        or session.risk.commitments(account)
        or session.desk.positions
        or session.desk.orders
    ):
        raise ValueError("Évaluation locale · compte DÉMO à plat, rapproché en Observation requis")
    receipt = _flat_balance(session, account, now)
    if not receipt or periods(receipt) != periods(now):
        raise ValueError("Évaluation locale · valorisation à plat actuelle non vérifiée")
    day, week = periods(now)
    if session.prospective and session.prospective.get("day") == day:
        raise ValueError("Évaluation prospective déjà initialisée pour cette journée")
    data = dict(
        day=day,
        week=week,
        started=timestamp(now),
        amount=account.equity,
        observed=timestamp(receipt),
        source="Valorisation DÉMO rapprochée · simulation seule",
    )
    if not session.log.append(
        account.scope, now, "évaluation prospective", unique=("prospective", day), **data
    ):
        raise ValueError("Évaluation prospective déjà journalisée pour cette journée")
    session.prospective = data


def local_account(session, account, now):
    """Desk retains its DEMO scope until _args switches to the simulation register."""
    from dataclasses import replace

    extra = {}
    assessment = session.prospective
    if (
        assessment
        and assessment["day"] == periods(now)[0]
        and assessment["started"] <= timestamp(now)
    ):
        anchor = number(assessment["amount"])
        capital = session.risk.capital(account)
        extra = {
            "day_start": account.day_start or anchor,
            "week_start": account.week_start or anchor,
            "peak": max(
                account.peak or anchor, anchor, capital.high * capital.units if capital else 0
            ),
        }
    with session.risk._lock:
        locks = session.risk._state(account.scope)["locks"]
    return replace(
        account,
        exposures=(),
        active=0,
        additional_blocks=tuple("Suspension DÉMO · " + reason for reason in locks),
        **extra,
    )


class ReferenceHints:
    """At most one GET per poll, seven daily slices and two transport retries per day."""

    _BUSY = "Compte occupé · nouvelle tentative de lecture prévue"

    def __init__(self):
        self.reason = ""
        self.partial_references = {}
        self.peak_floor = None
        self._day = None
        self._retry_after = None
        self._retry_reason = ""
        self._retries = 0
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
        self._retry_after = None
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
            if result.get("peak", 0) < self.peak_floor:
                result.pop("peak", None)
            if "peak" not in result:
                self.reason += (
                    " · vérifier le sommet des capitaux propres sur les relevés, "
                    "hors apports et retraits, pertes et gains latents inclus"
                )
            return result
        except Exception as exc:
            # Hints must never disrupt the monitoring cycle or display an API payload.
            self._discard(f"Références indisponibles · {type(exc).__name__}")
            return {}

    def _incomplete(self, saved, reason, *, pending=False):
        """A missing prior day invalidates the week, not a fully checked current day."""
        self.reason = reason
        if self._pnl and self._as_of and "day_start" not in saved:
            day = self._anchor[-1] - self._pnl[0]
            if day > 0:
                self.partial_references = {"day_start": day}
                self._reconstructed = dict(self.partial_references)
                self.reason = (
                    "Début du jour estimé par solde et historique IG · "
                    "semaine à vérifier sur les relevés · " + reason
                )
        if pending:
            self._retry_reason = self.reason
        else:
            self._failure = self.reason
            if not self.partial_references:
                self._discard(reason)
        return saved

    def _poll(self, session, account, saved, now):
        today = now.astimezone(PARIS).date()
        if self._day != today:
            self._day, self._reads, self._retries, self._failure = today, 0, 0, ""
        stamp = _flat_balance(session, account, now)
        if stamp is None:
            self._discard("Historique DÉMO · vérifier le mode et la valorisation à plat")
            return saved
        if stamp.astimezone(PARIS).date() != today:
            self._discard("Attendre la première valorisation IG depuis minuit à Paris")
            return saved
        if today.weekday() == 0 and ("day_start" in saved or "week_start" in saved):
            # Same boundary. Suggest the missing amount without confirming it.
            amount = saved.get("day_start") or saved["week_start"]
            self._discard("Lundi à 00 h Paris · même référence jour et semaine à confirmer")
            return saved | {"day_start": amount, "week_start": amount}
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
            if self._reads - self._retries >= 7:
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
            if self._retry_after is not None and now < self._retry_after:
                self.reason = self._retry_reason
                return saved
            self._retry_after = None
            error = ""
            acquired = False
            try:
                with session.broker() as broker:
                    acquired = True
                    if broker.environment is not IGEnvironment.DEMO:
                        self._discard("Lecture réservée à IG DÉMO")
                        return {}
                    self._reads += 1
                    row = broker.daily_ledger(starts_at_utc=start, ends_at_utc=end, currency="EUR")
                net = number(row.net_pnl)
            except Exception as exc:
                # Waiting for the pinned session does not consume a GET attempt.
                if (
                    not acquired
                    and type(exc) is RuntimeError
                    and exc.args == ("manual_demo.error.busy",)
                ):
                    self._retry_after = now + timedelta(seconds=2)
                    self._retry_reason = self.reason = self._BUSY
                    return saved
                error, temporary = _read_issue(exc)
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
                if temporary and self._retries < len(_RETRY_SECONDS):
                    delay = _RETRY_SECONDS[self._retries]
                    self._retries += 1
                    self._retry_after = after + timedelta(seconds=delay)
                    return self._incomplete(
                        saved, f"{error} · nouvelle lecture dans {delay} s", pending=True
                    )
                if temporary:
                    error += " · reprises épuisées, vérifier les relevés dans Préparation"
                return self._incomplete(saved, error)
            if getattr(row, "truncated", False) or not 0 <= row.transaction_count < 100:
                return self._incomplete(saved, "Relevé IG incomplet · vérifier toutes les pages")
            if row.has_non_trade_transactions is not False:
                return self._incomplete(saved, "Flux à rapprocher dans le journal de capital")
            if row.has_overnight_trade is not False:
                return self._incomplete(saved, "Position de nuit · vérifier le relevé de frontière")
            if not row.transaction_count and net:
                return self._incomplete(saved, "Résultat financier incohérent · vérifier le relevé")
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
        self.partial_references.clear()
        self.reason = "Estimation par solde et résultats IG · à vérifier avant confirmation"
        if today.weekday() == 0:
            self.reason += " · lundi à 00 h Paris, même référence jour et semaine"
        result = {"day_start": day, "week_start": week} | saved
        self._reconstructed = {k: v for k, v in result.items() if k not in saved}
        if result.get("peak", 0) < max(result["day_start"], result["week_start"]):
            result.pop("peak", None)
        return result
