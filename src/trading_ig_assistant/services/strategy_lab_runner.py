"""Bounded, cancellable point-in-time experiments on closed local data."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from functools import cache, partial
from pathlib import Path
from typing import Any

from trading_ig_assistant import __version__
from trading_ig_assistant.domain.analysis import TECHNICAL_STRATEGY_IDS, Strategy, StrategyId
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_sentiment import SENTIMENT_POLICY_VERSION, MarketSentiment
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.replay import (
    ReplayDataset,
    ReplayExperimentConfig,
    ReplayMode,
    ReplayPricePrecision,
)
from trading_ig_assistant.domain.replay_validation import (
    ReplayDatasetFingerprint,
    ReplayValidationPlan,
)
from trading_ig_assistant.domain.research_experiment import ResearchCandidateStatus
from trading_ig_assistant.persistence.repositories import MarketCandleScope
from trading_ig_assistant.services.market_sentiment_economics_service import (
    REPLAY_OHLC_FILL_MODEL_VERSION,
    MarketSentimentEconomicsComparison,
    PortfolioReplayCapResult,
    PortfolioReplayLeg,
    ReplayEconomicsAssumptions,
    ReplayEconomicsVariant,
    compare_portfolio_position_caps,
    simulate_market_sentiment_economics,
)
from trading_ig_assistant.services.market_sentiment_replay_service import (
    MAX_SENTIMENT_REPLAY_CANDLES,
    partition_market_sentiment_replay,
    run_market_sentiment_replay,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.replay_capacity_example import run_capacity_example
from trading_ig_assistant.services.replay_economics_example import (
    FICTIONAL_REPLAY_ASSUMPTIONS,
    build_market_replay_example,
)
from trading_ig_assistant.services.replay_indicator_service import ReplayIndicatorService
from trading_ig_assistant.services.replay_postmortem_export import export_replay_postmortem
from trading_ig_assistant.services.replay_postmortem_service import (
    ReplayPostmortem,
    build_replay_postmortem,
)
from trading_ig_assistant.services.replay_validation_service import (
    build_chronological_validation_plan,
    build_rolling_walk_forward_plan,
    fingerprint_replay_dataset,
)
from trading_ig_assistant.services.research_experiment_service import (
    ResearchExperimentService,
    identify_research_experiment,
)
from trading_ig_assistant.services.scanner_preview_service import (
    default_scanner_strategy_profile,
    required_closed_candles,
)
from trading_ig_assistant.services.strategy_lab_dataset_service import (
    StrategyLabDatasetRequest,
    StrategyLabDatasetService,
)
from trading_ig_assistant.services.technical_strategy_service import (
    BreakoutStrategy,
    PullbackStrategy,
    TrendFollowStrategy,
)

_REFERENCE_EPICS = dict(INITIAL_IG_REFERENCE_EPICS)
MAX_PORTFOLIO_REPLAY_CANDLES_PER_MARKET = 4_000
_PROFILE_NAMES = ("standard", "prudent", "reactif")
_LAB_VERSION = "strategy-lab-v1"
_REVISION = (
    f"{__version__}/{_LAB_VERSION}/{SENTIMENT_POLICY_VERSION}/{REPLAY_OHLC_FILL_MODEL_VERSION}"
)
_Context = Callable[[CanonicalUnderlyingId, datetime], MarketSentiment]


class StrategyLabRunCancelled(RuntimeError):
    """The caller cancelled the local computation before persistence."""


@dataclass(frozen=True)
class StrategyLabArchiveSelection:
    market: CanonicalUnderlyingId
    scope: MarketCandleScope
    starts_at_utc: datetime
    ends_at_utc: datetime


@dataclass(frozen=True)
class StrategyLabRunRequest:
    strategy_id: str
    profile: str = "standard"
    assumptions: ReplayEconomicsAssumptions | None = None
    archive: StrategyLabArchiveSelection | None = None
    walk_forward: bool = False
    currency: str = "EUR"
    mode: ReplayMode = ReplayMode.POINT_IN_TIME_REPLAY

    def __post_init__(self) -> None:
        if self.strategy_id not in TECHNICAL_STRATEGY_IDS:
            raise ValueError("Strategy Lab requires a supported technical strategy.")
        if self.profile not in (*_PROFILE_NAMES, "comparison"):
            raise ValueError("Strategy Lab requires a supported parameter profile.")
        if not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise ValueError("Strategy Lab requires a three-letter uppercase currency.")
        if self.archive is not None and self.assumptions is None:
            raise ValueError("An archived market requires explicit monetary assumptions.")
        if not isinstance(self.mode, ReplayMode):
            raise ValueError("Strategy Lab requires a supported replay mode.")
        if self.mode is ReplayMode.EX_POST_DISCOVERY and self.walk_forward:
            raise ValueError("Ex-post discovery cannot use a walk-forward validation plan.")


@dataclass(frozen=True)
class StrategyLabFoldResult:
    number: int
    economics: MarketSentimentEconomicsComparison
    postmortem: ReplayPostmortem


@dataclass(frozen=True)
class StrategyLabExperimentResult:
    profile: str
    strategy_id: str
    experiment_id: str
    folds: tuple[StrategyLabFoldResult, ...]
    candidate_status: ResearchCandidateStatus = ResearchCandidateStatus.HYPOTHESIS
    mode: ReplayMode = ReplayMode.POINT_IN_TIME_REPLAY

    @property
    def economics(self) -> MarketSentimentEconomicsComparison:
        return self.folds[-1].economics

    @property
    def postmortem(self) -> ReplayPostmortem:
        return self.folds[-1].postmortem


@dataclass(frozen=True)
class StrategyLabRunResult:
    synthetic: bool
    dataset: ReplayDatasetFingerprint
    experiments: tuple[StrategyLabExperimentResult, ...]
    validation_plan: ReplayValidationPlan | None
    mode: ReplayMode = ReplayMode.POINT_IN_TIME_REPLAY

    @property
    def dataset_sha256(self) -> str:
        return self.dataset.sha256


@dataclass(frozen=True)
class _ReplayInputs:
    dataset: ReplayDataset
    market: CanonicalUnderlyingId
    sentiment_at: _Context
    context_identity: str
    provenance: tuple[str, ...]


@dataclass(frozen=True)
class _Profile:
    name: str
    strategy_id: str
    new_strategy: Callable[..., Strategy]
    version: str
    parameters: dict[str, Any]
    warmup: int


class StrategyLabRunner:
    def __init__(
        self,
        dataset_service: StrategyLabDatasetService | None = None,
        experiment_service: ResearchExperimentService | None = None,
        *,
        market_watch_service: MarketWatchService | None = None,
    ) -> None:
        self._datasets = dataset_service
        self._experiments = experiment_service
        self._watch = market_watch_service

    def run(
        self,
        request: StrategyLabRunRequest,
        *,
        on_progress: Callable[[int, int], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> StrategyLabRunResult:
        checkpoint = _cancellation_checkpoint(is_cancelled)
        checkpoint()
        profiles = tuple(
            _strategy_profile(StrategyId(request.strategy_id), name)
            for name in (_PROFILE_NAMES if request.profile == "comparison" else (request.profile,))
        )
        warmup = max(profile.warmup for profile in profiles)
        inputs = self._prepare_inputs(request.archive, warmup, checkpoint)
        synthetic = request.archive is None
        dataset = inputs.dataset
        indicators = ReplayIndicatorService(dataset)
        plan = (
            _validation_plan(dataset, warmup, synthetic, request.walk_forward)
            if request.mode is ReplayMode.POINT_IN_TIME_REPLAY
            else None
        )
        fold_numbers = tuple(fold.fold_number for fold in plan.folds) if plan is not None else (1,)
        fingerprint = plan.dataset if plan is not None else fingerprint_replay_dataset(dataset)
        assumptions = request.assumptions or FICTIONAL_REPLAY_ASSUMPTIONS
        total = len(profiles) * (len(dataset.candles) + len(fold_numbers))
        completed = 0
        report_every = max(1, total // 100)
        if on_progress is not None:
            on_progress(0, total)

        def advance() -> None:
            nonlocal completed
            checkpoint()
            completed += 1
            if on_progress is not None and (completed % report_every == 0 or completed == total):
                on_progress(completed, total)

        @cache
        def sentiment_at(market: CanonicalUnderlyingId, instant: datetime) -> MarketSentiment:
            checkpoint()
            return inputs.sentiment_at(market, instant)

        results = []
        pending_persistence = []
        for profile in profiles:
            experiment = _experiment_parameters(
                inputs,
                profile,
                fingerprint.sha256,
                plan,
                assumptions,
                request,
            )
            experiment_id = identify_research_experiment(**experiment)
            # Discovery uses the same chronological engine and simply has no held-out partition.
            comparison = run_market_sentiment_replay(
                _replay_config(dataset, profile, experiment_id, request.currency),
                dataset,
                profile.new_strategy(indicators=indicators),
                market=inputs.market,
                sentiment_at=sentiment_at,
                required_warmup_points=profile.warmup,
                checkpoint=advance,
            )
            folds = []
            for fold_number in fold_numbers:
                selected = (
                    partition_market_sentiment_replay(
                        comparison,
                        dataset,
                        plan,
                        test_fold_number=fold_number,
                    )
                    if plan is not None
                    else comparison
                )
                economics = simulate_market_sentiment_economics(
                    selected,
                    dataset,
                    assumptions,
                    sentiment_at=sentiment_at,
                    checkpoint=checkpoint,
                )
                report = build_replay_postmortem(selected, economics, dataset)
                folds.append(StrategyLabFoldResult(fold_number, economics, report))
                advance()
            result = StrategyLabExperimentResult(
                profile.name,
                profile.strategy_id,
                experiment_id,
                tuple(folds),
                mode=request.mode,
            )
            results.append(result)
            pending_persistence.append((experiment, result))

        # Start archive writes only after the complete computation has succeeded.
        checkpoint()
        if self._experiments is not None:
            for evidence, result in pending_persistence:
                self._persist(result, evidence, inputs.provenance, synthetic)
        return StrategyLabRunResult(synthetic, fingerprint, tuple(results), plan, request.mode)

    def run_capacity(
        self,
        request: StrategyLabRunRequest,
        selections: tuple[StrategyLabArchiveSelection, ...] = (),
        *,
        variant: ReplayEconomicsVariant = ReplayEconomicsVariant.TECHNICAL_ONLY,
        on_progress: Callable[[int, int], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> tuple[PortfolioReplayCapResult, ...]:
        """Repeat capacity on a shared portfolio and an aligned, explicitly selected timeline."""
        checkpoint = _cancellation_checkpoint(is_cancelled)
        checkpoint()
        if not selections:
            if request.archive is not None:
                raise ValueError("Choose two or three exact archive markets for portfolio replay.")
            if on_progress is not None:
                on_progress(0, 1)
            results = run_capacity_example(
                assumptions=request.assumptions, currency=request.currency, variant=variant
            )
            checkpoint()
            if on_progress is not None:
                on_progress(1, 1)
            return results
        if request.assumptions is None or request.profile == "comparison" or request.walk_forward:
            raise ValueError(
                "Portfolio replay requires one profile and explicit monetary assumptions."
            )
        if not 2 <= len(selections) <= 3 or len(
            {selection.market for selection in selections}
        ) != len(selections):
            raise ValueError("Portfolio replay requires two or three distinct approved markets.")
        if (
            len(
                {
                    (
                        selection.scope.environment,
                        selection.scope.account_ref,
                        selection.starts_at_utc,
                        selection.ends_at_utc,
                    )
                    for selection in selections
                }
            )
            != 1
        ):
            raise ValueError("Portfolio replay requires a shared account scope and UTC window.")
        profile = _strategy_profile(StrategyId(request.strategy_id), request.profile)
        progress_total = len(selections) + 1
        if on_progress is not None:
            on_progress(0, progress_total)
        legs = []
        contexts: dict[CanonicalUnderlyingId, _Context] = {}

        @cache
        def sentiment_at(market: CanonicalUnderlyingId, at: datetime) -> MarketSentiment:
            checkpoint()
            return contexts[market](market, at)

        for number, selection in enumerate(selections, 1):
            inputs = self._prepare_inputs(
                selection, profile.warmup, checkpoint,
                max_candles=MAX_PORTFOLIO_REPLAY_CANDLES_PER_MARKET,
            )
            contexts[inputs.market] = inputs.sentiment_at
            config = _replay_config(
                inputs.dataset, profile, "strategy-lab-portfolio", request.currency
            )
            comparison = run_market_sentiment_replay(
                config,
                inputs.dataset,
                profile.new_strategy(indicators=ReplayIndicatorService(inputs.dataset)),
                market=inputs.market,
                sentiment_at=sentiment_at,
                required_warmup_points=profile.warmup,
                checkpoint=checkpoint,
            )
            legs.append(PortfolioReplayLeg(comparison, inputs.dataset))
            if on_progress is not None:
                on_progress(number, progress_total)
        results = compare_portfolio_position_caps(
            tuple(legs),
            request.assumptions,
            sentiment_at=sentiment_at,
            position_caps=tuple(range(1, len(legs) + 1)),
            variant=variant,
            checkpoint=checkpoint,
        )
        if on_progress is not None:
            on_progress(progress_total, progress_total)
        return results

    def _prepare_inputs(
        self,
        archive: StrategyLabArchiveSelection | None,
        warmup: int,
        checkpoint: Callable[[], None],
        *,
        max_candles: int = MAX_SENTIMENT_REPLAY_CANDLES,
    ) -> _ReplayInputs:
        if archive is None:
            dataset, market, context = build_market_replay_example()
            return _ReplayInputs(dataset, market, context, "fictional-fomc:v1", ("synthetic-data",))
        if self._datasets is None:
            raise ValueError("The local candle database is unavailable.")
        if not isinstance(
            archive.market, CanonicalUnderlyingId
        ) or archive.scope.source_epic != _REFERENCE_EPICS.get(archive.market):
            raise ValueError("The EPIC must match the approved reference for the selected market.")
        dataset_request = StrategyLabDatasetRequest(
            archive.scope,
            archive.starts_at_utc,
            archive.ends_at_utc,
            warmup,
            max_candles=max_candles,
            batch_size=250,
            point_in_time_stream=True,
        )
        if dataset_request.scope.resolution_seconds != 60 or (
            dataset_request.ends_at_utc - dataset_request.starts_at_utc
            > timedelta(minutes=max_candles)
        ):
            raise ValueError(f"Strategy Lab requires M1 and at most {max_candles:,} minutes.")
        qualified = self._datasets.qualify(dataset_request, checkpoint=checkpoint)
        checkpoint()
        dataset = qualified.replay_dataset
        if self._watch is None:
            return _ReplayInputs(
                dataset, archive.market, _unknown_context, "unavailable", qualified.provenance
            )
        history = self._watch.prepare_replay_history(
            starts_at_utc=archive.starts_at_utc,
            ends_at_utc=dataset.candle_available_at(len(dataset.candles) - 1),
        )
        checkpoint()
        return _ReplayInputs(
            dataset, archive.market, history.score, history.fingerprint(), qualified.provenance
        )

    def _persist(
        self,
        result: StrategyLabExperimentResult,
        parameters: dict[str, Any],
        provenance: tuple[str, ...],
        synthetic: bool,
    ) -> None:
        assert self._experiments is not None
        record = self._experiments.ensure_experiment(
            **parameters, provenance=(_LAB_VERSION, *provenance)
        )
        for fold in result.folds:
            label = (
                "full" if result.mode is ReplayMode.EX_POST_DISCOVERY else f"oos_fold_{fold.number}"
            )
            for variant in fold.economics.variants:
                reasons = ["UNVALIDATED_LAB_DESIGN"]
                if synthetic:
                    reasons.append("SYNTHETIC_DATA")
                if variant.metrics.trade_count == 0:
                    reasons.append("NO_CLOSED_TRADES")
                self._experiments.record_partition(
                    experiment=record,
                    partition_label=f"{label}:{variant.variant.value}",
                    metrics=variant.metrics,
                    additional_uncertainty_codes=tuple(reasons),
                )


def export_strategy_lab_postmortem(
    path: Path,
    experiment: StrategyLabExperimentResult,
    *,
    synthetic: bool,
    fold_number: int | None = None,
) -> None:
    fold = (
        experiment.folds[-1]
        if fold_number is None
        else next((item for item in experiment.folds if item.number == fold_number), None)
    )
    if fold is None:
        raise ValueError("The requested Strategy Lab fold is unavailable.")
    if synthetic != (fold.postmortem.data_source == "SYNTHETIC"):
        raise ValueError("The selected fold does not match the requested export source.")
    export_replay_postmortem(path, fold.postmortem, synthetic=synthetic)


def _strategy_profile(strategy_id: StrategyId, name: str) -> _Profile:
    base = default_scanner_strategy_profile()
    version = base.profile_id if name == "standard" else f"{base.profile_id}/{_LAB_VERSION}/{name}"
    cautious = name == "prudent"
    if name != "standard":
        base = replace(
            base,
            profile_id=version,
            trend_follow=replace(
                base.trend_follow,
                strategy_version=version,
                slow_ema_period=25 if cautious else 17,
                max_extension_atr=Decimal("1.25" if cautious else "1.75"),
            ),
            breakout=replace(
                base.breakout,
                strategy_version=version,
                level_lookback=24 if cautious else 16,
                minimum_breakout_atr=Decimal("0.35" if cautious else "0.15"),
            ),
            pullback=replace(
                base.pullback,
                strategy_version=version,
                slow_ema_period=25 if cautious else 17,
                maximum_distance_atr=Decimal("0.75" if cautious else "1.25"),
            ),
        )
    if strategy_id is StrategyId.TREND_FOLLOW:
        config, strategy_type = base.trend_follow, TrendFollowStrategy
    elif strategy_id is StrategyId.BREAKOUT:
        config, strategy_type = base.breakout, BreakoutStrategy
    else:
        config, strategy_type = base.pullback, PullbackStrategy
    warmup = required_closed_candles(replace(base, enabled_strategies=(strategy_id,)))
    return _Profile(
        name, strategy_id.value, partial(strategy_type, config),
        version, _json_parameters(config), warmup,
    )


def _validation_plan(
    dataset: ReplayDataset, warmup: int, synthetic: bool, walk_forward: bool
) -> ReplayValidationPlan:
    count = len(dataset.candles)
    if walk_forward:
        validation = max(1, count // 8)
        test = (count - max(warmup, count // 3) - validation) // 3
        if test < 2:
            raise ValueError("The dataset is too short for three non-overlapping test folds.")
        return build_rolling_walk_forward_plan(
            dataset,
            train_points=count - validation - 3 * test,
            validation_points=validation,
            test_points=test,
            step_points=test,
        )
    train = max(warmup, 24 if synthetic else (count * 3) // 5)
    validation = 10 if synthetic else max(1, count // 5)
    test = count - train - validation
    if test < 2:
        raise ValueError("The dataset is too short for training, validation and a locked test.")
    return build_chronological_validation_plan(
        dataset, train_points=train, validation_points=validation, test_points=test
    )


def _replay_config(
    dataset: ReplayDataset,
    profile: _Profile,
    experiment_id: str,
    currency: str,
) -> ReplayExperimentConfig:
    return ReplayExperimentConfig(
        experiment_id=experiment_id,
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.dataset_version,
        strategy_id=profile.strategy_id,
        rules_version=profile.version,
        code_revision=_REVISION,
        management_mode="market-filter-comparison",
        currency=currency,
        fill_model_version=REPLAY_OHLC_FILL_MODEL_VERSION,
        price_precision=ReplayPricePrecision.OHLC_APPROXIMATION,
    )


def _experiment_parameters(
    inputs: _ReplayInputs,
    profile: _Profile,
    dataset_sha256: str,
    plan: ReplayValidationPlan | None,
    assumptions: ReplayEconomicsAssumptions,
    request: StrategyLabRunRequest,
) -> dict[str, Any]:
    return {
        "dataset_id": inputs.dataset.dataset_id,
        "dataset_version": inputs.dataset.dataset_version,
        "dataset_sha256": dataset_sha256,
        "strategy_id": profile.strategy_id,
        "strategy_version": profile.version,
        "code_revision": _REVISION,
        "replay_mode": request.mode,
        "parameters": {
            "market": inputs.market.value,
            "profile": profile.name,
            "configured_profiles": request.profile,
            "strategy": profile.parameters,
            "historical_context": inputs.context_identity,
            "plan": [
                plan.mode.value,
                plan.train_points,
                plan.validation_points,
                plan.test_points,
                plan.step_points,
            ]
            if plan is not None
            else None,
        },
        "execution_assumptions": {**_json_parameters(assumptions), "currency": request.currency},
    }


def _json_parameters(config: Any) -> dict[str, Any]:
    def convert(value: object) -> str | int:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, timedelta):
            return value // timedelta(microseconds=1)
        raise TypeError("Unsupported Strategy Lab parameter.")

    return json.loads(json.dumps(asdict(config), default=convert))


def _cancellation_checkpoint(is_cancelled: Callable[[], bool] | None) -> Callable[[], None]:
    def checkpoint() -> None:
        if is_cancelled is not None and is_cancelled():
            raise StrategyLabRunCancelled()

    return checkpoint


def _unknown_context(market: CanonicalUnderlyingId, at: datetime) -> MarketSentiment:
    return score_market_sentiment(market, (), as_of_utc=at)
