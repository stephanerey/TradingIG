"""Directional DEMO replay for 18 December. No broker connection, no provider or account settings.

The journal is the source of the original technical signals. Simulations using a last
observed candle pair as a hypothetical fill are reported *separately* from IG events.
Run from the root with python -m scripts.replay_demo_decision.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal as D
from itertools import groupby
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import cast

from scripts.replay_analysis_cases import archive, check, dt
from scripts.replay_demo_night import DEMO, FAVOURITES, START, _catalogue, _last, _signals
from scripts.replay_price_minutes import _bar
from scripts.replay_timeframes import load
from trading_ig_assistant.adapters.ig_manual_demo import (
    DemoConfirmation,
    DemoDayLedger,
    DemoPosition,
    IGManualDemoAdapter,
    _parse_market,
    cash_cfd_terms_from_market_details,
)
from trading_ig_assistant.app.config import default_paper_database_path
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.analysis import IndicatorInput
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.demo_decision import (
    PROFILE,
    STRATEGIES,
    Candidate,
    Evidence,
    Frame,
    evaluate,
)
from trading_ig_assistant.services.demo_guard import DemoGuard
from trading_ig_assistant.services.historical_timeframe_comparison import MAX_BARS, MINUTE, Minute
from trading_ig_assistant.services.indicator_service import _ema_series_values
from trading_ig_assistant.services.manual_demo_execution import (
    DemoQuote,
    ManualDemoError,
    ManualDemoExecution,
    _bid_distances,
    _within_distance_rules,
)
from trading_ig_assistant.services.market_plan_service import cfd_entry_and_exits
from trading_ig_assistant.services.market_watch_service import _recent_items
from trading_ig_assistant.services.price_minute_archive import (
    PRICE_EPICS,
    PRICE_EVENT,
    decode_demo_price,
)
from trading_ig_assistant.services.scanner_preview_service import (
    default_scanner_strategy_profile,
    evaluate_technical_strategies,
)

IEN = "IX.D.NASDAQ.IEN.IP"
CSV_BASE = (
    Path(__file__).resolve().parents[1] / "docs/codex/tasks/2026-12-18_cfd-nuit/scanner-matin.csv"
)
SLOTS = ("07:46", "07:48", "07:55")
END = "2026-12-18T13:00:00"
WINDOWS = {
    "initial": (START, "2026-12-18T00:47:00"),
    "night": ("2026-12-18T00:55:14", "2026-12-18T06:58:00"),
    "reference": ("2026-12-18T07:19:35", "2026-12-18T08:30:00"),
    "later": ("2026-12-18T08:30:00", END),
}
ACCOUNT = "offline-demo-control"
PREFERENCES = AccountTradingPreferences(mode=TradingMode.AUTOMATIC, approved_strategies=STRATEGIES)
EQUITY = D("10000")
ZERO = D(0)


def _reference(path=CSV_BASE):
    """Reconstruct the archived comparator. Its weights are never used by the new engine."""
    indexed = Counter()
    neutral = set()
    with path.open(encoding="utf-8") as file:
        for row in csv.DictReader(file):
            indexed[
                (
                    dt(row["evaluation_utc"]),
                    dt(row["signal_utc"]),
                    row["epic"],
                    row["strategy"],
                    row["side"],
                    D(row["rank"]) if row["rank"] else None,
                    row["decision"],
                )
            ] += 1
            if row["epic"] == IEN:
                weights = ("technical", "reward_risk", "execution_cost", "data_quality")
                score = sum(D(row[k]) * D(row[k + "_weight"]) for k in weights)
                if (score + 75 * 15) / 85 >= 75:
                    neutral.add((row["signal_utc"], row["side"]))
    return indexed, Counter(side for _, side in sorted(neutral))


def _verify_reference(batch):
    original, neutral = _reference()
    start, end = (dt(t + "Z") for t in WINDOWS["reference"])
    observed = Counter()
    for now, epic, payload in batch:
        sig, old = payload["signal"], payload["scanner"]
        if start <= now < end and sig["side"] in ("buy", "sell"):
            rank = old["ranking_score"]
            observed[
                (
                    now,
                    dt(sig["generated_at_utc"]),
                    epic,
                    sig["strategy_id"],
                    sig["side"],
                    D(str(rank)).quantize(D("0.01")) if rank is not None else None,
                    old["recommendation"],
                )
            ] += 1
    check(original == observed, "Different archive or missing reference signals")
    return {"matched_csv_rows": observed.total(), "legacy_ien_neutral_minutes": neutral}


@dataclass(frozen=True)
class Pair:
    bar: Minute
    observed: datetime
    run: str

    def quote(self, now):
        if self.bar.available > now:
            return None
        return DemoQuote(self.bar.bid.close, self.bar.ask.close, self.observed, self.bar.available)


def _events(db, kind, start):
    for uid, stamp, cid, scope, epic, payload in db.execute(
        "SELECT event_id,timestamp_utc,correlation_id,account_ref,instrument_id,payload_json "
        "FROM journal_events WHERE event_type=? AND timestamp_utc>=? AND timestamp_utc<? "
        "ORDER BY sequence",
        (kind, start, END),
    ):
        yield JournalEvent(uid, dt(stamp), kind, cid, scope, epic, json.loads(payload))


def _pairs(db):
    owners = db.execute(
        "SELECT DISTINCT account_ref FROM market_candles WHERE environment='demo' "
        "AND timestamp_utc>=? AND timestamp_utc<? AND source_epic IN (?,?,?,?)",
        (START, END, *FAVOURITES),
    ).fetchall()
    check(len(owners) == 1, "Ambiguous account")
    owner = owners[0][0]
    pairs = {key: {} for key in FAVOURITES}
    for epic in set(FAVOURITES) - PRICE_EPICS:
        bars, _ = load(db, owner, epic, START, END)
        pairs[epic] = {t: Pair(bar, t + MINUTE, "CHART") for t, bar in bars.items()}
    for event in _events(db, PRICE_EVENT, START):
        bar = decode_demo_price(event)
        check(bar is not None and bar.account_ref == owner, "Unverified PRICE pair")
        t = bar.bid.timestamp
        check(t not in pairs[bar.epic], "Duplicate PRICE minute")
        minute = Minute(bar.epic, _bar(bar.bid), _bar(bar.ask), bar.available)
        pairs[bar.epic][t] = Pair(minute, bar.last, bar.run)
    return pairs


def _m5(bars, closed, now, depth, periods):
    """Only contiguous, available, UTC-aligned M5 buckets from the same feed run."""
    fast, slow, slope = periods
    values = []
    run = None
    for i in range(1, depth + 1):
        t = closed - i * MINUTE
        pair = bars.get(t)
        if not pair or pair.bar.available > now or (run and pair.run != run):
            break
        run = pair.run
        if i >= 5 and t.minute % 5 == 0:
            values.append(bars[t + 4 * MINUTE].bar.bid.close)
    if len(values) < slow + slope:
        return "unknown"
    values.reverse()
    quick = _ema_series_values(values, fast)[-1]
    long = _ema_series_values(values, slow)
    if quick > long[-1] > long[-1 - slope]:
        return "buy"
    if quick < long[-1] < long[-1 - slope]:
        return "sell"
    return "flat"


def _candidate(payload):
    sig = payload["signal"]
    levels = tuple(map(D, (*sig["entry_zone"], sig["invalidation"], sig["target"])))
    check(
        payload["closed_candle_window"]["timeframe"] == "M1"
        and "price_basis:bid" in sig["provenance"],
        "Wrong signal basis",
    )
    quality = next(c for c in payload["scanner"]["components"] if c["name"] == "data_quality")
    return Candidate(
        sig["signal_id"],
        sig["strategy_id"],
        sig["side"],
        dt(sig["generated_at_utc"]),
        dt(sig["valid_until_utc"]),
        levels,
        sig["data_state"] == "ready" and not quality["veto"],
    )


def _technical(payloads, at, bars, previous):
    candidates = tuple(_candidate(p) for p in payloads)
    row = payloads[0]
    epic = row["signal"]["instrument_id"]
    closed = candidates[0].start
    check(all(c.start == closed for c in candidates), "Mixed closes")
    profile = row["resolved_strategy_profiles"][0]["profile"]["trend_follow"]
    periods = tuple(profile[k] for k in ("fast_ema_period", "slow_ema_period", "slope_lookback"))
    depth = row["closed_candle_window"]["used_closed_candles"]
    m5 = _m5(bars, closed, at, depth, periods)
    pair = bars.get(closed - MINUTE)
    current = pair is not None and pair.bar.available <= at
    span = pair.bar.bid.high - pair.bar.bid.low if current else ZERO
    atr = dict(row["signal"]["features"]).get("atr")
    frame = Frame(
        epic,
        closed,
        tuple((s.strategy, s.side) for s in previous if s.ready and s.start + MINUTE == closed),
        ((5, m5),),
        periods,
        closed <= at < closed + MINUTE,
        span,
        D(atr) if atr else None,
    )
    return Evidence(
        ACCOUNT, 1, row["input_audit"]["market"], epic, "AUTO_DEMO", STRATEGIES, frame
    ), candidates


class Fill:
    """Synthetic flat portfolio; this object owns no IG adapter or client."""

    environment = DEMO

    def __init__(self, quote, contract, body, equity):
        self.quote, self.cfd_contract = quote, contract
        self.snapshot = replace(_parse_market(body), bid=quote.bid, offer=quote.offer)
        self.equity = equity
        self.position = None
        self.calls = 0

    def accounts(self):
        return (
            Account(
                ACCOUNT,
                "Replay",
                "CFD",
                "EUR",
                float(self.equity),
                float(self.equity),
                0,
                0,
                raw={"status": "ENABLED"},
            ),
        )

    def market(self, epic):
        check(epic == self.snapshot.epic, "Mixed markets")
        return self.snapshot

    def positions(self):
        return (self.position,) if self.position else ()

    def working_orders(self):
        return ()

    def daily_ledger(self, **kwargs):
        return DemoDayLedger(self.equity - EQUITY, False, False, 0)

    def open_position(
        self,
        *,
        epic,
        direction,
        size,
        currency,
        expiry,
        deal_reference,
        before_send,
        stop_distance,
        limit_distance,
    ):
        before_send()
        self.calls += 1
        check(self.calls == 1 and epic == self.cfd_contract.epic, "Duplicate or wrong contract")
        sign = 1 if direction.value == "BUY" else -1
        price = self.quote.offer if sign == 1 else self.quote.bid
        self.position = DemoPosition(
            "simulated",
            deal_reference,
            epic,
            direction,
            size,
            currency,
            price,
            price - sign * stop_distance,
            price + sign * limit_distance,
            False,
            False,
            self.cfd_contract.instrument_type,
            self.cfd_contract.contract_size,
            "TRADEABLE",
            expiry,
        )
        return deal_reference

    def confirmation(self, reference):
        p = self.position
        return DemoConfirmation(
            reference,
            p.deal_id,
            "ACCEPTED",
            "OPEN",
            p.direction,
            p.epic,
            p.size,
            p.level,
            p.stop_level,
            (),
            limit_level=p.limit_level,
        )


def _trial(
    journal, now, ev, candidates, assessment, quote, details, audit, equity, *, preview=False
):
    contract = cash_cfd_terms_from_market_details(
        details,
        expected_epic=ev.epic,
        environment=DEMO,
    )
    if not contract or contract.expiry != audit["verified_expiry"]:
        raise ManualDemoError("contract_unverified")
    rate = audit["fx_rate"]
    # Reuse the already observed rate of this evaluation, with no price from any other row.
    fx = None
    if (
        rate
        and rate["account_currency"] == "EUR"
        and rate["contract_currency"] == contract.currency
    ):
        fx = DemoQuote(D(rate["bid"]), D(rate["offer"]), now, now)
    actor = Fill(quote, contract, details, equity)
    sig = assessment.signal
    low, high, stop, limit = sig.geometry

    def authorized(ticket):
        current = evaluate(ev, candidates, now=now, expected_revision=ticket.demo_revision)
        return current.decision.eligible and ticket.scanner_signal_id == current.signal.uid

    execution = ManualDemoExecution(
        cast(IGManualDemoAdapter, actor),
        ACCOUNT,
        journal,
        lambda: quote,
        now=lambda: now,
        sleep=lambda _: None,
        portfolio_preferences=PREFERENCES,
        fx_quote=lambda _: fx,
        opening_authorized=lambda: True,
        scanner_authorized=authorized,
        mutation_authorized=lambda: True,
        allow_published_fee=True,
    )
    ticket = execution.prepare_scanner_open(
        "TIGD" + assessment.decision.revision[:24],
        sig.side.upper(),
        signal_id=sig.uid,
        entry_band=(low, high),
        stop_level=stop,
        target_level=limit,
        demo_revision=assessment.decision.revision,
        minimum_net_ratio=PROFILE.minimum_net_ratio,
    )
    if preview:
        check(actor.calls == 0, "Preview sent")
        return ticket
    execution.submit(ticket, openings_blocked=False)
    check(actor.calls == 1, "Missing simulated call")
    return ticket, actor.position, contract.point_value


def _failure(code, signal, quote, details):
    if code != "invalid_input":
        return code
    market = replace(_parse_market(details), bid=quote.bid, offer=quote.offer)
    stop, limit = _bid_distances(
        OrderDirection(signal.side.upper()),
        quote.bid,
        quote.offer,
        signal.geometry[2:],
        market.decimal_places,
    )
    issues = [
        name
        for name, distance in (("STOP_DISTANCE", stop), ("LIMIT_DISTANCE", limit))
        if not _within_distance_rules(distance, market, quote)
    ]
    return "|".join(issues) or code


def _exit(bars, closed, end, position, ticket, point_value):
    """Evaluate outcomes after the decision. Never apply the entry minute's full OHLC blindly."""
    sign = 1 if position.direction.value == "BUY" else -1
    stop, limit = position.stop_level, position.limit_level
    for offset in range(MAX_BARS):
        t = closed + offset * MINUTE
        pair = bars.get(t)
        if not pair or pair.bar.available >= end or pair.run != bars[closed - MINUTE].run:
            return "CENSORED", end, None
        bar = pair.bar.bid if sign == 1 else pair.bar.ask
        lo, hi = (bar.low, bar.high) if sign == 1 else (bar.high, bar.low)
        stopped = sign * (lo - stop) <= 0
        reached = sign * (hi - limit) >= 0
        if not offset and (stopped or reached):
            return "PARTIAL_BOTH" if stopped and reached else "PARTIAL", pair.bar.available, None
        if sign * (bar.open - stop) <= 0:
            state, price = "STOP_GAP", bar.open
        elif sign * (bar.open - limit) >= 0:
            state, price = "LIMIT_GAP", limit
        elif stopped and reached:
            return "AMBIGUOUS", pair.bar.available, None
        elif stopped:
            state, price = "STOP", stop
        elif reached:
            state, price = "LIMIT", limit
        elif offset + 1 == MAX_BARS:
            state, price = "DURATION", bar.close
        else:
            continue
        pnl = sign * (price - position.level) * position.size * point_value
        if ticket.fx_rate:
            pnl = ticket.fx_rate.gain(pnl) if pnl >= 0 else -ticket.fx_rate.loss(-pnl)
        return state, pair.bar.available, pnl - ticket.commission_cost
    raise AssertionError("Missing exit")


def _aggregate(rows):
    groups = {}
    for epic in FAVOURITES:
        for side in ("buy", "sell"):
            group = [r for r in rows if r["epic"] == epic and r["side"] == side]
            totals = {
                k: sum(r[k] for r in group)
                for k in (
                    "signals",
                    "old_candidates",
                    "raw_episode",
                    "episode",
                    "autonomous",
                    "candidate",
                    "ready",
                    "calls",
                    "confirmed",
                )
            }
            known = [r["pnl"] for r in group if r["pnl"] is not None]
            groups[epic + " " + side] = {
                **totals,
                "minutes": len(group),
                "veto": Counter(r["reason"] for r in group if not r["confirmed"]),
                "exits": Counter(r["exit"] for r in group if r["confirmed"]),
                "known": len(known),
                "net_eur": str(sum(known).quantize(D("0.01"))) if known else None,
            }
    return groups


def _structure(bars, closed, row):
    """Descriptive only. Exclude the signal M1 itself from both structural extremes."""
    at = dt(row["at"])
    signal = bars.get(closed - MINUTE)
    if not signal or not closed <= at < closed + MINUTE:
        return {"status": "PRICE_UNAVAILABLE"}
    quote = signal.quote(at)
    if not quote or quote.spread_at(at) is None:
        return {"status": "PRICE_UNAVAILABLE"}
    if not row["recorded_spread"] or quote.spread_at(at) != D(row["recorded_spread"]):
        return {"status": "SPREAD_MISMATCH"}
    prior = []
    for offset in range(1, 22):
        timestamp = closed - offset * MINUTE
        pair = bars.get(timestamp)
        if (
            not pair
            or pair.bar.epic != row["epic"]
            or pair.bar.bid.timestamp_utc != timestamp
            or pair.run != signal.run
            or pair.bar.available > at
        ):
            return {"status": "INCOMPLETE_SERIES"}
        if offset > 1:
            prior.append(pair.bar.bid)
    support = min(bar.low for bar in prior)
    resistance = max(bar.high for bar in prior)
    buy = row["side"] == "buy"
    sign = 1 if buy else -1

    def levels(stop, target):
        entry, liquidation, goal = cfd_entry_and_exits(
            buy=buy,
            bid=quote.bid,
            ask=quote.offer,
            signal_price=quote.bid,
            invalidation=stop,
            target=target,
        )
        risk = (entry - liquidation) * sign
        reward = (goal - entry) * sign
        return {
            "entry": entry,
            "stop": liquidation,
            "target": goal,
            "gross_ratio": reward / risk if min(risk, reward) > 0 else None,
        }

    baseline = levels(row["invalidation"], row["target"])
    alternative = levels(support, resistance) if buy else levels(resistance, support)
    return {
        "support": support,
        "resistance": resistance,
        "current": baseline,
        "structural": alternative,
        "status": "COMPARABLE"
        if baseline["gross_ratio"] and alternative["gross_ratio"]
        else "CURRENT_UNORIENTED"
        if not baseline["gross_ratio"]
        else "STRUCTURE_UNORIENTED",
    }


def _compare_structure(rows, closes, pairs):
    """Run after the complete window, with no route back to trading decisions."""
    groups = {}
    examples = []
    for row, closed in zip(rows, closes, strict=True):
        epic = row["epic"]
        result = _structure(pairs[epic], closed, row)
        groups.setdefault(epic + " " + row["side"], []).append(result)
        if epic == IEN and closed.strftime("%H:%M") in SLOTS:
            examples.append({"at": row["at"], "side": row["side"], **result})
    summary = {}
    for key, group in groups.items():
        comparable = [r for r in group if r["status"] == "COMPARABLE"]
        summary[key] = {
            "status": Counter(r["status"] for r in group),
            "median_gross_ratio": {
                name: median(r[name]["gross_ratio"] for r in comparable) if comparable else None
                for name in ("current", "structural")
            },
        }
    return {"by_side": summary, "ien_examples": examples}


def _run(batch, pairs, catalogue, history, journal, start, end):
    rows = []
    closes = []
    previews = []
    previous, raw_deadlines, deadlines = {}, {}, {}
    sent = set()
    accounts = {epic: [EQUITY, EQUITY, ZERO] for epic in FAVOURITES}
    pending = {}
    guard = DemoGuard(journal)
    history = iter(history)
    event = next(history, None)
    old = Counter()
    for (at, epic), records in groupby(batch, key=lambda x: x[:2]):
        if not start <= at < end:
            continue
        while event is not None and event.timestamp_utc <= at:
            when = event.timestamp_utc
            calendar, news = _recent_items((event,), when, for_scoring=True)
            guard.receive((*calendar, *news), when)
            event = next(history, None)
        payloads = [x[2] for x in records if x[2]["signal"]["side"] in ("buy", "sell")]
        if not payloads:
            continue
        for p in payloads:
            check(dt(p["evaluation"]["evaluated_at_utc"]) <= at, "Future evaluation")
            old["signals"] += 1
            if p["scanner"]["ranking_score"] is None:
                old["unranked"] += 1
            else:
                old[p["scanner"]["recommendation"]] += 1
        bars = pairs[epic]
        ev, candidates = _technical(payloads, at, bars, previous.get(epic, ()))
        previous[epic] = candidates
        closed = ev.frame.closed
        pair = bars.get(closed - MINUTE)
        quote = pair.quote(at) if pair else None
        spread = quote.spread_at(at) if quote else None
        guard.review(ev.market, at, ev.frame, spread)
        holds, material, revision = guard.context(ev.market, at)
        technical = evaluate(ev, candidates, now=at)
        # No qualified advice existed on this historical build. Do not transmute
        # a legacy watch assessment into a structured Plans response.
        ev = replace(ev, holds=holds, material_at=material, revision=revision)
        costs = {
            p["signal"]["signal_id"]: "|".join(p["input_audit"]["cost_issues"]) for p in payloads
        }
        candidates = tuple(replace(c, cost_issue=costs[c.uid]) for c in candidates)
        assessed = evaluate(ev, candidates, now=at)
        sig = assessed.signal or candidates[0]
        audit = next(p["input_audit"] for p in payloads if p["signal"]["signal_id"] == sig.uid)
        key = epic, sig.side
        raw_episode = key not in raw_deadlines or sig.start >= raw_deadlines[key]
        raw_deadlines[key] = max(raw_deadlines.get(key, sig.expiry), sig.expiry)
        if epic in pending and pending[epic][0] <= at:
            _, pnl = pending.pop(epic)
            _realize(accounts[epic], pnl)
        row = dict(
            at=at.isoformat(),
            epic=epic,
            side=sig.side,
            signals=len(payloads),
            old_candidates=sum(p["scanner"]["recommendation"] == "candidate" for p in payloads),
            raw_episode=int(raw_episode),
            episode=0,
            selected=sig.strategy,
            m5=dict(ev.frame.trends)[5],
            confirmation=", ".join(assessed.confirmations),
            autonomous=int(technical.decision.eligible),
            candidate=int(assessed.decision.eligible),
            gpt=assessed.advice,
            bid=quote.bid if quote else None,
            ask=quote.offer if quote else None,
            recorded_spread=audit["simultaneous_spread"],
            low=sig.geometry[0],
            high=sig.geometry[1],
            invalidation=sig.geometry[2],
            target=sig.geometry[3],
            decision=assessed.decision.state,
            ready=0,
            calls=0,
            confirmed=0,
            size=None,
            entry=None,
            stop=None,
            limit=None,
            ratio=None,
            loss=None,
            gain=None,
            reason=(
                assessed.decision.reason
                if assessed.decision.state == "BLOCKED"
                else assessed.decision.state
            ),
            exit=None,
            outcome_at=None,
            pnl=None,
        )
        rows.append(row)
        closes.append(closed)
        if not assessed.decision.eligible:
            continue
        # TradingWorkflow receives only qualified ideas. A raw, unconfirmed
        # direction does not extend an existing qualified episode.
        if at >= deadlines.get(key, at):
            row["episode"] = 1
            sent.discard(key)
        until = assessed.decision.valid_until or sig.expiry
        deadlines[key] = max(deadlines.get(key, until), until)
        detail = _last(catalogue[epic], at)
        if not detail:
            row["reason"] = "MISSING_CONTRACT"
        elif audit["cost_issues"]:
            row["reason"] = "|".join(audit["cost_issues"])
        elif not quote or spread is None:
            row["reason"] = "PAIR_UNVERIFIABLE"
        elif not audit["simultaneous_spread"] or spread != D(audit["simultaneous_spread"]):
            row["reason"] = "PAIR_SPREAD_MISMATCH"
        if row["reason"] != assessed.decision.state:
            continue
        if epic == IEN and closed.strftime("%H:%M") in SLOTS:
            # Price each selected hypothesis independently, without a second opening attempt.
            ticket = _trial(
                journal,
                at,
                ev,
                candidates,
                assessed,
                quote,
                detail[1],
                audit,
                EQUITY,
                preview=True,
            )
            sign = 1 if sig.side == "buy" else -1
            entry = quote.offer if sign == 1 else quote.bid
            previews.append(
                {
                    "at": at.isoformat(),
                    "side": sig.side,
                    "entry": entry,
                    "size": ticket.size,
                    "stop": entry - sign * ticket.stop_distance,
                    "limit": entry + sign * ticket.limit_distance,
                    "loss_eur": ticket.estimated_loss_at_stop,
                    "gain_eur": ticket.estimated_net_target_gain,
                    "ratio": ticket.estimated_net_ratio,
                    "fees_eur": ticket.commission_cost,
                    "fx": audit["fx_rate"],
                    "revision": assessed.decision.revision,
                }
            )
        if key in sent:
            row["reason"] = "DUPLICATE"
        elif epic in pending:
            row["reason"] = "SIM_POSITION_ACTIVE"
        else:
            try:
                ticket, position, point = _trial(
                    journal,
                    at,
                    ev,
                    candidates,
                    assessed,
                    quote,
                    detail[1],
                    audit,
                    accounts[epic][0],
                )
            except ManualDemoError as error:
                row["reason"] = _failure(error.code, sig, quote, detail[1])
                continue
            sent.add(key)
            result, available, pnl = _exit(bars, closed, end, position, ticket, point)
            pending[epic] = (available, pnl)
            row.update(
                ready=1,
                calls=1,
                confirmed=1,
                size=ticket.size,
                entry=position.level,
                stop=position.stop_level,
                limit=position.limit_level,
                ratio=ticket.estimated_net_ratio,
                loss=ticket.estimated_loss_at_stop,
                gain=ticket.estimated_net_target_gain,
                reason="SIM_CONFIRMED",
                exit=result,
                outcome_at=available.isoformat(),
                pnl=pnl,
            )
    for epic, (_, pnl) in pending.items():
        _realize(accounts[epic], pnl)
    resolved = {r["epic"] for r in rows if r["pnl"] is not None}
    return rows, {
        "from_utc": start.isoformat(),
        "until_exclusive_utc": end.isoformat(),
        "baseline": dict(old),
        "minutes": len(rows),
        "ien_previews": previews,
        "m5_available": sum(r["m5"] != "unknown" for r in rows),
        "by_side": _aggregate(rows),
        "structure20": _compare_structure(rows, closes, pairs),
        "max_drawdown_realized_eur": {
            k: str(v[2].quantize(D("0.01"))) if k in resolved else None for k, v in accounts.items()
        },
    }


def _realize(account, pnl):
    if pnl is not None:
        account[0] += pnl
        account[1] = max(account[0], account[1])
        account[2] = max(account[2], account[1] - account[0])


def _night_example(pairs):
    """Independent 24-minute PRICE prefix. The running scanner had one more partial M1."""
    at = dt("2026-12-18T00:39:00.172068Z")
    closed = at.replace(microsecond=0)
    subset = [pairs[IEN][closed - n * MINUTE] for n in range(24, 0, -1)]
    check(
        len({bar.run for bar in subset}) == 1 and all(bar.bar.available <= at for bar in subset),
        "Unverified PRICE prefix",
    )
    data = IndicatorInput(IEN, "M1", "PRICE", "bid", tuple(pair.bar.bid for pair in subset))
    signals = evaluate_technical_strategies(data, default_scanner_strategy_profile())
    chosen = next(s for s in signals if s.strategy_id == "trend_follow")
    quote = subset[-1].quote(at)
    low, high = chosen.entry_zone
    check(low <= quote.bid <= high < quote.offer, "Night case differs")
    entry, stop, target = cfd_entry_and_exits(
        buy=True,
        bid=quote.bid,
        ask=quote.offer,
        signal_price=quote.bid,
        invalidation=chosen.invalidation,
        target=chosen.target,
    )
    return {
        "at_utc": at.isoformat(),
        "bid": quote.bid,
        "ask": quote.offer,
        "zone": [low, high],
        "stop": stop,
        "target": target,
        "entry": entry,
        "gross_ratio": (target - entry) / (entry - stop),
        "net_ratio": None,
        "issue": "FX_UNVERIFIABLE",
    }


def replay(path: Path):
    result = {
        "version": PROFILE.version,
        "strategies": STRATEGIES,
        "equity_test_eur_per_epic": EQUITY,
        "minimum_net_ratio": PROFILE.minimum_net_ratio,
        "structured_advice": "NOT_RECORDED",
        "windows": {},
    }
    details = []
    with archive(path) as db, TemporaryDirectory() as work:
        plans = [
            (at, json.loads(payload)["result"])
            for at, payload in db.execute(
                "SELECT timestamp_utc,payload_json FROM journal_events "
                "WHERE event_type='market_plan_analysis' AND timestamp_utc>=? "
                "AND timestamp_utc<? ORDER BY sequence",
                ("2026-12-18T00:00:00", END),
            )
        ]
        check(
            all(
                not item
                or (item.get("prompt_version") == "market-plans:v3" and not item.get("advice"))
                for _, item in plans
            ),
            "Archive contains another Plans schema. Re-qualify historical advice first.",
        )
        result["legacy_plans_v3_utc"] = [at for at, item in plans if item]
        catalogue = _catalogue(db, END)
        pairs = _pairs(db)
        streams = _signals(db, END)
        batch = sorted(
            (
                (at, epic, p)
                for epic, series in streams.items()
                for at, p, skipped in series
                if not skipped
            ),
            key=lambda x: x[:2],
        )
        result["csv"] = _verify_reference(batch)
        history = sorted(
            _events(db, "market_watch_metadata", "2026-12-01T00:00:00"),
            key=lambda event: event.timestamp_utc,
        )
        result["night_price_24"] = _night_example(pairs)
        for key, (start, end) in WINDOWS.items():
            db_test = SQLiteStore(Path(work) / (key + ".sqlite"))
            db_test.initialize()
            rows, summary = _run(
                batch,
                pairs,
                catalogue,
                history,
                JournalEventRepository(db_test),
                dt(start + "Z"),
                dt(end + "Z"),
            )
            summary["legacy_open_confirmed"] = db.execute(
                """SELECT COUNT(*) FROM journal_events a JOIN journal_events b
                   ON a.account_ref=b.account_ref AND a.correlation_id=b.correlation_id
                   WHERE a.event_type='ig_demo_started' AND b.event_type='ig_demo_confirmed'
                   AND json_extract(a.payload_json,'$.action')='open'
                   AND json_extract(a.payload_json,'$.origin') IN
                     ('scanner_workspace','scanner_workspace_demo_assisted_news')
                   AND a.timestamp_utc>=? AND b.timestamp_utc<?""",
                (start, end),
            ).fetchone()[0]
            result["windows"][key] = summary
            details.extend(dict(window=key, **r) for r in rows)
    return result, details


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=default_paper_database_path())
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result, rows = replay(args.db)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    with (args.out / "decisions.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {k: str(v.quantize(D("0.0001"))) if isinstance(v, D) else v for k, v in row.items()}
            )


if __name__ == "__main__":
    main()
