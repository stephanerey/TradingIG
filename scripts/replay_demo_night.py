"""Audit one historical DEMO window in read-only mode. No service or account loads."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import replace
from decimal import Decimal as D

from scripts.replay_analysis_cases import archive, check, dt
from scripts.replay_plan_activations import _last_m1, _snapshot
from trading_ig_assistant.app.config import AppConfig, IGEnvironment, default_paper_database_path
from trading_ig_assistant.app.projections.catalogue import (
    build_catalogue_projection,
    merge_catalogue_product_details,
)
from trading_ig_assistant.app.projections.cfd_fx_quote import EUR_USD_EPIC, fx_scale
from trading_ig_assistant.app.projections.market_plan_inputs import terms_by_market
from trading_ig_assistant.domain.analysis import (
    DataState,
    ScoreComponent,
    ScoreComponentName,
    SignalSide,
    StrategySignal,
)
from trading_ig_assistant.domain.instruments import MarketDetails
from trading_ig_assistant.domain.products import AssetClass, ProductType, TradableProduct
from trading_ig_assistant.domain.trading_preferences import PlanCostEstimate
from trading_ig_assistant.services.cfd_catalogue_evidence import CATALOGUE_EVIDENCE_EVENT
from trading_ig_assistant.services.cfd_commission import resolve_cash_cfd_fee
from trading_ig_assistant.services.cfd_fx import cfd_fx_rate
from trading_ig_assistant.services.manual_demo_execution import DemoQuote
from trading_ig_assistant.services.market_plan_journal import _local_scope, _read_plan
from trading_ig_assistant.services.market_plan_simulation import simulate_plan, simulation_portfolio
from trading_ig_assistant.services.scanner_component_service import ScannerComponentService
from trading_ig_assistant.services.setup_scoring_service import SetupScoringService

# The bounds intentionally omit "Z" for the SQL range over ISO UTC strings.
# At the upper bound even ".000001Z" must be excluded.
START, END = "2026-12-18T00:14:27", "2026-12-18T00:38:00"
FAVOURITES = ("IX.D.CAC.IMF.IP", "IX.D.NASDAQ.IEN.IP", "CS.D.CFEGOLD.CEF.IP", "EN.D.CL.FWE3.IP")
DEMO = IGEnvironment.DEMO
# Pre-existing fixtures from test_workspace_cfd_price_scope and test_market_plans_five.
FX = D("1.034"), D("1.035")
EQUITY, SLIPPAGE, FINANCING = D("10000"), D("0.10"), D("0.25")


def _records(db, kind, end=END):
    rows = db.execute(
        "SELECT timestamp_utc, account_ref, instrument_id, payload_json FROM journal_events "
        "WHERE event_type=? AND timestamp_utc>=? AND timestamp_utc<? "
        "ORDER BY sequence", (kind, START, end),
    )
    # ISO strings ending in Z can sort after fractional seconds in the same second.
    for timestamp, account, epic, raw in sorted(rows, key=lambda row: dt(row[0])):
        at = dt(timestamp)
        check(dt(START + "Z") <= at < dt(end + "Z"), "Invalid timestamp")
        yield at, account, epic, json.loads(raw)


def _catalogue(db, end):
    result = defaultdict(list)
    for at, _, epic, item in _records(db, CATALOGUE_EVIDENCE_EVENT, end):
        if epic in (*FAVOURITES, EUR_USD_EPIC):
            check(not item["excluded"], "Public evidence is incomplete")
            check(item["fields"]["instrument"]["epic"] == epic, "Inconsistent contract")
            result[epic].append((at, item["fields"]))
    return result


def _last(series, at):
    return max((pair for pair in series if pair[0] <= at), key=lambda x: x[0], default=None)


def _product(record, profile):
    received, body = record
    instrument = body["instrument"]
    check(instrument["epic"] == profile["epic"] and instrument["type"] == profile["instrument_type"]
          and instrument["expiry"] == profile["expiry"], "Contract mismatch")
    product = TradableProduct(
        profile["epic"], profile["epic"], ProductType(profile["product_type"]),
        instrument_type=instrument["type"], expiry=instrument["expiry"],
        asset_class=AssetClass(profile["asset_class"]), raw={"details": body},
    )
    catalogue = build_catalogue_projection(
        generation_id=1, query=product.epic, products=(product,), generated_at_utc=received,
    )
    merged = merge_catalogue_product_details(
        catalogue, product=product, exact_product_identity=True, environment=DEMO,
        account_currency="EUR", market_status=body["snapshot"]["marketStatus"],
        status_received_at_utc=received,
    )
    return merged.rows[0]


def _fx(catalogue, at):
    # The archived REST quote qualifies the scale only. Never use it as PRICE.
    record = _last(catalogue[EUR_USD_EPIC], at)
    if not record:
        return None
    body = record[1]
    details = MarketDetails(EUR_USD_EPIC, body["instrument"].get("name", ""), body)
    scale = fx_scale(details, environment=DEMO)
    return scale.normalized(DemoQuote(*FX, at, at)) if scale else None


def _rescore(at, item, row, quote):
    data = item["signal"]
    signal = StrategySignal(
        signal_id=data["signal_id"], strategy_id=data["strategy_id"],
        strategy_version=data["strategy_version"], instrument_id=row.epic,
        side=SignalSide(data["side"]), data_state=DataState(data["data_state"]),
        generated_at_utc=dt(data["generated_at_utc"]), valid_until_utc=dt(data["valid_until_utc"]),
        reason_codes=tuple(data["reason_codes"]), provenance=tuple(data["provenance"]),
        features=tuple(map(tuple, data["features"])),
        entry_zone=tuple(map(D, data["entry_zone"])), target=D(data["target"]),
        invalidation=D(data["invalidation"]),
    )
    check(signal.generated_at_utc <= at and data["instrument_id"] == row.epic, "Wrong signal")
    components = {
        c["name"]: ScoreComponent(
            ScoreComponentName(c["name"]), D(c["score"]) if c["score"] is not None else None,
            D(c["weight"]), tuple(c["reason_codes"]), tuple(c["provenance"]), c["veto"],
        ) for c in item["scanner"]["components"]
    }
    scoring = SetupScoringService()
    original = scoring.score(signal, components.values())
    recorded = item["scanner"]
    check(original.recommendation.value == recorded["recommendation"] and
          str(original.ranking_score) == str(recorded["ranking_score"]), "Score not reproduced")
    result = {
        "at_utc": at, "signal_utc": signal.generated_at_utc, "strategy": data["strategy_id"],
        "side": data["side"], "recorded": recorded["recommendation"],
        "score": original.ranking_score, "spread": item["input_audit"]["simultaneous_spread"],
        "neutral": "NEWS_NEUTRAL" in item["effective_context"]["reason_codes"],
        "old_cost_issues": item["input_audit"]["cost_issues"],
    }
    terms = row.cfd_terms
    if not terms:
        return dict(result, control_blocker=row.cfd_field or row.cfd_issue)
    previous = components["execution_cost"]
    if not result["spread"] or "execution_price_scale:verified" not in previous.provenance:
        return dict(result, control_blocker="PRICE_UNVERIFIED")
    spread = D(result["spread"])
    rate = None
    if terms.currency != "EUR":
        check(terms.currency == "USD", "Unrecognised conversion")
        rate = cfd_fx_rate("EUR", "USD", quote, at)
        if not rate:
            return dict(result, control_blocker="FX_MISSING")
    # The archive has a simultaneous spread, not always its two PRICE ticks.
    # This counterfactual checks the fee condition at the conservative zone edge.
    bid = signal.entry_zone[1 if signal.side is SignalSide.BUY else 0]
    fee = resolve_cash_cfd_fee(
        None, environment=DEMO, account_currency="EUR", contract_currency=terms.currency,
        asset_class=(AssetClass.OTHER if terms.instrument_type == "CURRENCIES"
                     else AssetClass(terms.instrument_type.lower())),
        expiry=terms.expiry, exact_followed_contract=True,
        size=terms.minimum_size, point_value=terms.point_value,
        prices=(bid, bid + spread), fx_rate=rate, contract=terms,
    )
    if fee is None:
        return dict(result, control_blocker="COMMISSION_UNVERIFIED")
    cost = ScannerComponentService()._signal_execution_cost(
        signal, product_spread=spread, fee_per_unit_per_side=fee.per_unit_per_side,
        fee_source=fee.source, product_point_value=terms.point_value, fx_rate=rate,
        price_scale_verified=True,
    )
    components["execution_cost"] = replace(cost, weight=previous.weight, veto=previous.veto)
    updated = scoring.score(signal, components.values())
    return dict(result, control_score=updated.ranking_score,
                control_recommendation=updated.recommendation.value, fee_source=fee.source,
                control_cost=cost.reason_codes)


def _signals(db, end):
    scopes = set()
    streams = defaultdict(list)
    for kind in ("technical_analysis_evaluated", "technical_analysis_skipped"):
        for at, account, epic, item in _records(db, kind, end):
            if epic not in FAVOURITES or item["environment"] != "demo":
                continue
            scopes.add(account)
            audit = item["input_audit"]
            check(audit["followed"] and audit["exact_series"] and audit["series_epic"] == epic
                  and item["product"]["epic"] == epic, "Not a followed exact series")
            streams[epic].append((at, item, kind.endswith("skipped")))
    check(len(scopes) == 1, "Ambiguous Scanner account scope")
    return streams


def _summary(records, catalogue, epic, prices):
    ready = [(at, item) for at, item, skipped in records if not skipped]
    skipped = [item for _, item, skipped in records if skipped]
    row = _product(_last(catalogue[epic], ready[-1][0]), ready[-1][1]["product"])
    items = [
        _rescore(
            at, item, _product(_last(catalogue[epic], at), item["product"]), _fx(catalogue, at),
        )
        for at, item in ready if item["signal"]["side"] != "flat"
    ]
    terms = row.cfd_terms
    fields = _last(catalogue[epic], ready[-1][0])[1]
    instrument = fields["instrument"]
    return {
        "archived_one_pip_means": instrument["onePipMeans"],
        "archived_scaling_factor": fields["snapshot"]["scalingFactor"],
        "archived_currencies": [[x["code"], x.get("isDefault")] for x in instrument["currencies"]],
        "archived_cost_issues": Counter(
            r for _, item in ready for r in item["input_audit"]["cost_issues"]
        ),
        "catalogue_samples": len(catalogue[epic]),
        "type": row.instrument_type, "expiry": row.expiry, "currency": row.currency,
        "account_issue": row.cfd_account.issue, "native_issue": row.cfd_native.issue,
        "verified_point_value": terms.point_value if terms else None,
        "minimum_size": terms.minimum_size if terms else None,
        "price_minutes": len(prices), "price_ticks": sum(p["ticks"] for p in prices),
        "evaluations": len(ready), "skipped": len(skipped),
        "skip_reasons": Counter(r for p in skipped for r in p["signal"]["reason_codes"]),
        "fx_rates_observed": sum(p["input_audit"]["fx_rate"] is not None for _, p in ready),
        "directional": len(items), "distinct_minutes": len({r["signal_utc"] for r in items}),
        "directions": Counter(r["side"] for r in items),
        "last_consecutive_m1": max(records, key=lambda x: x[0])[1][
            "closed_candle_window"
        ]["used_closed_candles"],
        "recorded": Counter(r["recorded"] for r in items),
        "hypothetical": Counter(r.get("control_recommendation", "blocked") for r in items),
        "comparisons": items,
    }


def _simulate(row, plan, snapshot, fx=None, *, assume_book=False, assume_costs=False):
    """Reuse the actual Plans validators. Never access the application's saved settings."""
    config = AppConfig()
    if assume_costs:
        config.trading_preferences = replace(
            config.trading_preferences,
            plan_estimates=((plan.market, PlanCostEstimate(SLIPPAGE, FINANCING)),),
        )
    contracts = terms_by_market(
        config, (row,), {row.epic: snapshot.quote}, "EUR", environment=DEMO, followed=(row.epic,),
        account_type="CFD", eur_usd=fx, as_of_utc=snapshot.as_of_utc,
    )[plan.market]
    portfolio = simulation_portfolio(EQUITY, "EUR") if assume_book else None
    outcome = simulate_plan(
        plan, snapshot, contracts, portfolio=portfolio, as_of_utc=snapshot.as_of_utc,
    )
    return outcome


def _ticket_summary(simulation, epic):
    ticket = simulation.ticket
    if not ticket:
        return None
    check(ticket.intent.product_id == epic and ticket.intent.account.environment == "paper"
          and simulation.risk.approved, "Unverified draft")
    return {
        "size": ticket.intent.quantity, "entry": round(ticket.entry_price, 2),
        "stop": round(ticket.intent.requested_stop, 2),
        "limit": round(ticket.intent.requested_target, 2),
        "estimated_loss_eur": round(ticket.estimated_loss, 2),
        "estimated_gain_eur": round(ticket.estimated_gain, 2),
        "commission_eur": round(ticket.fee_estimate, 2),
        "spread_eur": round(ticket.spread_cost, 2),
        "slippage_eur": round(ticket.slippage_estimate, 2),
        "financing_eur": round(ticket.financing_cost, 2),
    }


def _plans(db, owner, catalogue, streams, end):
    scope = _local_scope(f"plans:demo:{owner}")
    revisions = {}
    for at, ref, _, p in _records(db, "market_plan_revision", end):
        if ref == scope and p["plan"]["decision"] == "ACTIVE":
            revisions[at, p["plan"]["plan_id"], p["plan"]["snapshot_id"]] = p
    history, numbers, seen = [], {}, set()
    for at, ref, _, p in _records(db, "market_plan_simulation", end):
        epic = p["epic"]
        if epic not in FAVOURITES:
            continue
        check(ref == scope, "Unknown simulation owner")
        record = revisions[at, p["plan_id"], p["snapshot_id"]]
        plan = _read_plan(dict(record["plan"]))
        key = (epic, plan.plan_id, plan.origin, plan.side)
        number = numbers.setdefault(key, len(numbers) + 1)
        check((key, p["episode"]) not in seen, "Duplicate episode")
        seen.add((key, p["episode"]))
        last = _last_m1(db, owner, epic, at, plan.price_basis.value)
        snap = _snapshot(plan, at, record["snapshot"], last)
        check(last and plan.reference_epic == epic and plan.activation_count == p["episode"]
              and plan.side.value == p["side"] and plan.origin == p["origin"]
              and snap.quote.bid == D(p["bid"]) and snap.quote.ask == D(p["ask"])
              and snap.quote.observed_at_utc == dt(p["price_at_utc"])
              and snap.market_status == p["market_status"] and snap.context_reason == p["context"]
              and snap.event_risk.value == p["event_risk"], "Incomplete activation evidence")
        # Use only the product identity observed before the activation. No present-day metadata.
        _, profile = _last([(a, s["product"]) for a, s, _ in streams[epic]], at)
        row = _product(_last(catalogue[epic], at), profile)
        fx = _fx(catalogue, at)
        baseline = _simulate(row, plan, snap)
        no_fx = _simulate(row, plan, snap, assume_book=True, assume_costs=True)
        no_costs = _simulate(row, plan, snap, fx, assume_book=True)
        experiment = _simulate(row, plan, snap, fx, assume_book=True, assume_costs=True)
        check(baseline.ticket is None and no_fx.ticket is None and no_costs.ticket is None,
              "Incomplete controls unexpectedly yielded a ticket")
        history.append({
            "epic": epic, "number": number, "origin": plan.origin, "episode": p["episode"],
            "at_utc": at, "price_utc": snap.quote.observed_at_utc,
            "side": plan.side.value, "bid": snap.quote.bid, "ask": snap.quote.ask,
            "invalidation": plan.invalidation, "target": plan.target,
            "context": snap.context_reason, "risk": snap.event_risk.value,
            "recorded": p["reason"], "recorded_ticket": p["draft"] is not None,
            "archived_inputs_only": baseline.reason,
            "hypothetical_no_fx": no_fx.reason, "hypothetical_no_estimates": no_costs.reason,
            "hypothetical_complete": experiment.reason,
            "hypothetical_ticket": _ticket_summary(experiment, epic),
        })
    return history


def audit(db, *, extended=False):
    end = "2026-12-18T00:47:00" if extended else END
    check(db.execute("PRAGMA query_only").fetchone()[0] == 1, "Read-only connection required")
    catalogue = _catalogue(db, end)
    streams = _signals(db, end)
    owners = {
        row[0] for row in db.execute(
            "SELECT DISTINCT account_ref FROM market_candles WHERE environment='demo' "
            "AND ingested_at_utc>=? AND ingested_at_utc<? AND source_epic IN (?,?,?,?)",
            (START, end, *FAVOURITES),
        )
    }
    check(len(owners) == 1, "Ambiguous market data account")
    owner, = owners
    prices = defaultdict(list)
    for _, scope, epic, p in _records(db, "demo_price_m1", end):
        if epic in (*FAVOURITES, EUR_USD_EPIC):
            check(scope == "demo-price-m1:" + owner and p["environment"] == "demo",
                  "Ambiguous PRICE archive")
            prices[epic].append(p)
    return {
        "from_utc": START + "Z", "until_exclusive_utc": end + "Z",
        "eur_usd_price_minutes": len(prices[EUR_USD_EPIC]),
        "eur_usd_rest_samples": len(catalogue[EUR_USD_EPIC]),
        "hypothetical_only": {
            "eur_usd": FX, "equity_eur": EQUITY,
            "slippage_points_per_side": SLIPPAGE, "financing_per_contract": FINANCING,
            "scanner_notional_basis": "BID conservative zone edge and recorded simultaneous spread",
        },
        "markets": {
            e: _summary(streams[e], catalogue, e, prices[e]) for e in FAVOURITES
        },
        "episodes": _plans(db, owner, catalogue, streams, end),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extended", action="store_true",
                        help="Include the later IEN signals up to 00:47 UTC (exclusive).")
    args = parser.parse_args()
    with archive(default_paper_database_path()) as db:
        data = audit(db, extended=args.extended)
    print(json.dumps(data, ensure_ascii=False, default=str, indent=2))


if __name__ == "__main__":
    main()
