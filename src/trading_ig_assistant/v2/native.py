"""V2 guard around the existing manual DEMO coordinator, including native orders.

This module never calls an adapter directly. Pricing and the last check use the
same RiskBook as the plan desk. A user-entered STOP is not a bounded plan order.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from trading_ig_assistant.adapters.ig_manual_demo import (
    DemoPosition,
    DemoWorkingOrder,
    IGClosedTrade,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.services.manual_demo_execution import (
    DemoAction,
    ManualDemoError,
    ManualDemoExecution,
    ManualDemoNotSentError,
    ManualDemoTicket,
)

from .capital import ZERO, Account, Commitment, ManualLink, number, timestamp
from .risk import RiskBook, Terms, Ticket, _ticket

_EXPOSURE = (DemoAction.OPEN, DemoAction.PENDING_CREATE, DemoAction.PENDING_EDIT)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class ManualFacts:
    account: Account
    terms: Terms
    underlying: str
    bid: Decimal
    ask: Decimal
    idea: str = ""
    local_active: bool = False

    def prices(self, t: ManualDemoTicket) -> tuple:
        """Keep the live spread and the user's two distances at the proposed trigger."""
        side = t.direction.value
        sign = 1 if side == "BUY" else -1
        bid, ask = number(self.bid), number(self.ask)
        spread = ask - bid
        entry = ask if sign == 1 else bid
        if t.action != DemoAction.OPEN:
            entry = number(t.entry_level)
            if sign == 1:
                bid, ask = entry - spread, entry
            else:
                bid, ask = entry, entry + spread
        stop = entry - sign * number(t.stop_distance)
        target = entry + sign * number(t.limit_distance)
        return side, bid, ask, stop, target, entry

    def validate(self, t: ManualDemoTicket, at: datetime) -> None:
        if (
            t.environment is not IGEnvironment.DEMO
            or self.account.environment != "DEMO"
            or self.account.account_id != t.account_ref
            or self.terms.epic != t.epic
            or t.account_currency not in (None, self.account.currency)
            or not self.underlying
            or t.action not in _EXPOSURE
            or not t.ticket_id
        ):
            raise ValueError("Identité du compte ou du contrat non confirmée")
        if t.scanner_signal_id or t.entry_band or t.demo_revision:
            raise ValueError("Un plan conditionnel doit rester dans son suivi local")
        if self.local_active:
            raise ValueError("Une condition locale existe déjà pour cette idée")
        if t.stop_distance is None or t.limit_distance is None:
            raise ValueError("Un stop et une limite chiffrés sont nécessaires")
        if t.good_till_date_utc and timestamp(t.good_till_date_utc) <= timestamp(at):
            raise ValueError("Ordre différé expiré")
        contract = t.cfd_contract
        if contract and (
            self.terms.point_value != contract.point_value
            or contract.epic != t.epic
            or self.terms.min_size != contract.minimum_size
            or contract.size_step is not None
            and contract.size_step != self.terms.size_step
            or Decimal(1).scaleb(-contract.decimal_places) != self.terms.price_step
        ):
            raise ValueError("Contrat manuel modifié")
        if t.action == DemoAction.OPEN and t.quote_price != (
            self.ask if t.direction.value == "BUY" else self.bid
        ):
            raise ValueError("Cours différent du ticket confirmé")
        if t.action != DemoAction.OPEN and t.order_type not in ("STOP", "LIMIT"):
            raise ValueError("Condition non représentable chez le courtier")


def _manual_account(t: ManualDemoTicket) -> Account:
    # Lookup only for a risk-reducing request. Never used as valuation.
    return Account(t.account_ref, "DEMO", t.account_currency or "", None, None, None, None, None)


class ManualGuard:
    """One explicit submit per ticket. Refresh facts at the broker's final callback."""

    def __init__(
        self,
        book: RiskBook,
        facts: Callable[[ManualDemoTicket], ManualFacts],
        clock: Callable[[], datetime],
    ) -> None:
        self.book, self.facts, self.clock = book, facts, clock
        self.last: Ticket | None = None
        self._preview: tuple[ManualDemoTicket, Ticket] | None = None

    def _find(self, a: Account, o: DemoWorkingOrder) -> Commitment | None:
        return next(
            (
                row
                for row in self.book.commitments(a)
                if row.manual
                and row.native
                and row.manual.order_hash == _digest(o.deal_id)
                and row.manual.epic == o.epic
            ),
            None,
        )

    def managed(self, account: Account, order: DemoWorkingOrder) -> bool:
        return self._find(account, order) is not None

    def cancel_candidates(
        self,
        account: Account,
        orders: Iterable[DemoWorkingOrder],
    ) -> tuple[DemoWorkingOrder, ...]:
        keys = self.book.observe(account, self.clock()).cancel_native
        return tuple(
            o
            for o in orders
            if (row := self._find(account, o)) and row.key in keys and row.state == "PENDING"
        )

    def _inputs(self, t: ManualDemoTicket) -> ManualFacts:
        try:
            facts = self.facts(t)
            if not isinstance(facts, ManualFacts):
                raise ValueError("Données financières absentes")
            facts.validate(t, self.clock())
            return facts
        except ManualDemoError as exc:
            raise ValueError("Autorisation ou cotation indisponible") from exc

    def _edit(
        self,
        t: ManualDemoTicket,
        f: ManualFacts,
        at: datetime,
        *,
        claim: bool = False,
        expected: Ticket | None = None,
    ) -> Ticket:
        """Only a non-increasing edit to a recognised native order, using its one slot."""
        b = self.book
        with b._transaction():
            row = self._find(f.account, t.working_order) if t.working_order else None
            if (
                not row
                or row.state != "PENDING"
                or row.filled
                or row.size != t.size
                or row.underlying != f.underlying
                or row.side != t.direction.value
                or row.manual.order_type != t.order_type
                or row.manual.request == t.ticket_id
                or not self._matches(row, t.working_order)
            ):
                return Ticket(("Ordre natif non rapproché ou partiellement exécuté",), ZERO)
            profile = b._profile(row.scope)
            limits = b._observe(f.account, at, f.underlying, profile, exclude=row.key)
            result = _ticket(f.account, profile, limits, f.terms, *f.prices(t), t.size, at)
            if not result.ok:
                return result
            if (
                result.risk > row.risk
                or result.margin > row.margin
                or number(t.stop_distance) > number(row.manual.stop)
            ):
                return result.refused("La modification augmenterait le risque réservé")
            if claim:
                if (
                    expected is None
                    or expected.profile_version != profile.version
                    or expected.risk != result.risk
                    or expected.net != result.net
                    or expected.terms_version != result.terms_version
                ):
                    return result.refused("Aperçu de la modification périmé")
                row.state = "AMENDING"
                row.manual.action = t.action.value
                row.manual.request = t.ticket_id
                row.manual.amendment = dict(
                    risk=str(result.risk),
                    entry=str(result.entry),
                    margin=str(result.margin),
                    stop=str(t.stop_distance),
                    limit=str(t.limit_distance),
                )
                b._record(row, at, "AMENDING", t.ticket_id)
            return result

    def preview(self, ticket: ManualDemoTicket) -> Ticket:
        try:
            f = self._inputs(ticket)
            at = self.clock()
            if ticket.action == DemoAction.PENDING_EDIT:
                result = self._edit(ticket, f, at)
            else:
                result = self.book.quote(
                    f.account,
                    f.terms,
                    *f.prices(ticket),
                    underlying=f.underlying,
                    size=ticket.size,
                    at=at,
                )
        except (ValueError, ArithmeticError) as exc:
            result = Ticket((f"Ticket manuel indisponible · {exc}",), ZERO)
        self.last = result
        self._preview = ticket, result
        return result

    def _require(self, result: Ticket) -> None:
        self.last = result
        if not result.ok:
            raise ManualDemoNotSentError("blocked")

    def submit(
        self,
        execution: ManualDemoExecution,
        ticket: ManualDemoTicket,
        *,
        openings_blocked: bool,
    ) -> tuple[DemoPosition, ...]:
        t = ticket
        if t.environment is not IGEnvironment.DEMO:
            raise ManualDemoNotSentError("blocked")
        if t.action in (DemoAction.STOP, DemoAction.CLOSE):
            return execution.submit(t, openings_blocked=openings_blocked)
        preview = self._preview
        if preview and t.action in _EXPOSURE:
            if preview[0] != t or not preview[1].ok:
                raise ManualDemoNotSentError("changed")
            self._preview = None
        a = _manual_account(t)
        before = None
        known = self._find(a, t.working_order) if t.working_order else None
        if t.action == DemoAction.PENDING_CANCEL and not known:
            # Existing V1 or external orders remain under explicit human control.
            return execution.submit(t, openings_blocked=openings_blocked)
        create = t.action in (DemoAction.OPEN, DemoAction.PENDING_CREATE)
        if t.action in _EXPOSURE:
            if openings_blocked:
                raise ManualDemoNotSentError("blocked")
            try:
                before = self._inputs(t)
                a = before.account
                if create:
                    link = ManualLink(
                        t.epic,
                        t.order_type or "",
                        str(t.stop_distance),
                        str(t.limit_distance),
                        t.ticket_id,
                        t.action.value,
                    )
                    result = self.book.reserve(
                        t.ticket_id,
                        before.idea or t.ticket_id,
                        a,
                        before.terms,
                        *before.prices(t),
                        underlying=before.underlying,
                        size=t.size,
                        at=self.clock(),
                        revision=t.ticket_id,
                        native=t.action == DemoAction.PENDING_CREATE,
                        manual=link,
                    )
                else:
                    result = self._edit(t, before, self.clock())
            except (ValueError, ArithmeticError) as exc:
                result = Ticket((f"Réservation manuelle refusée · {exc}",), ZERO)
            self._require(result)
            if preview and replace(result, as_of=None) != replace(preview[1], as_of=None):
                if create:
                    self.book.release(t.ticket_id, self.clock())
                self._require(result.refused("Conditions financières modifiées depuis l’aperçu"))
        key = t.ticket_id if create else known.key
        claimed = False

        def check() -> None:
            nonlocal claimed
            try:
                if t.action == DemoAction.PENDING_CANCEL:
                    with self.book._transaction():
                        row = self.book._order(key)
                        if not row or not row.pending or row.state != "PENDING":
                            raise ManualDemoNotSentError("working_order_changed")
                        row.manual.request = t.ticket_id
                        row.manual.action = t.action.value
                        row.state = "CANCELLING"
                        self.book._record(row, self.clock(), "CANCELLING", t.ticket_id)
                else:
                    fresh = self._inputs(t)
                    if (
                        fresh.terms != before.terms
                        or fresh.underlying != before.underlying
                        or fresh.idea != before.idea
                        or fresh.account.scope != a.scope
                    ):
                        raise ValueError("Contrat, change ou sous-jacent modifié")
                    if create:
                        checked = self.book.recheck(
                            key,
                            fresh.account,
                            fresh.terms,
                            *fresh.prices(t),
                            underlying=fresh.underlying,
                            at=self.clock(),
                            size=t.size,
                            revision=t.ticket_id,
                        )
                    else:
                        checked = self._edit(t, fresh, self.clock(), claim=True, expected=result)
                    self._require(checked)
                claimed = True
            except (ValueError, ArithmeticError) as exc:
                self.last = Ticket((f"Contrôle final refusé · {exc}",), ZERO)
                raise ManualDemoNotSentError("blocked") from exc

        try:
            positions = execution.submit(t, openings_blocked=openings_blocked, before_send=check)
            if not claimed:
                raise ManualDemoError("uncertain")
            event = execution.terminal_event(t.ticket_id)
            orders = execution.working_orders() if t.action != DemoAction.OPEN else ()
            issue = self._sync_one(
                self.book.commitment(key), positions, orders, event, (), a.currency
            )
            if issue:
                raise ManualDemoError("uncertain")
            return positions
        except Exception as exc:
            definitive = (
                not claimed
                or isinstance(exc, ManualDemoNotSentError)
                or isinstance(exc, ManualDemoError)
                and exc.code == "rejected"
            )
            row = self.book.commitment(key)
            if row and row.pending:
                if not definitive:
                    self.book.uncertain(key, self.clock())
                elif create:
                    self.book.release(key, self.clock())
                elif claimed:
                    self._restore_pending(key)
            raise

    def _restore_pending(self, key: str) -> None:
        with self.book._transaction():
            row = self.book._order(key)
            if row and row.pending:
                row.manual.amendment = None
                row.manual.action = ""
                row.state = "PENDING"
                self.book._record(row, self.clock(), "REQUEST_REJECTED")

    @staticmethod
    def _matches(row: Commitment, o: DemoWorkingOrder) -> bool:
        return (
            row.manual.epic == o.epic
            and row.side == o.direction.value
            and row.pending == o.size
            and row.manual.order_type == o.order_type
            and row.entry == o.level
            and number(row.manual.stop) == o.stop_distance
            and number(row.manual.limit) == o.limit_distance
            and row.manual.order_hash == _digest(o.deal_id)
        )

    def _confirmed(
        self,
        row: Commitment,
        event: JournalEvent | None,
    ) -> Commitment:
        """Restore exact identity from the V1 terminal journal without retaining the raw deal ID."""
        if not event or event.correlation_id != row.manual.request or not row.manual.action:
            return row
        action = row.manual.action
        if event.payload.get("action") != action:
            return row
        if event.event_type in ("ig_demo_rejected", "ig_demo_cancelled"):
            if action in (DemoAction.OPEN, DemoAction.PENDING_CREATE):
                self.book.release(row.key, self.clock())
            else:
                self._restore_pending(row.key)
            return self.book.commitment(row.key)
        if event.event_type != "ig_demo_confirmed":
            return row
        stamp = event.payload.get("position_fingerprint")
        with self.book._transaction():
            current = self.book._order(row.key)
            link = current.manual
            if link.request != row.manual.request or link.action != action:
                return current
            if action == DemoAction.PENDING_EDIT and link.amendment:
                values = link.amendment
                current.risk = number(values["risk"])
                current.margin = number(values["margin"])
                current.entry = number(values["entry"])
                link.stop, link.limit = values["stop"], values["limit"]
                link.amendment = None
            if action == DemoAction.PENDING_CREATE and stamp:
                link.order_hash = stamp
            if action == DemoAction.OPEN and stamp:
                link.position_hash = stamp
            if action == DemoAction.PENDING_CANCEL:
                link.cancelled = event.payload.get("effect") == "working_order_deleted"
            link.action = ""
            self.book._record(current, self.clock(), "MANUAL_CONFIRMED", link.request)
            return current

    def _sync_one(
        self,
        row: Commitment,
        positions: tuple[DemoPosition, ...],
        orders: tuple[DemoWorkingOrder, ...],
        event: JournalEvent | None,
        closed: tuple[IGClosedTrade, ...],
        currency: str,
    ) -> str:
        row = self._confirmed(row, event)
        link = row.manual
        now = self.clock()
        matched = [
            p
            for p in positions
            if p.deal_reference == row.key
            or (_digest(p.deal_id) in (link.position_hash, link.order_hash))
        ]
        working = [o for o in orders if _digest(o.deal_id) == link.order_hash]
        if len(matched) > 1 or len(working) > 1:
            return "Plusieurs opérations possibles pour un même ticket"
        # Always check fills before applying cancellation, including when both race.
        if matched:
            p = matched[0]
            if (
                p.epic != link.epic
                or p.direction.value != row.side
                or p.size > row.size
                or link.position_hash
                and _digest(p.deal_id) != link.position_hash
            ):
                return "Position manuelle incompatible avec l’ordre"
            sign = 1 if row.side == "BUY" else -1
            protected = (
                p.stop_level is not None
                and (p.level - p.stop_level) * sign <= number(link.stop)
                and p.limit_level == p.level + sign * number(link.limit)
            )
            if not link.executed_entry:
                with self.book._transaction():
                    current = self.book._order(row.key)
                    current.manual.position_hash = _digest(p.deal_id)
                    current.manual.executed_entry = str(p.level)
                    self.book._record(current, now, "MANUAL_MATCH")
            if p.size > row.live:
                self.book.fill(
                    row.key,
                    _digest(f"{p.deal_id}|{p.size}"),
                    p.size - row.live,
                    now,
                    price=p.level,
                    protected=protected,
                )
            elif row.protected != protected or row.state == "UNKNOWN" or row.incident:
                self.book.protect(row.key, now, confirmed=protected)
            row = self.book.commitment(row.key)
            if not protected or row.incident:
                return row.incident or "Protection manuelle non confirmée"
        if row.live and (not matched or matched[0].size < row.live):
            link = row.manual
            for trade in sorted(closed, key=lambda item: item.closed_at_utc):
                if (
                    not link.position_hash
                    or _digest(trade.reference) != link.position_hash
                    or trade.currency != currency
                    or not trade.signed_size
                    or trade.exit is None
                    or trade.entry != number(link.executed_entry)
                ):
                    continue
                event_id = _digest(
                    f"{link.position_hash}|{timestamp(trade.closed_at_utc)}|"
                    f"{trade.signed_size}|{trade.exit}"
                )
                self.book.close_position(
                    row.key,
                    event_id,
                    abs(trade.signed_size),
                    trade.realized_pnl,
                    trade.closed_at_utc,
                )
            row = self.book.commitment(row.key)
            if row.live != (matched[0].size if matched else ZERO):
                return "Résultat de position manuelle à rapprocher"
        if row.pending:
            if working:
                if not self._matches(row, working[0]):
                    return "Ordre natif modifié hors de l’application"
                if link.cancelled or link.action in (
                    DemoAction.PENDING_CANCEL,
                    DemoAction.PENDING_EDIT,
                ):
                    return "Modification ou annulation non confirmée"
                if row.state != "PENDING":
                    self.book.pending(row.key, now)
            elif link.cancelled:
                self.book.release(row.key, now)
            else:
                return "Ordre manuel à rapprocher"
        return ""

    def sync(
        self,
        account: Account,
        positions: Iterable[DemoPosition],
        orders: Iterable[DemoWorkingOrder],
        *,
        journal: JournalEventRepository | None = None,
        closed: Iterable[IGClosedTrade] = (),
    ) -> tuple[str, ...]:
        if account.environment != "DEMO" or not account.confirmed:
            return ("Compte DÉMO à confirmer",)
        positions, orders, closed = tuple(positions), tuple(orders), tuple(closed)
        issues = []
        for row in self.book.commitments(account):
            if not row.manual:
                continue
            event = (
                journal.event(account.account_id, row.manual.request + ":terminal")
                if journal
                else None
            )
            issue = self._sync_one(row, positions, orders, event, closed, account.currency)
            if issue:
                issues.append(issue)
        return tuple(issues)
