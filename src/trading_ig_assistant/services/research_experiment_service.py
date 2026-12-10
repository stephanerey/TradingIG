"""Versioned Strategy Lab orchestration without predictive claims by default."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from trading_ig_assistant.domain.replay import ReplayMetrics, ReplayMode
from trading_ig_assistant.domain.research_experiment import (
    ResearchCandidateStatus,
    ResearchExperimentRecord,
    ResearchResultRecord,
)
from trading_ig_assistant.persistence.repositories import (
    DuplicateResearchRecordError,
    ResearchExperimentRepository,
)


@dataclass(frozen=True)
class ResearchValidationPolicy:
    """Conservative gates; these are evidence requirements, not profitability promises."""

    minimum_in_sample_trades: int = 30
    minimum_oos_trades: int = 20
    minimum_walk_forward_folds: int = 3

    def __post_init__(self) -> None:
        if (
            min(
                self.minimum_in_sample_trades,
                self.minimum_oos_trades,
                self.minimum_walk_forward_folds,
            )
            <= 0
        ):
            raise ValueError("research validation thresholds must be positive")


class ResearchExperimentService:
    """Persist deterministic experiments and classify chronological replay evidence."""

    def __init__(
        self,
        repository: ResearchExperimentRepository,
        *,
        policy: ResearchValidationPolicy | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository = repository
        self._policy = policy or ResearchValidationPolicy()
        self._now_provider = now_provider or (lambda: datetime.now(UTC))

    def ensure_experiment(
        self,
        *,
        dataset_id: str,
        dataset_version: str,
        dataset_sha256: str,
        strategy_id: str,
        strategy_version: str,
        code_revision: str,
        replay_mode: ReplayMode,
        parameters: Mapping[str, Any],
        execution_assumptions: Mapping[str, Any],
        provenance: tuple[str, ...],
    ) -> ResearchExperimentRecord:
        parameters_json = _canonical_json(parameters)
        assumptions_json = _canonical_json(execution_assumptions)
        identity = _experiment_id(
            dataset_id,
            dataset_version,
            dataset_sha256,
            strategy_id,
            strategy_version,
            code_revision,
            replay_mode,
            parameters_json,
            assumptions_json,
        )
        experiment = ResearchExperimentRecord(
            experiment_id=identity,
            created_at_utc=self._now_provider(),
            dataset_id=dataset_id,
            dataset_version=dataset_version,
            dataset_sha256=dataset_sha256,
            strategy_id=strategy_id,
            strategy_version=strategy_version,
            code_revision=code_revision,
            replay_mode=replay_mode,
            parameters_json=parameters_json,
            execution_assumptions_json=assumptions_json,
            provenance=provenance,
        )
        try:
            self._repository.append_experiment(experiment)
        except DuplicateResearchRecordError:
            existing = next(
                (
                    row
                    for row in self._repository.experiments(limit=10_000)
                    if row.experiment_id == experiment.experiment_id
                ),
                None,
            )
            if existing is None:
                raise
            return existing
        return experiment

    def record_partition(
        self,
        *,
        experiment: ResearchExperimentRecord,
        partition_label: str,
        metrics: ReplayMetrics,
        additional_uncertainty_codes: tuple[str, ...] = (),
    ) -> ResearchResultRecord:
        if metrics.config.dataset_id != experiment.dataset_id:
            raise ValueError("replay metrics do not belong to the experiment dataset")
        if metrics.config.dataset_version != experiment.dataset_version:
            raise ValueError("replay metrics use a different dataset version")
        uncertainty = tuple(
            dict.fromkeys(
                (
                    *additional_uncertainty_codes,
                    *(("UNCERTAIN_EXECUTION",) if metrics.uncertain_trade_count else ()),
                )
            )
        )
        prior = self._repository.results(experiment.experiment_id)
        status = self._classify(
            experiment=experiment,
            partition_label=partition_label,
            metrics=metrics,
            uncertainty_codes=uncertainty,
            prior_results=prior,
        )
        metrics_json = _canonical_json(
            {
                "trade_count": metrics.trade_count,
                "win_count": metrics.win_count,
                "loss_count": metrics.loss_count,
                "flat_count": metrics.flat_count,
                "net_pnl": str(metrics.net_pnl),
                "total_r": str(metrics.total_r),
                "expectancy_r": str(metrics.expectancy_r),
                "win_rate": str(metrics.win_rate),
                "gross_profit": str(metrics.gross_profit),
                "gross_loss": str(metrics.gross_loss),
                "profit_factor": (
                    str(metrics.profit_factor) if metrics.profit_factor is not None else None
                ),
                "max_drawdown": str(metrics.max_drawdown),
                "max_drawdown_r": str(metrics.max_drawdown_r),
                "average_mfe": str(metrics.average_mfe)
                if metrics.average_mfe is not None
                else None,
                "average_mae": str(metrics.average_mae)
                if metrics.average_mae is not None
                else None,
                "uncertain_trade_count": metrics.uncertain_trade_count,
            }
        )
        result_id = (
            f"result-{_digest(experiment.experiment_id, partition_label, metrics_json)[:24]}"
        )
        result = ResearchResultRecord(
            result_id=result_id,
            experiment_id=experiment.experiment_id,
            recorded_at_utc=self._now_provider(),
            partition_label=partition_label,
            candidate_status=status,
            trade_count=metrics.trade_count,
            net_pnl=metrics.net_pnl,
            expectancy_r=metrics.expectancy_r,
            profit_factor=metrics.profit_factor,
            max_drawdown=metrics.max_drawdown,
            average_mfe=metrics.average_mfe,
            average_mae=metrics.average_mae,
            uncertainty_codes=uncertainty,
            metrics_json=metrics_json,
        )
        try:
            self._repository.append_result(result)
        except DuplicateResearchRecordError:
            existing = next(
                (
                    row
                    for row in self._repository.results(experiment.experiment_id)
                    if row.result_id == result.result_id
                ),
                None,
            )
            if existing is None:
                raise
            return existing
        return result

    def _classify(
        self,
        *,
        experiment: ResearchExperimentRecord,
        partition_label: str,
        metrics: ReplayMetrics,
        uncertainty_codes: tuple[str, ...],
        prior_results: tuple[ResearchResultRecord, ...],
    ) -> ResearchCandidateStatus:
        label = partition_label.lower()
        is_oos = label.startswith("oos") or label.startswith("walk_forward")
        minimum = (
            self._policy.minimum_oos_trades if is_oos else self._policy.minimum_in_sample_trades
        )
        if experiment.replay_mode is ReplayMode.EX_POST_DISCOVERY:
            return ResearchCandidateStatus.HYPOTHESIS
        if metrics.trade_count < minimum or uncertainty_codes:
            return ResearchCandidateStatus.HYPOTHESIS
        if metrics.expectancy_r <= 0 or metrics.net_pnl <= 0:
            return ResearchCandidateStatus.REJECTED
        if metrics.profit_factor is None or metrics.profit_factor <= 1:
            return ResearchCandidateStatus.REJECTED
        if not is_oos:
            return ResearchCandidateStatus.CANDIDATE
        acceptable_folds = sum(
            1
            for row in prior_results
            if (
                row.partition_label.lower().startswith("oos")
                or row.partition_label.lower().startswith("walk_forward")
            )
            and row.trade_count >= self._policy.minimum_oos_trades
            and row.expectancy_r > 0
            and row.net_pnl > 0
            and row.profit_factor is not None
            and row.profit_factor > 1
            and not row.uncertainty_codes
        )
        if acceptable_folds + 1 >= self._policy.minimum_walk_forward_folds:
            return ResearchCandidateStatus.OOS_VALIDATED
        return ResearchCandidateStatus.CANDIDATE


def _canonical_json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def identify_research_experiment(
    *,
    dataset_id: str,
    dataset_version: str,
    dataset_sha256: str,
    strategy_id: str,
    strategy_version: str,
    code_revision: str,
    replay_mode: ReplayMode,
    parameters: Mapping[str, Any],
    execution_assumptions: Mapping[str, Any],
) -> str:
    """Compute the journal identity before an experiment has completed."""
    return _experiment_id(
        dataset_id,
        dataset_version,
        dataset_sha256,
        strategy_id,
        strategy_version,
        code_revision,
        replay_mode,
        _canonical_json(parameters),
        _canonical_json(execution_assumptions),
    )


def _experiment_id(
    dataset_id: str,
    dataset_version: str,
    dataset_sha256: str,
    strategy_id: str,
    strategy_version: str,
    code_revision: str,
    replay_mode: ReplayMode,
    parameters_json: str,
    assumptions_json: str,
) -> str:
    identity = _digest(
        dataset_id,
        dataset_version,
        dataset_sha256,
        strategy_id,
        strategy_version,
        code_revision,
        replay_mode.value,
        parameters_json,
        assumptions_json,
    )
    return f"research-{identity[:24]}"


def _digest(*parts: str) -> str:
    return sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
