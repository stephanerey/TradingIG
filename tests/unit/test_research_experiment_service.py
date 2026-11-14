from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.domain.historical_context import HistoricalMarketContextRecord
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.replay import (
    ReplayExperimentConfig,
    ReplayMetrics,
    ReplayMode,
    ReplayPricePrecision,
)
from trading_ig_assistant.domain.research_experiment import ResearchCandidateStatus
from trading_ig_assistant.persistence.repositories import (
    HistoricalMarketContextRepository,
    ResearchExperimentRepository,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.historical_context_replay_service import (
    ConsultativeDirection,
    HistoricalContextReplayService,
)
from trading_ig_assistant.services.research_experiment_service import (
    ResearchExperimentService,
    ResearchValidationPolicy,
)

NOW = datetime(2026, 11, 14, 10, 0, tzinfo=UTC)
DATASET_SHA = "a" * 64


def _config() -> ReplayExperimentConfig:
    return ReplayExperimentConfig(
        experiment_id="source-replay",
        dataset_id="dataset-1",
        dataset_version="v1",
        strategy_id="trend_follow",
        rules_version="rules-v1",
        code_revision="revision-1",
        management_mode="fixed",
        currency="EUR",
        fill_model_version="fill-v1",
        price_precision=ReplayPricePrecision.BID_ASK,
    )


def _metrics(*, trades: int = 20, expectancy: str = "0.25") -> ReplayMetrics:
    positive = Decimal(expectancy) > 0
    return ReplayMetrics(
        config=_config(),
        trade_count=trades,
        win_count=trades if positive else 0,
        loss_count=0 if positive else trades,
        flat_count=0,
        net_pnl=Decimal("100") if positive else Decimal("-100"),
        total_r=Decimal(expectancy) * trades,
        expectancy_r=Decimal(expectancy),
        win_rate=Decimal("1") if positive else Decimal("0"),
        max_drawdown=Decimal("10"),
        max_drawdown_r=Decimal("1"),
        gross_profit=Decimal("120") if positive else Decimal("0"),
        gross_loss=Decimal("20") if positive else Decimal("100"),
        profit_factor=Decimal("6") if positive else Decimal("0"),
        average_mfe=Decimal("2"),
        average_mae=Decimal("0.5"),
    )


def _experiment_service(tmp_path):
    store = SQLiteStore(tmp_path / "research.sqlite3")
    store.initialize()
    repository = ResearchExperimentRepository(store)
    service = ResearchExperimentService(
        repository,
        policy=ResearchValidationPolicy(
            minimum_in_sample_trades=20,
            minimum_oos_trades=20,
            minimum_walk_forward_folds=3,
        ),
        now_provider=lambda: NOW,
    )
    experiment = service.ensure_experiment(
        dataset_id="dataset-1",
        dataset_version="v1",
        dataset_sha256=DATASET_SHA,
        strategy_id="trend_follow",
        strategy_version="rules-v1",
        code_revision="revision-1",
        replay_mode=ReplayMode.POINT_IN_TIME_REPLAY,
        parameters={"slow": 21, "fast": 9},
        execution_assumptions={"spread": "attested"},
        provenance=("test",),
    )
    return repository, service, experiment


def test_experiment_identity_and_results_are_idempotent(tmp_path) -> None:
    repository, service, experiment = _experiment_service(tmp_path)
    duplicate = service.ensure_experiment(
        dataset_id="dataset-1",
        dataset_version="v1",
        dataset_sha256=DATASET_SHA,
        strategy_id="trend_follow",
        strategy_version="rules-v1",
        code_revision="revision-1",
        replay_mode=ReplayMode.POINT_IN_TIME_REPLAY,
        parameters={"fast": 9, "slow": 21},
        execution_assumptions={"spread": "attested"},
        provenance=("test",),
    )
    assert duplicate.experiment_id == experiment.experiment_id

    first = service.record_partition(
        experiment=experiment,
        partition_label="in_sample",
        metrics=_metrics(),
    )
    second = service.record_partition(
        experiment=experiment,
        partition_label="in_sample",
        metrics=_metrics(),
    )
    assert second.result_id == first.result_id
    assert len(repository.results(experiment.experiment_id)) == 1


def test_oos_validation_requires_three_positive_chronological_folds(tmp_path) -> None:
    _, service, experiment = _experiment_service(tmp_path)
    statuses = tuple(
        service.record_partition(
            experiment=experiment,
            partition_label=f"walk_forward_{fold}",
            metrics=_metrics(),
        ).candidate_status
        for fold in range(1, 4)
    )
    assert statuses == (
        ResearchCandidateStatus.CANDIDATE,
        ResearchCandidateStatus.CANDIDATE,
        ResearchCandidateStatus.OOS_VALIDATED,
    )


def test_ex_post_and_uncertain_results_remain_hypotheses(tmp_path) -> None:
    _, service, experiment = _experiment_service(tmp_path)
    ex_post = replace(experiment, replay_mode=ReplayMode.EX_POST_DISCOVERY)
    result = service.record_partition(
        experiment=ex_post,
        partition_label="in_sample",
        metrics=_metrics(),
        additional_uncertainty_codes=("MISSING_INTRABAR_ORDER",),
    )
    assert result.candidate_status is ResearchCandidateStatus.HYPOTHESIS


def test_macro_guard_never_uses_a_future_snapshot(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "context.sqlite3")
    store.initialize()
    repository = HistoricalMarketContextRepository(store)
    repository.append(
        HistoricalMarketContextRecord(
            snapshot_id="context-future",
            instrument_id="US_TECH_100",
            effective_at_utc=NOW + timedelta(minutes=5),
            valid_until_utc=NOW + timedelta(hours=1),
            model_id="consultative-model",
            prompt_version="v1",
            directional_bias=DirectionalBias.BULLISH,
            event_risk=EventRisk.LOW,
            confidence=Decimal("0.7"),
            source_signal_ids=("fact-1",),
            reason_codes=(),
            provenance=("fixture",),
        )
    )
    comparison = HistoricalContextReplayService(repository).compare(
        instrument_id="US_TECH_100",
        as_of_utc=NOW,
        technical_direction=ConsultativeDirection.BUY,
    )
    assert comparison.macro_guarded is ConsultativeDirection.WAIT
    assert comparison.snapshot_id is None
    assert comparison.reason_codes == ("HISTORICAL_CONTEXT_UNAVAILABLE",)


def test_macro_guard_blocks_conflict_but_preserves_aligned_signal(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "context.sqlite3")
    store.initialize()
    repository = HistoricalMarketContextRepository(store)
    repository.append(
        HistoricalMarketContextRecord(
            snapshot_id="context-current",
            instrument_id="US_TECH_100",
            effective_at_utc=NOW - timedelta(minutes=5),
            valid_until_utc=NOW + timedelta(minutes=5),
            model_id="consultative-model",
            prompt_version="v1",
            directional_bias=DirectionalBias.BULLISH,
            event_risk=EventRisk.LOW,
            confidence=Decimal("0.7"),
            source_signal_ids=("fact-1",),
            reason_codes=(),
            provenance=("fixture",),
        )
    )
    service = HistoricalContextReplayService(repository)
    aligned = service.compare(
        instrument_id="US_TECH_100",
        as_of_utc=NOW,
        technical_direction=ConsultativeDirection.BUY,
    )
    opposed = service.compare(
        instrument_id="US_TECH_100",
        as_of_utc=NOW,
        technical_direction=ConsultativeDirection.SELL,
    )
    assert aligned.macro_guarded is ConsultativeDirection.BUY
    assert opposed.macro_guarded is ConsultativeDirection.WAIT
    assert opposed.reason_codes == ("MACRO_TECHNICAL_CONFLICT",)
