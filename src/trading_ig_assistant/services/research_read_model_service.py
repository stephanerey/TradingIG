"""Bounded read models for R10 diagnostics, Strategy Lab and simulation monitoring."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime

from trading_ig_assistant.app.projections.research_dashboard import ResearchDashboardVM
from trading_ig_assistant.app.projections.research_diagnostics import (
    MarketSeriesHealthVM,
    ResearchExperimentVM,
)
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.proposal_lifecycle import (
    ProposalCorrelationRecord,
    ProposalTransition,
    proposal_scope_ref,
)
from trading_ig_assistant.persistence.repositories import (
    DuplicateJournalEventError,
    JournalEventRepository,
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
from trading_ig_assistant.services.scanner_draft_observation import project_scanner_draft


class ResearchReadModelService:
    """Bounded access to persisted research and Scanner review evidence."""

    def __init__(self, store: SQLiteStore) -> None:
        store.initialize()
        self._candles = MarketCandleRepository(store)
        self._events = MarketDataEventRepository(store)
        self._experiments = ResearchExperimentRepository(store)
        self._proposals = TradeProposalRepository(store)
        self._journal = JournalEventRepository(store)

    def record_scanner_draft(self, event: JournalEvent) -> None:
        try:
            self._journal.append(event)
        except DuplicateJournalEventError:
            # The event identity includes all canonical observation content.
            return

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
        generated = generated_at_utc or datetime.now(UTC)
        if account_id is None or not account_id.strip():
            return ResearchDashboardVM(generated, (), (), ())
        account_ref = opaque_ig_account_ref(account_id)
        if environment != "simulation":
            account_ref = proposal_scope_ref(environment, account_ref)
        journal = self._proposals.scoped_journal(account_ref=account_ref, limit=max_proposals)
        transitions: dict[str, list[ProposalTransition]] = defaultdict(list)
        for transition in journal.transitions:
            transitions[transition.proposal_id].append(transition)
        correlations: dict[str, list[ProposalCorrelationRecord]] = defaultdict(list)
        for correlation in journal.correlations:
            correlations[correlation.proposal_id].append(correlation)
        dashboard = project_research_dashboard(
            generated_at_utc=generated,
            proposals=journal.proposals,
            transitions={key: tuple(value) for key, value in transitions.items()},
            correlations={key: tuple(value) for key, value in correlations.items()},
            ordered_transitions=journal.transitions,
        )
        observations = tuple(
            row for event in self._journal.recent_scanner_draft_observations(
                account_ref=account_ref, limit=max_proposals,
            ) if (row := project_scanner_draft(event)) is not None
        )
        return replace(dashboard, scanner_draft_observations=observations)
