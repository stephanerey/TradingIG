"""Assemble les attestations du bureau. Les accès au courtier restent hors de Qt."""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from trading_ig_assistant import __version__
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.risk import RiskLimits
from trading_ig_assistant.domain.trading_preferences import TradingMode
from trading_ig_assistant.services.cfd_fx import IG_FR_STANDARD_CONVERSION_RATE
from trading_ig_assistant.services.manual_demo_execution import ManualDemoExecution

from . import exits
from .assumptions import (
    catalogue_facts,
    confirmed_references,
    current_contract,
    current_references,
    cutoff,
    documented_minimum,
    documented_step,
    form_identity,
    prepare_contract,
    previous_costs,
    protection_settings,
    refresh_references,
    restore,
)
from .benchmark import Experiment
from .capital import Account, Exposure, number, periods
from .dealing import Desk, Mode, Snapshot
from .funding import REFERENCES, contract_of, floors, guidance, matches
from .health import HealthJournal
from .ledger import Ledger, digest
from .observability import ObservedReadiness
from .references import can_prepare_references
from .risk import RiskBook, Terms
from .trigger import Event

D = Decimal

FIELDS = {
    "day_start": "Capital de début de journée (€)",
    "week_start": "Capital de début de semaine (€)",
    "peak": "Plus haut corrigé des flux (€)",
    "size_step": "Pas de quantité si absent chez IG",
    "margin_per_unit": "Couverture prudente (€ / contrat)",
    "min_stop": "Distance minimale du stop (points)",
    "min_limit": "Distance minimale de la limite (points)",
    "commission_open": "Commission d’entrée (€ / contrat)",
    "commission_close": "Commission de sortie (€ / contrat)",
    "slippage": "Glissement total (points)",
    "financing": "Financement maximal (€ / contrat)",
    "conversion": "Conversion provisionnée (€ / contrat)",
    "other": "Autres frais (€ / contrat)",
    "breakeven": "Sécuriser au prix d’entrée après (points, facultatif)",
    "trail": "Stop suiveur (points, facultatif)",
}
OPTIONAL = {"breakeven", "trail", "size_step"}


def _temporary(exc):
    for _ in range(5):
        if exc is None:
            return False
        if isinstance(exc, (TimeoutError, ConnectionError)) or (
            isinstance(exc, RuntimeError) and str(exc) == "manual_demo.error.busy"
        ):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


class Session:
    def __init__(self, path, runtime, config, guard, *, clock=lambda: datetime.now(UTC)):
        self.clock = clock
        self.runtime = runtime
        self.config = config
        self.guard = guard
        self.log = Ledger(path / "cycles.sqlite")
        self.risk = RiskBook(path / "protection.sqlite")
        self.health = HealthJournal(path / "sante.sqlite")
        self.desk = None
        self.identity = None
        self.enable_reference_lookup = False
        self.restart_enrolled = self.restart_pending = False
        self.references = None
        self.boundary = None
        self.prospective = None
        self.contracts = {}
        self.settings = {}
        self.market = {}
        self.followed = ()
        self.expiries = {}
        self.preparation = {}
        self.first_demo = True
        self.recovery = None
        self.allow_recovery = False
        self.preparation_reason = ""
        self.stamps = {}
        self.experiment = None
        self.notice = ""
        self.valid = False
        self.changes = 0
        self.exits = {}
        self.review_after = {}
        self.prices = {}
        self.pending_review = set()
        self.histories = {}
        self.flow = D(0)
        self.cancel_attempts = set()
        self.valuation_issue = ""

    def broker(self):
        return self.runtime.manual_demo_session(self.connection, self.connection.current_account_id)

    def preferences(self):
        conn = self.connection
        return self.config.trading_preferences.account(
            conn.environment.value, conn.current_account_id
        )

    @staticmethod
    def _valuation(header, now, max_age=timedelta(minutes=2)):
        def value(amount):
            if (
                not amount
                or amount.currency != "EUR"
                or amount.estimate
                or amount.provenance.received_at_utc is None
                or not timedelta(0) <= now - amount.provenance.received_at_utc <= max_age
            ):
                return None
            return amount.value

        equity = value(header.equity)
        if equity is None:
            balance, latent = value(header.account_balance), value(header.account_profit_loss)
            if balance is not None and latent is not None:
                equity = balance + latent
        return equity, value(header.available_funds)

    def _renew_valuation(self):
        """One worker-side read after a quiet minute. No read from ticket callbacks."""
        now = self.clock()
        header = self.runtime.read_account_header()
        equity, available = self._valuation(header, now, timedelta(minutes=1))
        fresh = equity is not None and available is not None
        if fresh:
            self.valuation_transient = False
            self.valuation_issue = ""
            day, _ = periods(now)
            around_midnight = (
                self.boundary is not None
                and "peak" in self.settings.get("", {})
                and (
                    periods(now + timedelta(minutes=2))[0] != day
                    or periods(now - timedelta(minutes=2))[0] != day
                )
            )
            # A partial ACCOUNT tick can refresh equity and available funds while
            # the balance, margin and P&L required to verify a flat book go stale.
            if (
                not around_midnight
                and (self.references is None or not can_prepare_references(self))
                or equity != available
                or self.desk.positions
                or self.desk.orders
                or self.desk.pending
                or not around_midnight
                and {"day_start", "week_start"}
                <= current_references(self.settings.get("", {}), now).keys()
                or all(
                    amount
                    and (stamp := amount.provenance.received_at_utc)
                    and timedelta(0) <= now - stamp <= timedelta(minutes=1)
                    and (not around_midnight or periods(stamp)[0] == day)
                    for amount in (
                        header.account_balance,
                        header.account_profit_loss,
                        header.margin_deposit,
                    )
                )
            ):
                return
        if now < self.next_valuation:
            return
        try:
            self.valuation_transient = False
            bound = self.desk.account.account_id == opaque_ig_account_ref(header.account_id)
            renewed = bound and self.runtime.refresh_demo_account(
                self.identity[0], self.connection, header.account_id
            )
            # A newer stream update can supersede an in-flight REST response.
            if renewed or None not in self._valuation(
                self.runtime.read_account_header(), self.clock(), timedelta(minutes=1)
            ):
                self.valuation_issue = ""
            else:
                self.valuation_issue = "Valorisation DÉMO · réponse IG non vérifiée"
        except Exception as exc:
            if not fresh:
                self.valuation_issue = f"Lecture du compte DÉMO impossible · {type(exc).__name__}"
                self.valuation_transient = _temporary(exc)
        self.next_valuation = self.clock() + timedelta(seconds=30)

    def account(self):
        header = self.runtime.read_account_header()
        now = self.clock()
        cfg = current_references(self.settings.get("", {}), now)
        day, week = periods(now)
        prefs = self.preferences()
        cap = (
            prefs.max_positions
            if prefs.limit_kind.value == "positions"
            else RiskLimits().max_open_global
        )
        equity, available = self._valuation(header, now)
        conn = self.connection
        account = Account(
            opaque_ig_account_ref(conn.current_account_id),
            conn.environment.value.upper(),
            "EUR",
            equity,
            available,
            cfg.get("day_start"),
            cfg.get("week_start"),
            cfg.get("peak"),
            reference_day=day if "day_start" in cfg else None,
            reference_week=week if "week_start" in cfg else None,
            reconciled=bool(self.desk and self.desk.ready),
            existing_limits=RiskLimits(max_open_global=cap),
            confirmed=bool(
                self.runtime.active_ig_connection is conn
                and self.runtime.generation_id == header.generation_id == self.identity[0]
                and header.account_id == conn.current_account_id
                and self.identity == (
                    header.generation_id, "demo", opaque_ig_account_ref(header.account_id)
                )
                and conn.environment is IGEnvironment.DEMO
                and header.ig_rest_status == "connected"
                and header.ig_stream_status == "live"
                and header.product_account_type == "CFD"
            ),
        )
        if not account.confirmed:
            return replace(account, equity=None, available=None)
        return self._inventory(account, now)

    def _inventory(self, account, now):
        """Mark every open risk from current liquidation. Never adopt an outside order."""
        d = self.desk
        if not account.confirmed or not d:
            return account
        positions = getattr(d, "positions", ())
        orders = getattr(d, "orders", ())
        if not positions and not orders:
            return account
        rows = self.risk.commitments(account)
        working = {r.manual.order_hash for r in rows if r.native and r.pending and r.manual}
        by_ref = {r.key: r for r in rows if r.live}
        by_hash = {r.manual.position_hash: r for r in rows if r.live and r.manual}
        outside = sum(1 for o in orders if digest(o.deal_id) not in working)
        blocks = []
        if outside:
            blocks.append(f"{outside} ordre(s) externe(s) · gestion manuelle requise")
        exposures = []
        for pos in positions:
            owner = by_ref.get(pos.deal_reference) or by_hash.get(digest(pos.deal_id))
            if owner is None:
                # The inventory alone does not attest the first fill date or daily count.
                blocks.append(f"{pos.epic} · position externe, historique à rapprocher")
            try:
                exposures.append(self._mark_position(pos, owner, account, now))
            except (ArithmeticError, ValueError, KeyError) as exc:
                blocks.append(f"{pos.epic} · exposition non valorisée ({exc})")
        return replace(
            account,
            exposures=tuple(exposures),
            active=outside,
            additional_blocks=tuple(dict.fromkeys(blocks)),
        )

    def _mark_position(self, pos, owner, account, now):
        cat = self.runtime.read_catalogue()
        row = next(
            (
                x
                for x in cat.rows
                if x.epic == pos.epic and x.expiry == pos.expiry and x.exact_identity
            ),
            None,
        )
        contract = row.cfd_terms if row else None
        if (
            cat.generation_id != self.identity[0]
            or not contract
            or contract.epic != pos.epic
            or contract.currency != pos.currency
            or contract.unit != "CONTRACTS"
            or contract.contract_size != pos.contract_size
            or pos.stop_level is None
        ):
            raise ValueError("contrat ou stop absent")
        cfg = self.settings.get(pos.epic, {})
        if not matches(cfg, periods(now)[0], pos.expiry):
            raise ValueError("hypothèses expirées ou autre échéance")
        quote = self.runtime.read_manual_cfd_quote(
            cat.generation_id,
            self.connection,
            pos.epic,
            pos.currency,
        )
        if not quote or quote.spread_at(now) is None:
            raise ValueError("cours de liquidation indisponible")
        side = pos.direction.value
        mark = quote.bid if side == "BUY" else quote.offer
        point = number(contract.point_value)
        if pos.currency != account.currency:
            fx = self.runtime.read_cfd_fx_quote(
                cat.generation_id, self.connection, account.currency, pos.currency
            )
            if not fx or fx.spread_at(now) is None:
                raise ValueError("change indisponible")
            point = point * (1 + IG_FR_STANDARD_CONVERSION_RATE) / fx.bid
        # No entry fee and no additional spread. Only outstanding charges are provisioned.
        fees = number(cfg["slippage"]) * point + sum(
            number(cfg[k])
            for k in (
                "commission_close",
                "financing",
                "conversion",
                "other",
            )
        )
        exposure = Exposure(
            owner.underlying if owner else self.market.get(pos.epic, pos.epic),
            side,
            mark,
            pos.stop_level,
            pos.size,
            point,
            fees * pos.size,
            key=owner.key if owner else "",
        )
        exposure.risk()
        return exposure

    def _sync_manual(self, broker):
        d = self.desk
        account = self.account()
        rows = [r for r in self.risk.commitments(account) if r.manual]
        if not rows:
            return
        closed = ()
        if any(
            r.live
            and not any(
                (p.deal_reference == r.key or digest(p.deal_id) == r.manual.position_hash)
                and p.size >= r.live
                for p in d.positions
            )
            for r in rows
        ):
            now = self.clock().astimezone(UTC)
            history = broker.closed_trades(
                starts_at_utc=now - timedelta(days=30),
                ends_at_utc=now,
                currency=account.currency,
            )
            if history.truncated:
                d.ready = False
                d.reason = "Historique de clôture manuel incomplet"
                return
            closed = history.rows
        issues = self.manual.sync(
            account,
            d.positions,
            d.orders,
            journal=self.journal,
            closed=closed,
        )
        if issues:
            d.ready = False
            d.reason = " · ".join(issues)

    def _cancel_entries(self, account):
        """Only for an explicitly active automatic DEMO authority and our own entries."""
        d = self.desk
        epoch = d.epoch

        def authorized():
            return (
                self.valid
                and self.desk is d
                and d.epoch == epoch
                and d.connected
                and d.mode == Mode.AUTO
                and self.connection.environment is IGEnvironment.DEMO
                and self.preferences().mode == TradingMode.AUTOMATIC
                and self.account().confirmed
            )

        if not authorized():
            self.notice = "Suspension · ordre différé actif à annuler manuellement"
            return
        for order in self.manual.cancel_candidates(account, d.orders):
            key = (d.scope, epoch, digest(order.deal_id))
            if key in self.cancel_attempts:
                continue
            self.cancel_attempts.add(key)
            try:
                with self.broker() as broker:
                    if not authorized() or broker.environment is not IGEnvironment.DEMO:
                        return
                    service = ManualDemoExecution(
                        broker,
                        self.connection.current_account_id,
                        self.journal,
                        lambda: None,
                        now=self.clock,
                        portfolio_preferences=self.preferences(),
                        opening_authorized=lambda: False,
                        mutation_authorized=authorized,
                        account_currency=account.currency,
                        fx_quote=lambda currency: self.runtime.read_cfd_fx_quote(
                            self.identity[0],
                            self.connection,
                            account.currency,
                            currency,
                        ),
                    )
                    qualified = service.for_manual_cfd(
                        order.epic,
                        currency=order.currency,
                        quote=lambda: None,
                    )
                    cancel = qualified.prepare_pending_cancel(order.deal_id)
                    if cancel.working_order != order:
                        raise ValueError("Ordre modifié")
                    self.manual.submit(qualified, cancel, openings_blocked=True)
                    d.sync(broker)
                    self._sync_manual(broker)
                    self.notice = "Annulation traitée · vérifier le reliquat et les exécutions"
            except Exception as exc:
                d.ready = False
                d.reason = f"Annulation à rapprocher · {type(exc).__name__}"
                self.notice = d.reason
                self.log.append(
                    d.scope,
                    self.clock(),
                    "annulation à rapprocher",
                    contract=order.epic,
                    error=type(exc).__name__,
                )
            self.next_sync = self.clock()

    def _suggestions(self, now):
        """Suggestions pour Qt seulement. Le moteur ne lit que self.settings."""
        day = periods(now)[0]
        refs, partial, floor, note = {}, {}, None, ""
        if self.references is not None:
            refs = self.references.poll(self, now)
            partial = dict(self.references.partial_references)
            floor = self.references.peak_floor
            note = self.references.reason
        result = {
            "day": day,
            "references": partial | refs,
            "partial_references": partial,
            "peak_floor": floor,
            "note": " · ".join(filter(None, (self.boundary.reason if self.boundary else "", note))),
            "prospective": (
                self.prospective if self.prospective and self.prospective["day"] == day else None
            ),
            "minimum": {},
            "fixed": {},
            "identity": {},
        }
        cat = self.runtime.read_catalogue()
        if cat.generation_id != self.identity[0] or not self.current_account.confirmed:
            return result
        for row in cat.rows:
            if row.epic not in self.followed or not (contract := contract_of(row)):
                continue
            facts = catalogue_facts(row, self.desk.scope, cat.generation_id)
            if facts and self.contracts.get(row.epic) != facts:
                self.log.append(self.desk.scope, now, "fiche CFD", facts=facts)
                self.contracts[row.epic] = facts
            ask = rate = None
            if getattr(row, "cfd_margin_percent", None):
                q = self.runtime.read_manual_cfd_quote(
                    cat.generation_id, self.connection, row.epic, contract.currency
                )
                if q and q.spread_at(now) is not None:
                    ask = q.offer
                    if contract.currency != "EUR":
                        fx = self.runtime.read_cfd_fx_quote(
                            cat.generation_id, self.connection, "EUR", contract.currency
                        )
                        if fx and fx.spread_at(now) is not None:
                            rate = 1 / fx.bid
            hints, sources = guidance(row, self.config, ask, rate)
            result["minimum"][row.epic] = contract.minimum_size
            result["identity"][row.epic] = form_identity(contract)
            saved = self.settings.get(row.epic, {})
            for key, amount in previous_costs(saved, self.desk.scope, contract, now).items():
                if key not in hints:
                    hints[key] = amount
                    sources[key] = "Dernière provision du " + saved["day"] + " · à reconfirmer"
            trusted = current_contract(saved, self.desk.scope, contract, now)
            for key in ("min_stop", "min_limit"):
                if key in trusted:
                    hints[key] = max(trusted[key], hints.get(key, D(0)))
                    proof = saved.get("evidence", {}).get(key)
                    if proof:
                        sources[key] = (
                            "Distance vérifiée et minimum IG · fin UTC " + proof["valid_until"]
                        )
            if contract.size_step is None:
                fixed, minimum_proof = documented_minimum(
                    self.settings.get(row.epic, {}), self.desk.scope, contract, now
                )
                if fixed is not None:
                    result["fixed"][row.epic] = minimum_proof.copy()
                step, proof = documented_step(
                    self.settings.get(row.epic, {}), self.desk.scope, contract, now
                )
                if proof:
                    hints["size_step"] = step
                    sources["size_step"] = (
                        proof["source"] + " · échéance UTC " + proof["valid_until"]
                    )
            result[row.epic] = (contract.expiry, hints, sources)
        result["catalogue"] = dict(self.contracts)
        return result

    def _confirm_capital(self, values, expected):
        now = self.clock()
        day, week = periods(now)
        if expected != day:
            raise ValueError("Journée différente · vérifier les références de capital")
        refs = self._capital_inputs(now, values)
        self.log.append(
            self.desk.scope,
            now,
            "références",
            day=day,
            week=week,
            values={k: refs[k] for k in REFERENCES},
            evidence=refs["evidence"],
        )
        self.settings[""] = refs
        self._after_preparation("Références de capital vérifiées")

    def _after_preparation(self, reason):
        # Even with a standing DEMO choice, no existing plan keeps its confirmations.
        d = self.desk
        self.recovery = None
        self.allow_recovery = False
        d.deactivate(reason + " · réexamen requis", keep_protection=True)
        self.valid = True
        self.notice = reason + " · vérifier les contrats et réarmer la séance"

    def _capital_inputs(self, now, values):
        a = self.account()
        if (
            not a.confirmed
            or not a.reconciled
            or a.available is None
            or a.equity is None
            or self.valuation_issue
            or a.scope != self.desk.scope
        ):
            raise ValueError("Valorisation et identité de compte à vérifier")
        refs = confirmed_references(a.scope, now, values, self.settings.get("", {}))
        capital = self.risk.capital(a)
        if refs["peak"] < max(a.equity, capital.high * capital.units if capital else 0):
            raise ValueError("Plus haut inférieur au sommet déjà constaté sur le compte")
        if self.references is not None:
            self.references.annotate(self, a, now, refs)
        return refs

    def configure(self, epic, values, expected=None):
        if not self.desk or epic not in self.followed:
            raise ValueError("Sélection absente")
        now = self.clock()
        day, week = periods(now)
        cat = self.runtime.read_catalogue()
        row = next((r for r in cat.rows if r.epic == epic), None)
        contract = contract_of(row)
        if not contract or cat.generation_id != self.identity[0]:
            raise ValueError("Contrat exact en attente de vérification")
        expiry = contract.expiry
        if expected is not None and expected not in (
            (day, epic, expiry),
            (day, epic, expiry, form_identity(contract)),
        ):
            raise ValueError("Jour ou échéance modifié · vérifiez de nouveau le contrat")
        local = (
            self.prospective is not None
            and self.prospective["day"] == day
            and not any(k in values for k in REFERENCES)
        )
        refs = None if local else self._capital_inputs(now, values)
        actual = {k: number(values[k]) for k in FIELDS if values.get(k) is not None}
        if refs:
            actual.update({k: refs[k] for k in REFERENCES})
        missing = [
            k for k in FIELDS if k not in actual and k not in OPTIONAL and k not in REFERENCES
        ]
        if missing:
            raise ValueError("À compléter · " + " · ".join(FIELDS[k] for k in missing))
        if (
            any(not v.is_finite() or v < 0 for v in actual.values())
            or ("size_step" in actual and actual["size_step"] <= 0)
            or actual["margin_per_unit"] <= 0
        ):
            raise ValueError("Champs incomplets ou incorrects")
        minimum = getattr(row, "cfd_min_distance", None)
        if minimum and min(actual["min_stop"], actual["min_limit"]) < minimum:
            raise ValueError(f"Minimum IG pour le stop et la limite · {minimum} points")
        cfg = prepare_contract(
            self.desk.scope,
            now,
            contract,
            actual,
            values,
            self.settings.get(epic, {}),
            profile_version=self.risk.get_profile(self.desk.account).version,
        )
        self.log.append(
            self.desk.scope,
            now,
            "hypothèses",
            contract=epic,
            expiry=expiry,
            values=actual,
            day=day,
            week=week,
            source="Saisie confirmée",
            evidence=(refs["evidence"] if refs else {}) | cfg["evidence"],
        )
        self.settings[epic] = cfg
        if refs:
            self.settings[""] = refs
        self._after_preparation("Hypothèses modifiées")

    def preview(self, epic):
        product = SimpleNamespace(
            epic=epic,
            market=self.market.get(epic, ""),
            expiry=self.expiries.get(epic),
            direction="BUY",
        )
        snap = self.snapshot(product, for_activation=True)
        if snap and snap.alert:
            # A one-sided hold must not suppress the other direction. The ticket
            # always rechecks the exact direction of its plan in snapshot().
            product.direction = "SELL"
            other = self.snapshot(product, for_activation=True)
            if other and not other.alert:
                return other
        return snap

    def activation_report(self):
        from .readiness import report

        return report(self, {}, self.clock(), {}, check=True)

    def _preflight(self, p, latest, at):
        # The reservation is already included, so the exact recheck in Desk.final
        # must exclude that reservation. Do not book the same risk a second time.
        from trading_ig_assistant.adapters.ig_manual_demo import DemoPreflightError

        from .readiness import instrument

        if (
            not self.valid
            or self.valuation_issue
            or not latest.account.confirmed
            or not latest.account.reconciled
            or not self.desk.ready
            or not self.desk.connected
            or self.identity != (self.runtime.generation_id, "demo", latest.account.account_id)
            or self.connection.environment is not IGEnvironment.DEMO
            or self.expiries.get(p.epic) != p.expiry
            or self.market.get(p.epic) != p.market
            or self.preferences().mode != TradingMode.AUTOMATIC
        ):
            raise DemoPreflightError("Autorisation, identité ou rapprochement à vérifier")
        cat = self.runtime.read_catalogue()
        row = next((r for r in cat.rows if r.epic == p.epic), None)
        item = instrument(
            self,
            p.epic,
            row,
            None,
            at,
            latest.account,
            self.budget,
            self.risk.get_profile(latest.account),
            latest,
        )
        if cat.generation_id != self.identity[0] or not item.qualified:
            raise DemoPreflightError(" · ".join(item.missing) or "Catalogue remplacé")

    def snapshot(self, p, *, for_activation=False):
        # During Desk._load the previous connection has ended and the new book
        # is still being restored. No quote is eligible for a ticket yet.
        if self.desk is None:
            return None
        if not self.identity or (
            p.epic not in self.followed
            and not any(x["definition"]["epic"] == p.epic for x in self.desk.pending.values())
        ):
            return None
        a = self.account()
        if self.desk.mode == Mode.SIM and not for_activation:
            from .references import local_account

            a = local_account(self, a, self.clock())
        now = self.clock()
        cat = self.runtime.read_catalogue()
        if cat.generation_id != self.identity[0] or not a.confirmed:
            return None
        row = next(
            (x for x in cat.rows if x.epic == p.epic and x.expiry == p.expiry and x.exact_identity),
            None,
        )
        contract = contract_of(row)
        if not contract:
            return None
        price = self.runtime.read_manual_cfd_quote(
            cat.generation_id, self.connection, p.epic, contract.currency
        )
        if not price:
            return None
        e = Event(
            p.epic,
            price.observed_at_utc,
            price.received_at_utc,
            price.bid,
            price.offer,
            tradeable=row.status == "TRADEABLE",
        )
        cfg = current_contract(self.settings.get(p.epic, {}), a.scope, contract, now)
        rate = D(1)
        if contract.currency != a.currency:
            fx = self.runtime.read_cfd_fx_quote(
                cat.generation_id, self.connection, a.currency, contract.currency
            )
            if fx is None or fx.spread_at(now) is None:
                return None
            rate = 1 / fx.bid
        cfg = floors(row, cfg, price.offer, rate)
        terms = Terms(
            p.epic,
            contract.point_value,
            rate,
            contract.minimum_size,
            contract.size_step or cfg.get("size_step"),
            D(1).scaleb(-contract.decimal_places),
            cfg.get("min_stop"),
            cfg.get("min_limit"),
            cfg.get("margin_per_unit"),
            cfg.get("slippage"),
            cfg.get("commission_open"),
            cfg.get("commission_close"),
            cfg.get("financing"),
            cfg.get("conversion"),
            cfg.get("other"),
            max_size=contract.max_size,
            fixed_minimum=cfg.get("fixed_minimum"),
            hypothetical=cfg.get("hypothetical", False),
            fixed_profile=cfg.get("fixed_profile", ""),
            market_open=e.tradeable,
            account_currency=a.currency,
            version=digest(str(sorted(cfg.items())))[:12],
            valid_until=datetime.fromisoformat(cutoff(now)),
        )
        if contract.currency != a.currency and cfg:
            # Reserve the adverse FX side separately for each outcome.
            entry = e.ask if p.direction == "BUY" else e.bid
            units = contract.point_value
            terms = replace(
                terms,
                stop_extra=(abs(entry - p.stop) if hasattr(p, "stop") else getattr(p, "loss", D(0)))
                * units
                * rate
                * IG_FR_STANDARD_CONVERSION_RATE,
                target_extra=(
                    abs(p.target - entry) if hasattr(p, "target") else getattr(p, "profit", D(0))
                )
                * units
                * (rate - (1 - IG_FR_STANDARD_CONVERSION_RATE) / fx.offer),
            )
        prefs = self.preferences()
        hold = next(
            (
                r.title
                for r in self.guard.context(p.market, now)[0]
                if r.start <= now < r.end and p.direction.lower() in r.sides
            ),
            "",
        )
        if (
            for_activation or self.desk.mode == Mode.AUTO
        ) and not self.config.trading_preferences.session_open(p.market, now):
            hold = hold or "Hors plage d’ouverture automatique · Paris"
        permission = (
            self.valid
            and self.desk
            and (
                (self.desk.mode == Mode.AUTO and prefs.mode == TradingMode.AUTOMATIC)
                or (self.desk.mode == Mode.MANUAL and prefs.mode != TradingMode.READ_ONLY)
            )
        )
        return Snapshot(
            a,
            terms,
            e,
            contract.currency,
            bool(permission),
            hold,
            prefs.max_amount if prefs.limit_kind.value == "amount" else None,
            contract_identity=form_identity(contract),
            fx_offer=fx.offer if contract.currency != a.currency else None,
        )

    def change(self, identity, connection):
        self.valid = False
        self.restart_enrolled = self.restart_pending = False
        self.contracts.clear()
        self.recovery = None
        self.allow_recovery = False
        self.preparation_reason = ""
        if self.desk:
            self.desk.deactivate("Fin de connexion ou changement de compte")
        self.settings = {}
        self.experiment = None
        self.exits.clear()
        self.review_after.clear()
        self.stamps.clear()
        self.prices.clear()
        self.pending_review.clear()
        self.cancel_attempts.clear()
        self.flow = D(0)
        self.histories.clear()
        self.connection = connection
        self.identity = identity
        self.references = None
        self.boundary = None
        self.prospective = None
        if self.enable_reference_lookup:
            from .references import ReferenceHints

            self.references = ReferenceHints()
        self.valuation_issue = ""
        self.next_valuation = self.clock()
        self.valuation_transient = False
        self.desk = None
        self.notice = ""
        if not identity or connection is None or connection.environment != IGEnvironment.DEMO:
            return
        a = self.account()
        if not a.confirmed:
            return
        self.settings = restore(self.log, a, self.clock())
        refresh_references(self.settings, self.risk, a, self.clock())
        from .references import Boundary

        self.boundary = Boundary(self.log, a.scope, self.clock())
        rows = self.log.rows(a.scope, ["évaluation prospective"], limit=1)
        if rows and datetime.fromisoformat(rows[0]["stamp"]) <= self.clock():
            self.prospective = rows[0]["payload"]
        a = self.account()
        from .ledger import historical_conditions

        store = getattr(getattr(self, "journal", None), "_store", None)
        self.archive = historical_conditions(getattr(store, "path", None), a.account_id)
        self.guard.load(self.clock())
        self.desk = Desk(
            self.log,
            self.risk,
            a,
            self.clock,
            self.snapshot,
            self.broker,
            self.health,
            preparation=self.activation_report,
            preflight=self._preflight,
        )
        self.exits = exits.restore_exits(self.desk, self.review_after)
        self.observed = ObservedReadiness()
        self.session_day = periods(self.clock())[0]
        self.log.append(
            self.desk.scope,
            self.clock(),
            "ouverture de séance",
            version=__version__.split("+")[0],
            build=__version__,
            value=Mode.OBSERVE.value,
            reason=self.desk.transition[1],
        )
        self.next_sync = self.next_mark = self.clock()
        self.next_review = self.clock()
        self.valid = True
        from .demo_restart import restart_choice

        try:
            self.restart_enrolled, enabled = restart_choice(self.log, a.scope, self.clock())
        except ValueError as exc:
            self.notice = f"Reprise DÉMO refusée · {exc}"
            return
        if self.restart_enrolled and enabled:
            if self.preferences().mode != TradingMode.AUTOMATIC:
                self.desk.deactivate("Préférence automatique retirée", suspend_restart=True)
            elif self.first_demo:
                self.restart_pending = True
            else:
                self.notice = "Connexion remplacée · confirmer pour cette séance"
        self.first_demo = False

    def _startup(self, commands):
        """Stored opt-in is scoped to the first DEMO desk, never a click in waiting."""
        if not self.restart_pending:
            return
        d = self.desk
        if (
            not self.valid
            or d.mode != Mode.OBSERVE
            or self.preferences().mode != TradingMode.AUTOMATIC
            or any(c[0] not in ("usage", "analysis") for c in commands)
            or self.valuation_issue
            or self.exits
            or d.pending
            or d.positions
            or d.orders
        ):
            self.restart_pending = False
            return
        if not d.ready or not d.connected:
            self.notice = "Reprise DÉMO · rapprochement du carnet requis"
            return
        if not self.account().confirmed:
            self.restart_pending = False
            return
        # A first quote may postdate the opening of the session. A change to the
        # proofs, a blocked click or a stop cancels this one-shot startup choice.
        result = self.activation_report()
        if not result.can_activate:
            self.notice = "Reprise DÉMO bloquée · " + result.auto_blockers[0]
            if result.status != "Disponible":
                self.restart_pending = False
            return
        self.restart_pending = False
        try:
            d.activate(Mode.AUTO, d.scope, restarting=True)
        except ValueError as exc:
            self._refuse_mode(Mode.AUTO, str(exc))
            return
        self.notice = "Reprise DÉMO vérifiée · nouvelle analyse requise"
        self.next_mark = self.next_review = self.clock()

    def _incident(self, reason, *, transient=False):
        d = self.desk
        if d.mode in (Mode.AUTO, Mode.MANUAL):
            allow = (
                transient
                and d.mode == Mode.AUTO
                and self.allow_recovery
                and self.valid
                and not self.exits
                and not d.pending
            )
            d.deactivate(reason, keep_protection=True)
            self.recovery = (self.identity, self.connection, d.epoch) if allow else None
            self.preparation_reason = reason
            self.notice = reason + " · rapprochement requis"
        elif not transient:
            if self.recovery:
                self.preparation_reason = reason
            self.recovery = None
        if not transient:
            self.allow_recovery = False

    def _recover_session(self, commands):
        """One recovery per proven interruption, only under this session's opt-in."""
        if not self.recovery:
            return
        d = self.desk
        key, connection, epoch = self.recovery
        if (
            key != self.identity
            or connection is not self.connection
            or d.epoch != epoch
            or self.preferences().mode != TradingMode.AUTOMATIC
            or not self.allow_recovery
            or not self.valid
            or d.mode != Mode.OBSERVE
            or d.pending
            or self.exits
            or d.positions
            or d.orders
            or any(c[0] not in ("usage", "analysis") for c in commands)
        ):
            self.recovery = None
            return
        if self.valuation_issue or not d.ready or not d.connected:
            return
        self.recovery = None
        try:
            d.activate(Mode.AUTO, d.scope, restarting=True)
        except ValueError as exc:
            self.notice = "Réarmement manuel requis · " + str(exc)
            self.log.append(d.scope, self.clock(), "reprise refusée", reason=self.notice)
            return
        self.preparation_reason = ""
        self.next_mark = self.next_review = self.clock()
        self.notice = "Compte rapproché · nouvelle analyse et confirmations requises"

    def _experiment(self, a):
        scope = self.desk._scope()
        if self.experiment and self.experiment.scope == scope:
            return
        if not a.equity or a.equity <= 0:
            return
        key = self.desk.scope + ":" + scope.mode
        rows = self.log.rows(key, ["étude"], 1)
        start = D(rows[0]["payload"]["initial"]) if rows else a.equity
        from .capital import Profile

        if not rows:
            profile = self.risk.get_profile(a)
            self.log.append(key, self.clock(), "étude", initial=start, profile=profile.to_json())
        else:
            stored = rows[0]["payload"].get("profile")
            profile = Profile.from_json(stored) if stored else Profile()
        self.experiment = Experiment(self.health, scope, start, profile=profile)
        # Each mode owns an independent study. An unchanged history object will
        # not pass _history a second time. Seed the descriptive context only.
        if self.histories:
            self._prime_comparison(self.clock())

    def _prime_comparison(self, now):
        from .analysis_packet import _h4

        study = self.experiment
        for epic, h in self.histories.items():
            market = self.market.get(epic)
            if not market or h.basis != "BID" or h.expiry != self.expiries.get(epic):
                continue
            rows = [
                b
                for b in h.bars
                if b.minutes in (5, 15, 60)
                and b.ready <= now
                and b.end <= now
                and not b.source.startswith("REST")
            ]
            rows.extend(_h4([b for b in rows if b.minutes == 60]))
            for minutes, label in ((240, "H4"), (60, "H1"), (15, "M15"), (5, "M5")):
                known = study.bars[epic, label]
                # A single M5 cannot trigger the comparator. Never replay a
                # second historical close onto an existing M5 series.
                if minutes == 5 and known:
                    continue
                count = 1 if minutes == 5 else 6
                frame = sorted((b for b in rows if b.minutes == minutes), key=lambda b: b.end)
                for b in frame[-count:]:
                    if not known or b.end > known[-1][0]:
                        study.bar(market, epic, label, b.end, now, b.high, b.low, b.close)

    def _observe(self, now):
        a = self.account()
        d = self.desk
        self._experiment(a)
        scope = d._scope()
        if d.mode == Mode.SIM:
            from .references import local_account

            self.risk.observe(a, now)
            a = replace(local_account(self, a, now), environment="SIMULATION")
        b = self.risk.observe(a, now)
        if b.locks:
            reason = "Suspension · " + " · ".join(b.locks)
            for watch in d.watches.values():
                if not watch.ended and not watch.suspended:
                    d.epoch += 1
                    watch.reset(now, reason, suspend=True)
                    d._show(watch)
            if b.cancel_native and getattr(self, "manual", None) and a.environment == "DEMO":
                self._cancel_entries(a)
                a = self.account()
                b = self.risk.observe(a, self.clock())
        self.budget = b
        if a.confirmed and a.equity is not None:
            refresh_references(self.settings, self.risk, d.account, now)
            current = current_references(self.settings.get("", {}), now)
            a = replace(a, **current)
        self.current_account = a
        if now >= self.next_mark or not hasattr(self, "active_fraction"):
            active_profile = self.risk.get_profile(a)
            self.active_fraction = active_profile.max_trade_risk_fraction
            self.active_profile_version = active_profile.version
        if a.equity and now >= self.next_mark:
            capital = self.risk.capital(a)
            self.health.record(
                scope,
                "equity",
                uuid4().hex,
                now,
                equity=a.equity,
                flow=self.flow,
                unit=capital.nav if capital else None,
                profile=asdict(self.risk.get_profile(a)),
                protected=" · ".join(b.reasons),
                references={k: getattr(a, k) for k in REFERENCES},
                budget=asdict(b),
            )
            self.flow = D(0)
            self.next_mark = now + timedelta(minutes=1)
        if now >= self.next_review:
            from .health_review import review

            review(self.health, scope, now)
            self.next_review = now + timedelta(hours=1)

    def _refuse_mode(self, mode, reason):
        d = self.desk
        d.deactivate("Activation refusée · " + reason, keep_protection=True, suspend_restart=True)
        self.log.append(
            d.scope, self.clock(), "activation refusée", value=mode.value, reason=reason
        )
        self.next_mark = self.clock()
        self.valid = True
        self.notice = "Préparation à compléter · voir Préparation"

    def action(self, cmd):
        d = self.desk
        if not d:
            return
        now = self.clock()
        verb = cmd[0]
        if verb in (
            "mode",
            "mode_blocked",
            "protection_only",
            "pause_all",
            "pause_entries",
            "flow",
            "configure",
            "references",
        ):
            self.restart_pending = False
            self.recovery = None
            self.allow_recovery = False
        if verb == "protection_only":
            if len(cmd) > 2 and (
                cmd[2] is not self.connection or cmd[2] is not self.runtime.active_ig_connection
            ):
                raise ValueError("Connexion remplacée · confirmer pour cette séance")
            a = self.account()
            if (
                cmd[1] != d.scope
                or not d.ready
                or not d.connected
                or not a.confirmed
                or a.scope != d.scope
                or self.valuation_issue
                or self.exits
                or self.preferences().mode != TradingMode.AUTOMATIC
                or not any(x.get("protected") and x["mode"] == "AUTO" for x in d.pending.values())
            ):
                raise ValueError("Protection non confirmée · vérifier le carnet")
            d.deactivate("Gestion protectrice seule confirmée", suspend_restart=True)
            d.protect_only = True
            self.valid = True
            self.notice = "Gestion protectrice active · aucune nouvelle entrée"
            self.log.append(d.scope, now, "protection seule", reason=self.notice)
            return
        if verb == "mode_blocked":
            # Never turn a failed click into an opt-in, even if a quote arrived since.
            if cmd[2] == d.scope:
                self._refuse_mode(cmd[1], cmd[3])
            return
        if verb == "mode_cancelled":
            if cmd[2] == d.scope:
                self.log.append(d.scope, now, "demande de mode", value=cmd[1].value)
                self.notice = "Annulation de la confirmation · mode inchangé"
                self.log.append(
                    d.scope,
                    now,
                    "activation annulée",
                    value=cmd[1].value,
                    reason="Annulation de la confirmation · mode inchangé",
                )
            return
        if verb == "mode":
            mode = cmd[1]
            self.log.append(d.scope, now, "demande de mode", value=mode.value)
            # A confirmation is tied to the connection shown when the dialog opened.
            if len(cmd) > 4 and (
                cmd[4] is not self.connection or cmd[4] is not self.runtime.active_ig_connection
            ):
                reason = "Connexion remplacée · confirmer pour cette séance"
                self._refuse_mode(mode, reason)
                self.valid = self.account().confirmed
                self.notice = reason
                return
            try:
                pref = self.preferences().mode
                if (mode == Mode.AUTO and pref != TradingMode.AUTOMATIC) or (
                    mode == Mode.MANUAL and pref == TradingMode.READ_ONLY
                ):
                    raise ValueError("Vérifiez les autorisations du compte dans Paramètres")
                if self.valuation_issue and mode in (Mode.AUTO, Mode.MANUAL):
                    raise ValueError("Nouvelle autorisation après actualisation du compte")
                d.activate(mode, cmd[2])
            except ValueError as exc:
                self._refuse_mode(mode, str(exc))
                return
            self.allow_recovery = mode == Mode.AUTO and len(cmd) >= 4 and cmd[3] is True
            if self.allow_recovery:
                self.log.append(
                    d.scope,
                    now,
                    "reprise de séance autorisée",
                    reason="Même connexion DÉMO · incident transitoire uniquement",
                )
            self.preparation_reason = ""
            self.valid = True
            self.notice = "Anciennes conditions suspendues · reprendre après réexamen"
            self.next_mark = self.next_review = now
        elif verb == "prospective":
            from .references import start_prospective

            start_prospective(self, cmd[1], now)
            self.notice = "Évaluation locale datée · choisir Simulation locale pour l’utiliser"
        elif verb == "references":
            self._confirm_capital(*cmd[1:])
        elif verb == "configure":
            self.configure(*cmd[1:])
        elif verb == "usage":
            _, uid, category, stamp = cmd
            if stamp <= now:
                self.health.record(
                    d._scope(),
                    "api",
                    uid,
                    stamp,
                    request=uid,
                    category=category,
                    amount_eur=None,
                    estimated=False,
                )
        elif verb == "analysis":
            result = cmd[1]
            d.ingest(result)
            for o in result.observations:
                if self.experiment and o.valid(now) and o.field == "action" and o.value == "WAIT":
                    for epic, m in self.market.items():
                        if o.market == m:
                            self.experiment.advice(
                                m, epic, now, o.revision, "waiting", o.expires_at
                            )
            for o in result.suspensions:
                if self.experiment and o.valid(now):
                    for epic, m in self.market.items():
                        if o.market == m:
                            self.experiment.advice(
                                m, epic, now, o.revision, "veto", o.expires_at, side=o.value
                            )
        elif verb == "manual_plan":
            from .manual_plan import prepare

            _, scope, epic, values = cmd
            if (
                scope != d.scope
                or epic not in self.market
                or d.mode not in (Mode.SIM, Mode.MANUAL, Mode.OBSERVE)
            ):
                raise ValueError("Choisir simulation ou manuel et vérifier le compte")
            previous = d.watches.get(epic)
            if previous and not previous.ended:
                raise ValueError("Modifier ou annuler la surveillance existante")
            plan = prepare(self.market[epic], epic, self.expiries[epic], now, values)
            d.arm(plan, now, manual=True)
            self.notice = "Plan local enregistré · aucune transmission au courtier"
        elif verb in ("pause_all", "pause_entries"):
            keep = verb == "pause_entries" and (d.mode == Mode.AUTO or d.protect_only)
            reason = (
                "Entrées suspendues · gestion protectrice maintenue"
                if keep
                else (cmd[1] if len(cmd) > 1 else "Commandes automatiques révoquées")
            )
            d.deactivate(
                reason,
                keep_protection=keep,
                suspend_restart=len(cmd) == 1 or self.preferences().mode != TradingMode.AUTOMATIC,
            )
            self.preparation_reason = ""
            self.notice = reason
            self.valid = True
            self.next_mark = self.next_review = now
        elif verb == "flow":
            self.risk.flow(self.account(), cmd[1], cmd[2], now)
            self.flow += cmd[2]
            self.next_mark = now
            d.deactivate("Flux de capital enregistré · révision requise")
        else:
            _, epic, revision, approval, values = cmd
            w = d.watches.get(epic)
            if not w or w.plan.revision != revision:
                raise ValueError("Révision remplacée")
            if verb == "confirm":
                d.confirm(epic, approval)
            elif verb == "edit":
                p = w.plan
                if len(p.steps) != 1 or p.steps[0].kind not in ("CLOSE", "TOUCH"):
                    raise ValueError(
                        "Séquence complexe · annuler puis saisir une nouvelle condition"
                    )
                sign = 1 if p.direction == "BUY" else -1
                if (
                    not sign * values["stop"] < sign * values["entry"] < sign * values["target"]
                    or sign * (values["threshold"] - values["invalid"]) <= 0
                ):
                    raise ValueError("Géométrie de la révision impossible")
                step = replace(p.steps[0], threshold=values.pop("threshold"))
                inv = replace(p.invalidation, threshold=values.pop("invalid"))
                revised = replace(
                    p,
                    **values,
                    steps=(step, *p.steps[1:]),
                    invalidation=inv,
                    revision=uuid4().hex,
                    received_at=now,
                )
                d.arm(revised, now, manual=True)
            else:
                d.control(epic, revision, verb)

    def manual_facts(self, ticket):
        from trading_ig_assistant.services.manual_demo_execution import ManualDemoNotSentError

        from .native import ManualFacts

        d = self.desk
        market = self.market.get(ticket.epic)
        if not (market and d and d.mode == Mode.MANUAL and d.ready and self.valid):
            raise ManualDemoNotSentError("blocked")
        p = SimpleNamespace(
            epic=ticket.epic,
            market=market,
            direction=ticket.direction.value,
            profit=ticket.limit_distance or D(0),
            loss=ticket.stop_distance or D(0),
            expiry=ticket.cfd_contract.expiry if ticket.cfd_contract else "-",
        )
        s = self.snapshot(p)
        if not s or not s.permission or s.alert or not s.price.fresh(self.clock()):
            raise ManualDemoNotSentError("blocked")
        local = next(
            (
                x
                for x in d.watches.values()
                if not x.ended
                and not x.suspended
                and x.plan.market == market
                and x.plan.direction == p.direction
            ),
            None,
        )
        return ManualFacts(
            s.account,
            s.terms,
            market,
            s.price.bid,
            s.price.ask,
            idea=local.plan.plan_id if local else "",
            local_active=bool(local),
        )

    def _review_shock(self, market, h, rows, now):
        from trading_ig_assistant.services.demo_decision import Frame

        from .analysis_packet import _indicators

        series = sorted((b for b in rows if b.minutes == 5), key=lambda b: b.end)[-30:]
        if len(series) < 15 or now - series[-1].end > timedelta(minutes=1):
            return
        continuous = all(a.end == b.start for a, b in zip(series, series[1:], strict=False))
        last = series[-1]
        atr = _indicators(h, "M5", series)["atr14"] if continuous else None
        frame = Frame(
            h.epic,
            last.end,
            (),
            (),
            (0, 0, 0),
            continuous,
            last.high - last.low,
            D(atr) if atr else None,
        )
        e = self.prices.get(h.epic)
        self.guard.review(market, now, frame, e.ask - e.bid if e and e.fresh(now) else None)

    def _history(self, market, h, now):
        from .analysis_packet import _h4

        if self.histories.get(h.epic) is h:
            return
        self.histories[h.epic] = h
        if h.basis != "BID":
            return
        d = self.desk
        # A historical REST backfill is descriptive. It cannot certify a live
        # close, end an event hold or advance a simulated trade.
        rows = [
            b
            for b in h.bars
            if b.minutes in (5, 15, 60)
            and b.ready <= now
            and b.end <= now
            and not b.source.startswith("REST")
        ]
        rows.extend(_h4([b for b in rows if b.minutes == 60]))
        holds = self.guard.context(market, now)[0]
        if any(x.kind == "CRITICAL" for x in holds):
            self._review_shock(market, h, rows, now)
        for minutes, label in ((240, "H4"), (60, "H1"), (15, "M15"), (5, "M5")):
            key = h.epic, minutes
            last = self.stamps.get(key)
            bars = sorted(
                (b for b in rows if b.minutes == minutes and (last is None or b.end > last)),
                key=lambda b: b.end,
            )
            for b in bars[-8:]:
                self.stamps[key] = b.end
                if self.experiment:
                    self.experiment.bar(market, h.epic, label, b.end, now, b.high, b.low, b.close)
                if minutes != 5 or h.epic not in d.watches:
                    continue
                w = d.watches[h.epic]
                if w.ended or w.plan.expiry != h.expiry or b.end <= w.armed:
                    continue
                e = Event(
                    h.epic,
                    b.end,
                    now,
                    b.close,
                    b.ask[3] if b.ask and b.ask_ready and b.ask_ready <= now else None,
                    label,
                )
                if any(
                    x.start <= now < x.end and w.plan.direction.lower() in x.sides for x in holds
                ):
                    # An event-backed wait may be reviewed during an embargo,
                    # but no price confirmation can be taken from this interval.
                    continue
                was_completed = w.completed
                d.process(e)
                if (
                    not was_completed
                    and w.completed == now
                    and self.experiment
                    and w.plan.revision not in d.manual
                ):
                    p = w.plan
                    self.experiment.advice(
                        p.market,
                        p.epic,
                        now,
                        p.plan_id,
                        "allow",
                        min(p.expires_at, p.advice_until),
                        side=p.direction,
                        stop=p.stop,
                        target=p.target,
                        bound=p.entry,
                        reference=b.close,
                        horizon=p.horizon_minutes,
                    )

    def _monitor(self, epic, market, expiry, now):
        d = self.desk
        w = d.watches.get(epic)
        p = (
            w.plan
            if w
            else SimpleNamespace(epic=epic, market=market, expiry=expiry, direction="BUY")
        )
        s = self.snapshot(p)
        if hasattr(self, "preparation"):
            self.preparation[epic] = self.preview(epic) if s and s.alert else s
        if w and not w.ended and not w.check_time(now) and w.ended:
            self.log.append(d.scope, now, "expiré", w.plan)
            d._show(w)
        if not s or not s.price.fresh(now):
            if w and not w.ended and not w.suspended:
                w.reason = (
                    "Cotation périmée, indisponible ou contrat hors ligne"
                    " · attendre un nouveau BID/ASK simultané"
                )
                d._show(w)
            return
        if s.alert and w and not w.suspended and not w.ended:
            d.epoch += 1
            if w.plan.steps[0].kind == "EVENT" and not w.completed:
                w.reason = "Fenêtre protégée · " + s.alert
                w.counts.clear()
                w.previous.clear()
            else:
                w.reset(now, s.alert, suspend=True)
            d._show(w)
        if self.prices.get(epic) == s.price:
            return
        self.prices[epic] = s.price
        if self.experiment:
            self.experiment.quote(market, epic, now, s.price.bid, s.price.ask, terms=s.terms)
        if w or epic in d.simulated:
            if not s.alert or not w or w.suspended:
                d.process(s.price)
            elif epic in d.simulated:
                d._mark(s.price)
        if d.pending or d.simulated:
            self.health.record(
                d._scope(),
                "mark",
                uuid4().hex,
                now,
                epic=epic,
                bid=s.price.bid,
                ask=s.price.ask,
                fx=s.terms.fx,
            )
        if d.pending:
            self._manage(s)

    def _manage(self, s):
        from contextlib import ExitStack

        from .dealing import _restore
        from .risk import ExitPolicy, manage_position

        d = self.desk
        for key, data in list(d.pending.items()):
            if (
                not data.get("protected")
                or data["definition"]["epic"] != s.terms.epic
                or key in self.exits
                or data["mode"] != "AUTO"
            ):
                continue
            p = _restore(data["definition"])
            if not exits.due(self, key, p):
                continue
            cfg = protection_settings(self.settings.get(p.epic, {}), data, p.expiry, self.clock())
            stop_floor = s.terms.min_stop
            if stop_floor is None and cfg and data.get("terms", {}).get("min_stop") is not None:
                # The original floor applies only to protective moves on this position.
                cat = self.runtime.read_catalogue()
                row = next((r for r in cat.rows if r.epic == p.epic and r.expiry == p.expiry), None)
                if contract_of(row) and row.cfd_min_distance is not None:
                    stop_floor = max(number(data["terms"]["min_stop"]), row.cfd_min_distance)
            end = min(
                p.thesis_until,
                datetime.fromisoformat(data["opened"]) + timedelta(minutes=p.horizon_minutes)
                if data.get("opened")
                else p.thesis_until,
            )
            action = manage_position(
                p.direction,
                D(data["entry"]),
                D(data.get("stop", p.stop)),
                p.target,
                s.price.bid,
                s.price.ask,
                self.clock(),
                policy=ExitPolicy(
                    end=end,
                    review_at=p.review_at,
                    breakeven_after=cfg.get("breakeven"),
                    trail=cfg.get("trail"),
                    min_stop=stop_floor,
                    price_step=s.terms.price_step,
                ),
                reviewed=key in self.pending_review,
            )
            if action.action == "HOLD":
                continue
            self.notice = f"{p.market} · {action.reason}"
            if action.action == "REVIEW":
                self.pending_review.add(key)
            if (
                action.action not in ("TIGHTEN", "CLOSE")
                or not (d.mode == Mode.AUTO and s.permission or d.protect_only)
                or not d.connected
                or not self.valid
            ):
                continue
            epoch = d.epoch
            with ExitStack() as stack:
                try:
                    broker = stack.enter_context(self.broker())
                    exact = broker.for_manual_cfd(
                        p.epic, currency=s.currency, account_currency=s.account.currency
                    )
                    positions = broker.positions()
                except Exception as exc:
                    exits.read_failed(self, key, p, action, exc)
                    continue
                pos = next(
                    (
                        x
                        for x in positions
                        if x.deal_reference == key
                        and digest(x.deal_id) == data["link"]
                        and x.epic == p.epic
                    ),
                    None,
                )
                if not pos:
                    self.next_sync = self.clock()
                    self.notice = "Position absente · rapprochement requis"
                    continue

                if (
                    pos.stop_level != D(data.get("stop", p.stop))
                    or pos.limit_level != p.target
                    or pos.size != D(data.get("left", data["size"]))
                    or pos.direction.value != p.direction
                    or pos.expiry != p.expiry
                ):
                    self.notice = "Position modifiée · relecture nécessaire"
                    self.next_sync = self.clock()
                    continue

                def guard(expected_epoch=epoch):
                    if (
                        not self.valid
                        or self.desk is not d
                        or d.epoch != expected_epoch
                        or not (d.mode == Mode.AUTO or d.protect_only)
                        or not self.account().confirmed
                        or not s.price.fresh(self.clock())
                        or (
                            self.config is not None
                            and self.preferences().mode != TradingMode.AUTOMATIC
                        )
                    ):
                        raise ValueError("Changement de session ou prix périmé")

                exits.submit(self, exact, pos, key, p, action, guard)

    def update(
        self, identity, connection, followed, targets, histories, commands, *, reconcile=False
    ):
        if (
            reconcile
            or identity != self.identity
            or connection is not getattr(self, "connection", None)
            or (not self.desk and identity and identity[1] == "demo")
        ):
            self.change(identity, connection)
        d = self.desk
        if not d:
            return None
        self.followed = followed
        self.market = {e: m for e, (m, _) in targets.items()}
        self.expiries = {e: x for e, (_, x) in targets.items()}
        now = self.clock()
        reconciled = False
        if now >= self.next_sync:
            self.next_sync = now + timedelta(seconds=30)
            try:
                with self.broker() as broker:
                    d.sync(broker)
                    exits.reconcile(self, broker)
                    if getattr(self, "manual", None):
                        self._sync_manual(broker)
            except Exception as exc:
                d.ready = False
                if isinstance(exc, RuntimeError) and str(exc) == "manual_demo.error.busy":
                    self.next_sync = self.clock() + timedelta(seconds=2)
                    d.reason = "Carnet occupé · entrées suspendues jusqu’à la prochaine lecture"
                else:
                    d.reason = "Lecture du carnet impossible · " + type(exc).__name__
                self._incident(d.reason, transient=_temporary(exc))
            else:
                reconciled = d.ready
                if not reconciled:
                    self._incident(d.reason)
        day = periods(self.clock())[0]
        if day != self.session_day:
            self.restart_pending = False
            self.allow_recovery = False
            self.recovery = None
            self.session_day = day
            if d.mode in (Mode.AUTO, Mode.MANUAL):
                d.deactivate("Nouvelle journée Paris · confirmer la séance", keep_protection=True)
                self.notice = d.transition[1]
                commands = [c for c in commands if c[0] not in ("mode", "confirm", "resume")]
        self._renew_valuation()
        if not self.account().confirmed:
            self._incident("Identité, génération ou connexion DÉMO à vérifier")
        elif self.valuation_issue:
            self._incident(self.valuation_issue, transient=self.valuation_transient)
        self._startup(commands)
        if reconciled:
            self._recover_session(commands)
        # A queued choice invalidates the previous worker. It never grants authority.
        if any(c[0] == "mode" and c[2] == d.scope for c in commands):
            self.valid = self.account().confirmed
        for cmd in commands:
            try:
                self.action(cmd)
                if cmd[0] in ("configure", "references"):
                    self.next_mark = now
            except ValueError as exc:
                self.notice = str(exc)[:155]
                if cmd[0] in ("configure", "references", "flow"):
                    d.deactivate("Vérification non enregistrée · réarmement requis")
                    self.valid = True
                    self.next_mark = now
        if self.boundary:
            self.boundary.poll(self, self.clock())
        self._observe(self.clock())
        self.preparation = {}
        commitments_before = frozenset(d.pending)
        targets = dict(targets)
        for data in d.pending.values():
            p = data["definition"]
            targets.setdefault(p["epic"], (p["market"], p["expiry"]))
        for epic, (market, expiry) in targets.items():
            now = self.clock()
            h = histories.get(epic)
            if h and h.epic == epic and h.expiry == expiry:
                self._history(market, h, now)
            self._monitor(epic, market, expiry, now)
        from .readiness import report

        if commitments_before != d.pending.keys() and d.mode != Mode.SIM:
            # The trigger may just have created a position or an uncertain
            # reservation. Project the new exposure before returning to Qt.
            self.current_account = self.account()
            self.budget = self.risk.observe(self.current_account, self.clock())
        guidance = self._suggestions(self.clock())
        readiness = report(self, guidance, self.clock(), histories)
        durations = self.observed.sample(d, readiness, self.clock())
        return (
            d.scope,
            d._scope(),
            d.mode,
            self.current_account,
            self.budget,
            " · ".join(filter(None, (d.reason, self.valuation_issue))),
            dict(d.cards),
            {
                **self.settings,
                "@guidance": guidance,
                "@readiness": readiness,
                "@durations": durations,
                "@protect": d.protect_only,
                "@restart_enrolled": self.restart_enrolled,
                "@recovery": self.allow_recovery,
                "@incident": self.preparation_reason,
                "@protectable": d.ready
                and not self.exits
                and not d.protect_only
                and any(x.get("protected") and x["mode"] == "AUTO" for x in d.pending.values()),
            },
            self.notice,
            [*self.log.rows(d.scope, limit=60), *self.archive],
        )
