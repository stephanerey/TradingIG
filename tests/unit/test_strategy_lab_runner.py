import csv
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

import pytest

from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.domain.market_history import MarketDataEvent, MarketDataIssueKind
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_watch import WatchResult, WatchSource
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.proposal_lifecycle import (
    SCANNER_PROPOSAL_ORIGIN,
    ProposalCorrelationType,
    ProposalState,
    TradeProposalRecord,
    proposal_scope_ref,
)
from trading_ig_assistant.domain.replay import ReplayMode
from trading_ig_assistant.domain.research_experiment import ResearchCandidateStatus
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
    MarketCandleScope,
    MarketDataEventRepository,
    ResearchExperimentRepository,
    TradeProposalRepository,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_sentiment_replay_service import (
    MAX_SENTIMENT_REPLAY_CANDLES,
)
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.proposal_lifecycle_service import ProposalLifecycleService
from trading_ig_assistant.services.replay_economics_example import FICTIONAL_REPLAY_ASSUMPTIONS
from trading_ig_assistant.services.research_experiment_service import ResearchExperimentService
from trading_ig_assistant.services.strategy_lab_dataset_service import StrategyLabDatasetService
from trading_ig_assistant.services.strategy_lab_runner import (
    MAX_PORTFOLIO_REPLAY_CANDLES_PER_MARKET,
    StrategyLabArchiveSelection,
    StrategyLabRunCancelled,
    StrategyLabRunner,
    StrategyLabRunRequest,
    export_strategy_lab_postmortem,
)

START = datetime(2026, 6, 15, 10, tzinfo=UTC)
PERIOD = timedelta(minutes=80)
EPICS = dict(INITIAL_IG_REFERENCE_EPICS)
GOLD = CanonicalUnderlyingId.SPOT_GOLD
FRANCE = CanonicalUnderlyingId.FRANCE_40


def _repository(path):
    store = SQLiteStore(path)
    store.initialize()
    return store


def _selection(market, *, account="ig-account:test", basis=ChartPriceBasis.MID):
    return StrategyLabArchiveSelection(
        market, MarketCandleScope("demo", account, EPICS[market], basis), START, START + PERIOD
    )


def _archive(store, selections):
    repository = MarketCandleRepository(store)
    for selection in selections:
        count = (selection.ends_at_utc - selection.starts_at_utc) // timedelta(minutes=1)
        for index in range(count):
            at = selection.starts_at_utc + timedelta(minutes=index)
            price = Decimal("100") + Decimal("0.10") * index
            repository.append_closed(
                selection.scope,
                Candle(
                    at,
                    price,
                    price + Decimal("0.8"),
                    price - Decimal("0.7"),
                    price + Decimal("0.1"),
                ),
                ingested_at_utc=at + timedelta(minutes=1, milliseconds=100),
            )
    end = max(selection.ends_at_utc for selection in selections)
    return StrategyLabDatasetService(repository, now_provider=lambda: end + timedelta(days=1))


def test_fictional_comparison_reuses_locked_dataset_and_persists_without_duplicates(tmp_path):
    repository = ResearchExperimentRepository(_repository(tmp_path / "research.sqlite"))
    service = ResearchExperimentService(repository, now_provider=lambda: START)
    runner = StrategyLabRunner(experiment_service=service)
    request = StrategyLabRunRequest("trend_follow", profile="comparison")
    ticks = []

    result = runner.run(
        request, on_progress=lambda complete, total: ticks.append((complete, total))
    )
    assert result == runner.run(request)
    assert result.synthetic
    assert result.validation_plan is not None
    assert ticks[0][0] == 0 and ticks[-1][0] == ticks[-1][1]
    assert [row.profile for row in result.experiments] == ["standard", "prudent", "reactif"]
    assert len({row.experiment_id for row in result.experiments}) == 3
    assert len({row.postmortem.rules_version for row in result.experiments}) == 3
    assert len(repository.experiments()) == 3
    for experiment in result.experiments:
        reports = repository.results(experiment.experiment_id)
        assert len(reports) == 3
        assert all(
            report.candidate_status is ResearchCandidateStatus.HYPOTHESIS for report in reports
        )
        assert experiment.postmortem.dataset_sha256 == result.dataset_sha256
        assert experiment.postmortem.test_partition == result.validation_plan.folds[0].test
        assert all(
            variant.metrics.config.experiment_id == experiment.experiment_id
            for variant in experiment.economics.variants
        )
    assert result.experiments[0].postmortem.coverage.calendar_hold_decisions > 0


@pytest.mark.parametrize("strategy", ["breakout", "pullback"])
def test_all_technical_strategies_share_disjoint_walk_forward_folds_and_export(strategy, tmp_path):
    result = StrategyLabRunner().run(StrategyLabRunRequest(strategy, walk_forward=True))
    (experiment,) = result.experiments
    assert experiment.strategy_id == strategy
    assert len(experiment.folds) == 3
    assert result.validation_plan is not None
    assert all(
        earlier.test.end_index_exclusive == later.test.start_index
        for earlier, later in pairwise(result.validation_plan.folds)
    )
    destination = tmp_path / "local-report.csv"
    export_strategy_lab_postmortem(destination, experiment, synthetic=True, fold_number=1)
    with destination.open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source, delimiter=";"))
    assert len(rows) == result.validation_plan.test_points * 3
    assert {row["strategy"] for row in rows} == {strategy}
    with pytest.raises(FileExistsError):
        export_strategy_lab_postmortem(destination, experiment, synthetic=True)


def test_cancellation_inside_a_bounded_run_persists_no_unfinished_profiles(tmp_path):
    repository = ResearchExperimentRepository(_repository(tmp_path / "research.sqlite"))
    runner = StrategyLabRunner(experiment_service=ResearchExperimentService(repository))
    completed = 0

    def progress(done: int, total: int) -> None:
        nonlocal completed
        completed = done

    with pytest.raises(StrategyLabRunCancelled):
        runner.run(
            StrategyLabRunRequest("trend_follow", "comparison"),
            on_progress=progress,
            is_cancelled=lambda: completed > 20,
        )

    assert completed > 20
    assert repository.experiments() == ()


def test_ex_post_discovery_reports_full_sample_without_oos_claim(tmp_path):
    repository = ResearchExperimentRepository(_repository(tmp_path / "research.sqlite"))
    runner = StrategyLabRunner(experiment_service=ResearchExperimentService(repository))
    request = StrategyLabRunRequest("trend_follow", mode=ReplayMode.EX_POST_DISCOVERY)
    result = runner.run(request)
    (experiment,) = result.experiments

    assert result.validation_plan is None and result.mode is ReplayMode.EX_POST_DISCOVERY
    assert experiment.mode is ReplayMode.EX_POST_DISCOVERY
    assert experiment.postmortem.test_partition is None and len(experiment.postmortem.rows) == 126
    assert all(
        row.partition_label.startswith("full:")
        and row.candidate_status is ResearchCandidateStatus.HYPOTHESIS
        for row in repository.results(experiment.experiment_id)
    )
    with pytest.raises(ValueError, match="walk-forward"):
        replace(request, walk_forward=True)


def test_archived_scope_replays_first_receipts_with_unknown_macro_unless_attested(tmp_path):
    selection = _selection(FRANCE)
    store = _repository(tmp_path / "archive.sqlite")
    source = WatchSource(
        "eurostat-release-calendar", "Eurostat fixture", "calendar", 120, lambda _: WatchResult(())
    )
    receipt = START + timedelta(minutes=67)
    watch = MarketWatchService((source,), JournalEventRepository(store), now=lambda: receipt)
    runner = StrategyLabRunner(_archive(store, (selection,)), market_watch_service=watch)
    request = StrategyLabRunRequest(
        "trend_follow", archive=selection, assumptions=FICTIONAL_REPLAY_ASSUMPTIONS
    )

    result = runner.run(request)
    assert not result.synthetic
    report = result.experiments[0].postmortem
    assert report.data_source == "LOCAL_SQLITE_FIRST_STREAM_RECEIPT"
    assert report.coverage.calendar_covered_decisions == 0
    assert all(
        row.decision_at_utc == row.candle_closed_at_utc + timedelta(milliseconds=100)
        for row in report.rows
    )
    watch.collect(discovery_enabled=False, cancelled=lambda: False)
    with_receipt = runner.run(request)
    assert with_receipt.dataset_sha256 == result.dataset_sha256
    assert with_receipt.experiments[0].experiment_id != result.experiments[0].experiment_id
    covered = tuple(
        row for row in with_receipt.experiments[0].postmortem.rows if row.context.calendar_covered
    )
    assert covered and all(row.decision_at_utc >= receipt for row in covered)
    assert with_receipt == runner.run(request)
    wrong_market = replace(selection, market=GOLD)
    with pytest.raises(ValueError, match="EPIC"):
        runner.run(replace(request, archive=wrong_market))


def test_capacity_runs_aligned_archives_and_rejects_mixed_account_scope(tmp_path):
    selections = (_selection(FRANCE), _selection(GOLD))
    runner = StrategyLabRunner(_archive(_repository(tmp_path / "archive.sqlite"), selections))
    request = StrategyLabRunRequest("trend_follow", assumptions=FICTIONAL_REPLAY_ASSUMPTIONS)

    assert [result.position_cap for result in runner.run_capacity(request)] == [1, 2, 3]
    results = runner.run_capacity(request, selections)
    assert [result.position_cap for result in results] == [1, 2]
    assert all({leg.market for leg in result.legs} == {FRANCE, GOLD} for result in results)
    with pytest.raises(ValueError, match="shared account scope"):
        runner.run_capacity(
            request, (selections[0], _selection(GOLD, account="ig-account:another"))
        )
    portfolio_end = START + timedelta(minutes=MAX_PORTFOLIO_REPLAY_CANDLES_PER_MARKET + 1)
    with pytest.raises(ValueError, match="4,000 minutes"):
        runner.run_capacity(request, tuple(
            replace(selection, ends_at_utc=portfolio_end) for selection in selections
        ))


def test_extended_archive_counts_only_qualified_receipts_and_freezes_test_windows(tmp_path):
    candles = 2_010
    requested_end = START + timedelta(minutes=candles)
    selection = replace(_selection(FRANCE), ends_at_utc=requested_end)
    store = _repository(tmp_path / "long-archive.sqlite")
    runner = StrategyLabRunner(_archive(store, (selection,)))
    request = StrategyLabRunRequest(
        "pullback", archive=selection, assumptions=FICTIONAL_REPLAY_ASSUMPTIONS, walk_forward=True,
    )

    result = runner.run(request)
    assert result.dataset.candle_count == candles
    assert result.dataset.last_available_at_utc == requested_end + timedelta(milliseconds=100)
    assert result.validation_plan.dataset == result.dataset
    folds = result.experiments[0].folds
    assert len(folds) == 3
    assert all(
        earlier.postmortem.ends_at_utc == later.postmortem.starts_at_utc
        for earlier, later in pairwise(folds)
    )
    assert all(
        len(fold.postmortem.rows) == result.validation_plan.test_points for fold in folds
    )

    too_long = replace(
        selection, ends_at_utc=START + timedelta(minutes=MAX_SENTIMENT_REPLAY_CANDLES + 1)
    )
    with pytest.raises(ValueError, match="8,000 minutes"):
        runner.run(replace(request, archive=too_long))


def test_archive_windows_keep_attested_closures_and_unknown_outages_separate(tmp_path):
    minute = timedelta(minutes=1)
    span = replace(_selection(FRANCE), ends_at_utc=START + 310 * minute)
    periods = ((0, 80), (150, 230), (300, 310))
    store = _repository(tmp_path / "windows.sqlite")
    candles = MarketCandleRepository(store)
    events = MarketDataEventRepository(store)
    now = span.ends_at_utc + minute
    for first, last in periods:
        for index in range(first, last):
            at = START + index * minute
            price = Decimal(100) + Decimal("0.1") * index
            candles.append_closed(
                span.scope, Candle(at, price, price + 1, price - 1, price),
                ingested_at_utc=at + minute,
            )
    closure = MarketDataEvent(
        "known-closure", now, span.scope.environment, span.scope.account_ref,
        span.scope.source_epic, span.scope.price_basis, 60, MarketDataIssueKind.EXPECTED_CLOSURE,
        START + 80 * minute, START + 149 * minute, "ATTESTED_EXCHANGE_CLOSURE",
        ("synthetic-exchange-calendar",),
    )
    events.append(closure)
    events.append(replace(
        closure, event_id="other-account", account_ref="ig-account:another",
        starts_at_utc=START + 230 * minute, ends_at_utc=START + 299 * minute,
    ))
    runner = StrategyLabRunner(StrategyLabDatasetService(
        candles, event_repository=events, now_provider=lambda: now,
    ))
    request = StrategyLabRunRequest(
        "trend_follow", assumptions=FICTIONAL_REPLAY_ASSUMPTIONS, archive=span,
        separate_windows=True,
    )
    result = runner.run(request)
    assert result.dataset.candle_count == 170
    assert [(window.number, window.candle_count, window.tested) for window in result.windows] == [
        (1, 80, True), (2, 80, True), (3, 10, False),
    ]
    assert [gap.issue_kind for gap in result.breaks] == [
        MarketDataIssueKind.EXPECTED_CLOSURE, MarketDataIssueKind.UNKNOWN_GAP,
    ]
    assert result.breaks[0].evidence_ref == closure.event_id
    assert result.breaks[0].ends_at_utc == START + 150 * minute
    assert [experiment.window_number for experiment in result.experiments] == [1, 2]
    for experiment in result.experiments:
        window = result.windows[experiment.window_number - 1]
        assert experiment.postmortem.coverage.price_gap_count == 0
        assert window.starts_at_utc <= experiment.postmortem.starts_at_utc
        assert experiment.postmortem.ends_at_utc == window.ends_at_utc
        assert all(
            variant.metrics.config.currency == request.currency
            for variant in experiment.postmortem.variants
        )
    destination = tmp_path / "second-window.csv"
    export_strategy_lab_postmortem(destination, result.experiments[1], synthetic=False)
    with destination.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream, delimiter=";"))
    assert row["archive_window"] == "2"
    assert row["received_news_context"] == "unknown"


def test_archived_declined_proposals_use_exact_scope_and_do_not_impute_pnl(tmp_path):
    selection = _selection(FRANCE)
    store = _repository(tmp_path / "declined.sqlite")
    dataset_service = _archive(store, [selection])
    repository = TradeProposalRepository(store)
    lifecycle = ProposalLifecycleService(repository)
    account_ref = proposal_scope_ref(selection.scope.environment, selection.scope.account_ref)
    proposal = TradeProposalRecord(
        "included", START, "simulation", account_ref, selection.scope.source_epic, "trend_follow",
        "signal-id", START + timedelta(minutes=5), (SCANNER_PROPOSAL_ORIGIN,),
    )
    at = START + timedelta(minutes=3)
    for candidate, decision_at in (
        (proposal, at),
        (replace(proposal, proposal_id="another-strategy", strategy_id="breakout"), at),
        (replace(proposal, proposal_id="another-market", instrument_id=EPICS[GOLD]), at),
        (replace(proposal, proposal_id="another-account", account_ref="different"), at),
        (replace(proposal, proposal_id="not-scanner", provenance=("manual-draft",)), at),
        (replace(proposal, proposal_id="outside-period"), selection.ends_at_utc),
        (replace(proposal, proposal_id="fill-attested"), at),
    ):
        lifecycle.archive_unsubmitted(
            candidate, occurred_at_utc=decision_at, state=ProposalState.CANCELLED,
            reason_code="SCANNER_TICKET_CANCELLED",
        )
    lifecycle.correlate(
        "fill-attested", occurred_at_utc=at, entity_type=ProposalCorrelationType.FILL,
        entity_id="linked-fill", provenance=("synthetic-fixture",),
    )
    result = StrategyLabRunner(dataset_service, proposal_repository=repository).run(
        StrategyLabRunRequest(
            "trend_follow", assumptions=FICTIONAL_REPLAY_ASSUMPTIONS, archive=selection,
        )
    )
    assert result.declined is not None
    assert not result.declined.limited
    assert [row.proposal_id for row in result.declined.rows] == [proposal.proposal_id]
    audit = result.declined.rows[0]
    assert audit.decided_at_utc == at
    assert audit.state is ProposalState.CANCELLED
    assert audit.reason_codes == ("SCANNER_TICKET_CANCELLED",)
    assert not hasattr(audit, "net_pnl")
