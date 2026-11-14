"""Bounded read models for R10 diagnostics, Strategy Lab and simulation monitoring."""

from __future__ import annotations

from datetime import UTC, datetime

from trading_ig_assistant.app.projections.research_dashboard import ResearchDashboardVM
from trading_ig_assistant.app.projections.research_diagnostics import (
    MarketSeriesHealthVM,
    ResearchExperimentVM,
)
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.persistence.repositories import (
    MarketCandleRepository,
    MarketDataEventRepository,
    ResearchExperimentRepository,
    TradeProposalRepository,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.research_projection_service import (
    project_market_series_health,
    project_research_dashboard,
    project_research_experiment,
)


class ResearchReadModelService:
    """Read-only, bounded access to persisted R10 evidence."""

    def __init__(self, store: SQLiteStore) -> None:
        store.initialize()
        self._candles = MarketCandleRepository(store)
        self._events = MarketDataEventRepository(store)
        self._experiments = ResearchExperimentRepository(store)
        self._proposals = TradeProposalRepository(store)

    def data_quality(
        self,
        *,
        environment: str,
        account_id: str | None,
        observed_at_utc: datetime | None = None,
        max_scopes: int = 100,
        max_candles_per_scope: int = 10_000,
    ) -> tuple[MarketSeriesHealthVM, ...]:
        observed = observed_at_utc or datetime.now(UTC)
        account_ref = opaque_ig_account_ref(account_id)
        scopes = self._candles.scopes(
            environment=environment,
            account_ref=account_ref,
            limit=max_scopes,
        )
        return tuple(
            project_market_series_health(
                instrument_id=scope.source_epic,
                scope=scope,
                candles=self._candles.load_latest(
                    scope,
                    limit=max_candles_per_scope,
                ),
                events=self._events.list_for_scope(scope),
                observed_at_utc=observed,
            )
            for scope in scopes
        )

    def strategy_lab(self, *, max_experiments: int = 100) -> tuple[ResearchExperimentVM, ...]:
        rows: list[ResearchExperimentVM] = []
        for experiment in self._experiments.experiments(limit=max_experiments):
            rows.extend(
                project_research_experiment(experiment, result)
                for result in self._experiments.results(experiment.experiment_id)
            )
        return tuple(rows)

    def dashboard(
        self,
        *,
        environment: str,
        account_id: str | None,
        generated_at_utc: datetime | None = None,
        max_proposals: int = 200,
    ) -> ResearchDashboardVM:
        account_ref = opaque_ig_account_ref(account_id)
        proposals = tuple(
            proposal
            for proposal in self._proposals.proposals(limit=max_proposals)
            if proposal.environment == environment and proposal.account_ref == account_ref
        )
        transitions = {
            proposal.proposal_id: self._proposals.transitions(proposal.proposal_id)
            for proposal in proposals
        }
        correlations = {
            proposal.proposal_id: self._proposals.correlations(proposal.proposal_id)
            for proposal in proposals
        }
        return project_research_dashboard(
            generated_at_utc=generated_at_utc or datetime.now(UTC),
            proposals=proposals,
            transitions=transitions,
            correlations=correlations,
        )
