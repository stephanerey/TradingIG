from __future__ import annotations

import csv
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.domain.historical_context import (
    HistoricalMarketContextRecord,
)
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis, opaque_ig_account_ref
from trading_ig_assistant.domain.market_history import MarketDataIssueKind
from trading_ig_assistant.domain.proposal_lifecycle import (
    ProposalCorrelationType,
    ProposalState,
    TradeProposalRecord,
    proposal_scope_ref,
)
from trading_ig_assistant.domain.replay import ReplayMode
from trading_ig_assistant.domain.research_experiment import (
    ResearchCandidateStatus,
    ResearchExperimentRecord,
    ResearchResultRecord,
)
from trading_ig_assistant.domain.strategy_research import (
    StrategyEvaluationRecord,
    StrategyEvaluationStatus,
)
from trading_ig_assistant.persistence.repositories import (
    DuplicateResearchRecordError,
    HistoricalMarketContextRepository,
    MarketCandleScope,
    MarketDataEventRepository,
    ProposalLifecycleError,
    ResearchExperimentRepository,
    StrategyEvaluationRepository,
    TradeProposalRepository,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_history_research_service import (
    describe_market_dataset,
    detect_market_data_gaps,
    export_dataset_csv,
)
from trading_ig_assistant.services.proposal_lifecycle_service import ProposalLifecycleService
from trading_ig_assistant.services.research_read_model_service import ResearchReadModelService

NOW = datetime(2026, 11, 14, 9, 0, tzinfo=UTC)


def _scope() -> MarketCandleScope:
    return MarketCandleScope(
        environment="live",
        account_ref="ig-account:opaque",
        source_epic="IX.D.NASDAQ.IFD.IP",
        price_basis=ChartPriceBasis.BID,
        resolution_seconds=60,
    )


def _candle(minute: int, close: str) -> Candle:
    value = Decimal(close)
    return Candle(
        timestamp=NOW + timedelta(minutes=minute),
        open=value,
        high=value + Decimal("1"),
        low=value - Decimal("1"),
        close=value,
    )


def test_gap_detection_never_invents_a_market_closure_and_can_accept_attestation() -> None:
    candles = (_candle(0, "100"), _candle(3, "103"))

    unknown = detect_market_data_gaps(_scope(), candles, observed_at_utc=NOW + timedelta(hours=1))

    assert len(unknown) == 1
    assert unknown[0].issue_kind is MarketDataIssueKind.UNKNOWN_GAP
    assert unknown[0].reason_code == "NO_ATTESTED_SESSION_CALENDAR"

    def calendar_attestation(_, __):
        return MarketDataIssueKind.EXPECTED_CLOSURE, "ATTESTED_EXCHANGE_CLOSURE"

    closed = detect_market_data_gaps(
        _scope(),
        candles,
        observed_at_utc=NOW + timedelta(hours=1),
        classify_gap=calendar_attestation,
    )
    assert closed[0].issue_kind is MarketDataIssueKind.EXPECTED_CLOSURE


def test_dataset_fingerprint_and_csv_export_are_deterministic_and_no_overwrite(tmp_path) -> None:
    candles = (_candle(1, "101"), _candle(0, "100"))
    first = describe_market_dataset(_scope(), candles, created_at_utc=NOW)
    second = describe_market_dataset(_scope(), tuple(reversed(candles)), created_at_utc=NOW)

    assert first.sha256 == second.sha256
    assert first.dataset_version == second.dataset_version
    destination = export_dataset_csv(tmp_path / "dataset.csv", first, candles)
    with destination.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["close"] for row in rows] == ["100", "101"]
    assert {row["dataset_version"] for row in rows} == {first.dataset_version}
    with pytest.raises(FileExistsError):
        export_dataset_csv(destination, first, candles)


def test_data_events_and_strategy_evaluations_are_append_only_and_queryable(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "r10.sqlite")
    store.initialize()
    gap = detect_market_data_gaps(
        _scope(),
        (_candle(0, "100"), _candle(2, "102")),
        observed_at_utc=NOW + timedelta(hours=1),
    )[0]
    data_events = MarketDataEventRepository(store)
    data_events.append(gap)
    assert data_events.list_for_scope(_scope()) == (gap,)
    with pytest.raises(DuplicateResearchRecordError):
        data_events.append(gap)

    record = StrategyEvaluationRecord(
        evaluation_id="evaluation:1",
        evaluated_at_utc=NOW,
        environment="live",
        account_ref="ig-account:opaque",
        source_epic="IX.D.NASDAQ.IFD.IP",
        resolution_seconds=60,
        strategy_id="trend_follow",
        strategy_version="v1",
        config_fingerprint="config:abc",
        status=StrategyEvaluationStatus.READY,
        signal_id="signal:1",
        side="BUY",
        data_state="READY",
        valid_until_utc=NOW + timedelta(minutes=5),
        reason_codes=("EMA_FAST_ABOVE_SLOW",),
        indicator_fingerprint="indicators:def",
        provenance=("technical-engine:v1",),
    )
    evaluations = StrategyEvaluationRepository(store)
    evaluations.append(record)
    assert evaluations.latest(
        environment="live",
        account_ref="ig-account:opaque",
        source_epic="IX.D.NASDAQ.IFD.IP",
        strategy_id="trend_follow",
    ) == record
    with store.connection() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM strategy_evaluations")


def test_proposal_lifecycle_is_simulation_only_ordered_and_restart_safe(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "r10.sqlite")
    store.initialize()
    repository = TradeProposalRepository(store)
    service = ProposalLifecycleService(repository)
    proposal = TradeProposalRecord(
        proposal_id="proposal:1",
        created_at_utc=NOW,
        environment="simulation",
        account_ref="local-paper",
        instrument_id="IX.D.NASDAQ.OPTCALL2.IP",
        strategy_id="trend_follow",
        signal_id="signal:1",
        expires_at_utc=NOW + timedelta(minutes=5),
        provenance=("strategy-evaluation:evaluation:1",),
    )

    service.detect(proposal)
    service.transition(
        proposal.proposal_id,
        occurred_at_utc=NOW + timedelta(seconds=1),
        to_state=ProposalState.QUALIFIED,
        reason_codes=("RISK_INPUTS_COMPLETE",),
        provenance=("risk-engine:v1",),
    )
    restarted = ProposalLifecycleService(TradeProposalRepository(store))
    restarted.transition(
        proposal.proposal_id,
        occurred_at_utc=NOW + timedelta(seconds=2),
        to_state=ProposalState.APPROVED,
        reason_codes=("LOCAL_SIMULATION_APPROVED",),
        provenance=("operator-confirmation:test",),
        risk_decision_id="risk:1",
    )
    assert [item.to_state for item in repository.transitions(proposal.proposal_id)] == [
        ProposalState.DETECTED,
        ProposalState.QUALIFIED,
        ProposalState.APPROVED,
    ]
    with pytest.raises(ValueError, match="Illegal proposal transition"):
        restarted.transition(
            proposal.proposal_id,
            occurred_at_utc=NOW + timedelta(seconds=3),
            to_state=ProposalState.CLOSED,
            reason_codes=("INVALID",),
            provenance=("test",),
        )


def test_proposal_lifecycle_covers_execution_close_and_correlations(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "r10-full-lifecycle.sqlite")
    store.initialize()
    repository = TradeProposalRepository(store)
    service = ProposalLifecycleService(repository)
    proposal = TradeProposalRecord(
        proposal_id="proposal:full",
        created_at_utc=NOW,
        environment="simulation",
        account_ref="local-simulation",
        instrument_id="IX.D.NASDAQ.OPTCALL2.IP",
        strategy_id="trend_follow",
        signal_id="signal:full",
        expires_at_utc=NOW + timedelta(minutes=10),
        provenance=("strategy-evaluation:full",),
    )
    service.detect(proposal)
    states = (
        ProposalState.WATCHING,
        ProposalState.QUALIFIED,
        ProposalState.APPROVED,
        ProposalState.SUBMITTED,
        ProposalState.EXECUTED,
        ProposalState.CLOSED,
    )
    for offset, state in enumerate(states, start=1):
        service.transition(
            proposal.proposal_id,
            occurred_at_utc=NOW + timedelta(seconds=offset),
            to_state=state,
            reason_codes=(f"TEST_{state.value.upper()}",),
            provenance=("simulation:test",),
        )
    for offset, entity_type in enumerate(ProposalCorrelationType, start=1):
        service.correlate(
            proposal.proposal_id,
            occurred_at_utc=NOW + timedelta(seconds=offset),
            entity_type=entity_type,
            entity_id=f"{entity_type.value}:1",
            provenance=("simulation:test",),
        )

    assert repository.proposals() == (proposal,)
    assert [item.to_state for item in repository.transitions(proposal.proposal_id)] == [
        ProposalState.DETECTED,
        *states,
    ]
    assert [item.entity_type for item in repository.correlations(proposal.proposal_id)] == [
        *ProposalCorrelationType,
    ]
    with store.connection() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM proposal_correlations")


def _dashboard_proposal(proposal_id: str, account_ref: str, at: datetime) -> TradeProposalRecord:
    return TradeProposalRecord(
        proposal_id=proposal_id,
        created_at_utc=at,
        environment="simulation",
        account_ref=account_ref,
        instrument_id="IX.D.CAC.IMF.IP",
        strategy_id="manual-paper",
        signal_id=f"signal:{proposal_id}",
        expires_at_utc=at + timedelta(minutes=10),
        provenance=("simulation:test",),
    )


def test_research_dashboard_limits_only_after_matching_scope(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "dashboard-scope.sqlite")
    reader = ResearchReadModelService(store)
    lifecycle = ProposalLifecycleService(TradeProposalRepository(store))
    active_account = opaque_ig_account_ref("account-shared-between-environments")
    demo_scope = proposal_scope_ref("DEMO", active_account)
    proposals = (
        _dashboard_proposal("demo-earlier", demo_scope, NOW),
        _dashboard_proposal("demo-recent", demo_scope, NOW + timedelta(microseconds=1)),
        _dashboard_proposal(
            "live-same-reference",
            proposal_scope_ref("live", active_account),
            NOW + timedelta(days=1),
        ),
        _dashboard_proposal(
            "demo-other-account",
            proposal_scope_ref("demo", opaque_ig_account_ref("other-account")),
            NOW + timedelta(days=2),
        ),
        _dashboard_proposal("simulation-unattributed", active_account, NOW + timedelta(days=3)),
    )
    for proposal in proposals:
        lifecycle.detect(proposal)

    demo = reader.dashboard(
        environment="demo", account_id="account-shared-between-environments", max_proposals=1
    )
    assert tuple(row.proposal_id for row in demo.proposals) == ("demo-recent",)
    assert tuple(row.proposal_id for row in demo.decisions) == ("demo-recent",)
    assert demo.proposals[0].created_at_utc == NOW + timedelta(microseconds=1)
    live = reader.dashboard(environment="live", account_id="account-shared-between-environments")
    assert tuple(row.proposal_id for row in live.proposals) == ("live-same-reference",)
    simulation = reader.dashboard(
        environment="simulation", account_id="account-shared-between-environments"
    )
    assert tuple(row.proposal_id for row in simulation.proposals) == ("simulation-unattributed",)
    assert not reader.dashboard(environment="demo", account_id=None).proposals


def test_research_dashboard_preserves_order_and_attested_position_intent(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "dashboard-chronology.sqlite")
    reader = ResearchReadModelService(store)
    lifecycle = ProposalLifecycleService(TradeProposalRepository(store))
    scope = proposal_scope_ref("demo", opaque_ig_account_ref("active-account"))
    proposals = tuple(_dashboard_proposal(key, scope, NOW) for key in ("first", "second"))
    timeline = [lifecycle.detect(proposal) for proposal in proposals]
    for state in (
        ProposalState.WATCHING,
        ProposalState.QUALIFIED,
        ProposalState.APPROVED,
        ProposalState.SUBMITTED,
        ProposalState.EXECUTED,
        ProposalState.CLOSED,
    ):
        for proposal in proposals:
            timeline.append(
                lifecycle.transition(
                    proposal.proposal_id,
                    occurred_at_utc=NOW,
                    to_state=state,
                    reason_codes=(state.value,),
                    provenance=proposal.provenance,
                    risk_decision_id=f"risk:{proposal.proposal_id}",
                    order_id=f"order:{proposal.proposal_id}",
                    position_id="PAPER-POSITION-1"
                    if state in {ProposalState.EXECUTED, ProposalState.CLOSED}
                    else None,
                )
            )
    for proposal in proposals:
        lifecycle.correlate(
            proposal.proposal_id,
            occurred_at_utc=NOW,
            entity_type=ProposalCorrelationType.POSITION,
            entity_id="PAPER-POSITION-1",
            provenance=proposal.provenance,
        )
    lifecycle.correlate(
        "first",
        occurred_at_utc=NOW,
        entity_type=ProposalCorrelationType.ORDER_INTENT,
        entity_id="order:first",
        provenance=("simulation:test",),
    )
    lifecycle.correlate(
        "second",
        occurred_at_utc=NOW,
        entity_type=ProposalCorrelationType.ORDER_INTENT,
        entity_id="unrelated-intent",
        provenance=("simulation:test",),
    )

    dashboard = reader.dashboard(environment="demo", account_id="active-account")
    assert tuple(row.decision_id for row in dashboard.decisions) == tuple(
        transition.transition_id for transition in reversed(timeline)
    )
    assert tuple(row.position_id for row in dashboard.positions) == ("PAPER-POSITION-1",) * 2
    assert {row.proposal_id: row.order_intent_id for row in dashboard.positions} == {
        "first": "order:first",
        "second": None,
    }
    assert dashboard.decisions[0].position_id == "PAPER-POSITION-1"
    assert dashboard.decisions[0].risk_decision_id == "risk:second"
    assert dashboard.decisions[0].order_id == "order:second"
    assert all(row.state == ProposalState.CLOSED for row in dashboard.proposals)
    assert all(not row.scanner_origin for row in dashboard.proposals)
    assert all(row.risk_audit is None for row in dashboard.decisions)


def test_historical_context_is_point_in_time_and_expires(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "r10.sqlite")
    store.initialize()
    repository = HistoricalMarketContextRepository(store)
    record = HistoricalMarketContextRecord(
        snapshot_id="context:1",
        instrument_id="US_TECH_100",
        effective_at_utc=NOW + timedelta(minutes=10),
        valid_until_utc=NOW + timedelta(minutes=20),
        model_id="gpt-test",
        prompt_version="macro-v1",
        directional_bias=DirectionalBias.UNKNOWN,
        event_risk=EventRisk.UNKNOWN,
        confidence=Decimal("0.25"),
        source_signal_ids=("news:1",),
        reason_codes=("INSUFFICIENT_EVIDENCE",),
        provenance=("macro-context:test",),
    )

    repository.append(record)

    assert (
        repository.latest_as_of(
            instrument_id="US_TECH_100",
            as_of_utc=NOW + timedelta(minutes=9),
        )
        is None
    )
    assert repository.latest_as_of(
        instrument_id="US_TECH_100",
        as_of_utc=NOW + timedelta(minutes=10),
    ) == record
    assert (
        repository.latest_as_of(
            instrument_id="US_TECH_100",
            as_of_utc=NOW + timedelta(minutes=20),
        )
        is None
    )
    with pytest.raises(DuplicateResearchRecordError):
        repository.append(record)


def test_research_experiments_and_partition_results_are_immutable(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "r10.sqlite")
    store.initialize()
    repository = ResearchExperimentRepository(store)
    experiment = ResearchExperimentRecord(
        experiment_id="experiment:1",
        created_at_utc=NOW,
        dataset_id="dataset:1",
        dataset_version="v1",
        dataset_sha256="a" * 64,
        strategy_id="trend_follow",
        strategy_version="v1",
        code_revision="revision:test",
        replay_mode=ReplayMode.POINT_IN_TIME_REPLAY,
        parameters_json="{}",
        execution_assumptions_json="{}",
        provenance=("research:test",),
    )
    result = ResearchResultRecord(
        result_id="result:1",
        experiment_id=experiment.experiment_id,
        recorded_at_utc=NOW + timedelta(minutes=1),
        partition_label="out_of_sample",
        candidate_status=ResearchCandidateStatus.CANDIDATE,
        trade_count=12,
        net_pnl=Decimal("42.5"),
        expectancy_r=Decimal("0.18"),
        profit_factor=Decimal("1.4"),
        max_drawdown=Decimal("9.5"),
        average_mfe=Decimal("5.2"),
        average_mae=Decimal("2.1"),
        uncertainty_codes=("MID_PRICE_APPROXIMATION",),
        metrics_json='{"trade_count":12}',
    )

    repository.append_experiment(experiment)
    repository.append_result(result)

    assert repository.results(experiment.experiment_id) == (result,)
    with pytest.raises(DuplicateResearchRecordError):
        repository.append_result(result)
    with store.connection() as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM research_results")
    with pytest.raises(ProposalLifecycleError):
        ProposalLifecycleService(TradeProposalRepository(store)).transition(
            "proposal:missing",
            occurred_at_utc=NOW,
            to_state=ProposalState.DETECTED,
            reason_codes=("INVALID",),
            provenance=("test",),
        )
