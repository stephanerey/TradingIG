"""Repositories over the explicit local SQLite store."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Any

from trading_ig_assistant.domain.ai_context import MarketContextSnapshot
from trading_ig_assistant.domain.historical_context import HistoricalMarketContextRecord
from trading_ig_assistant.domain.journal import JournalEvent, PnlStatus
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import Candle, CandleSource, ChartPriceBasis
from trading_ig_assistant.domain.market_history import (
    MarketDataEvent,
    MarketDataIssueKind,
    ProviderHealthState,
)
from trading_ig_assistant.domain.market_intelligence import ArticleEvidenceBundle
from trading_ig_assistant.domain.proposal_lifecycle import (
    ProposalCorrelationRecord,
    ProposalCorrelationType,
    ProposalState,
    ProposalTransition,
    TradeProposalRecord,
    validate_proposal_transition,
)
from trading_ig_assistant.domain.proposal_scanner_audit import (
    DRAFT_PROVENANCE_PREFIX,
    SCANNER_DRAFT_OBSERVED,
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
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.utils.redaction import is_secret_key


class DuplicateJournalEventError(RuntimeError):
    """Raised when an immutable event ID is appended twice."""


class UnsafeJournalPayloadError(ValueError):
    """Raised when a payload contains authentication material."""


class CorruptPaperSnapshotError(ValueError):
    """Raised when a persisted Paper checkpoint fails validation."""


class DuplicateResearchRecordError(RuntimeError):
    """Raised when an immutable research or lifecycle ID is appended twice."""


class ProposalLifecycleError(RuntimeError):
    """Raised when a persisted proposal transition is inconsistent."""


@dataclass(frozen=True)
class MarketCandleScope:
    """Exact, pseudonymized identity of one canonical candle series."""

    environment: str
    account_ref: str
    source_epic: str
    price_basis: ChartPriceBasis
    resolution_seconds: int = 60

    def __post_init__(self) -> None:
        if self.environment not in {"demo", "live"}:
            raise ValueError("Candle scope requires an explicit IG environment.")
        if not self.account_ref.strip() or not self.source_epic.strip():
            raise ValueError("Candle scope requires account and source EPIC references.")
        if self.resolution_seconds <= 0:
            raise ValueError("Candle resolution must be positive.")


@dataclass(frozen=True)
class StreamCandleReceipt:
    """An original closed stream candle and when it first reached SQLite."""

    candle: Candle
    received_at_utc: datetime


@dataclass(frozen=True)
class ProposalJournalSnapshot:
    proposals: tuple[TradeProposalRecord, ...]
    transitions: tuple[ProposalTransition, ...]
    correlations: tuple[ProposalCorrelationRecord, ...]


class MarketCandleRepository:
    """Append closed candles and expose only the latest immutable correction."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def append_closed(
        self,
        scope: MarketCandleScope,
        candle: Candle,
        *,
        source: CandleSource = CandleSource.STREAM,
        quality: str = "closed",
        ingested_at_utc: datetime | None = None,
    ) -> bool:
        _require_utc(candle.timestamp, "Candle timestamp")
        ingested = ingested_at_utc or datetime.now(UTC)
        _require_utc(ingested, "Candle ingestion timestamp")
        values = _market_candle_values(candle)
        with self._store.connection() as connection:
            row = connection.execute(
                """
                SELECT open_value, high_value, low_value, close_value,
                       volume_value, source, quality, correction_version
                FROM market_candles
                WHERE environment = ? AND account_ref = ? AND source_epic = ?
                  AND price_basis = ? AND resolution_seconds = ?
                  AND timestamp_utc = ?
                ORDER BY correction_version DESC
                LIMIT 1
                """,
                (*_market_candle_scope_values(scope), _utc_text(candle.timestamp)),
            ).fetchone()
            if row is not None and (
                str(row["open_value"]),
                str(row["high_value"]),
                str(row["low_value"]),
                str(row["close_value"]),
                str(row["volume_value"]) if row["volume_value"] is not None else None,
                str(row["source"]),
                str(row["quality"]),
            ) == (*values, source.value, quality):
                return False
            correction_version = 1 if row is None else int(row["correction_version"]) + 1
            connection.execute(
                """
                INSERT INTO market_candles(
                    environment, account_ref, source_epic, price_basis,
                    resolution_seconds, timestamp_utc, open_value, high_value,
                    low_value, close_value, volume_value, source, quality,
                    correction_version, ingested_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    *_market_candle_scope_values(scope),
                    _utc_text(candle.timestamp),
                    *values,
                    source.value,
                    quality,
                    correction_version,
                    _utc_text(ingested),
                ),
            )
        return True

    def load_latest(
        self,
        scope: MarketCandleScope,
        *,
        limit: int = 10_000,
    ) -> tuple[Candle, ...]:
        if limit <= 0:
            return ()
        with self._store.connection() as connection:
            rows = connection.execute(
                """
                SELECT timestamp_utc, open_value, high_value, low_value,
                       close_value, volume_value
                FROM market_candles AS candle
                WHERE environment = ? AND account_ref = ? AND source_epic = ?
                  AND price_basis = ? AND resolution_seconds = ?
                  AND correction_version = (
                      SELECT MAX(revision.correction_version)
                      FROM market_candles AS revision
                      WHERE revision.environment = candle.environment
                        AND revision.account_ref = candle.account_ref
                        AND revision.source_epic = candle.source_epic
                        AND revision.price_basis = candle.price_basis
                        AND revision.resolution_seconds = candle.resolution_seconds
                        AND revision.timestamp_utc = candle.timestamp_utc
                  )
                ORDER BY timestamp_utc DESC
                LIMIT ?
                """,
                (*_market_candle_scope_values(scope), limit),
            ).fetchall()
        return tuple(
            Candle(
                timestamp=datetime.fromisoformat(str(row["timestamp_utc"]).replace("Z", "+00:00")),
                open=Decimal(str(row["open_value"])),
                high=Decimal(str(row["high_value"])),
                low=Decimal(str(row["low_value"])),
                close=Decimal(str(row["close_value"])),
                volume=(
                    Decimal(str(row["volume_value"]))
                    if row["volume_value"] is not None
                    else None
                ),
            )
            for row in reversed(rows)
        )

    def iter_range(
        self,
        scope: MarketCandleScope,
        *,
        starts_at_utc: datetime,
        ends_at_utc: datetime,
        batch_size: int = 1_000,
        max_candles: int = 10_000,
    ) -> Iterator[tuple[Candle, ...]]:
        """Yield canonical closed candles in bounded chronological batches.

        The requested interval is half-open: ``starts_at_utc`` is included and
        ``ends_at_utc`` is excluded. Corrections remain append-only in SQLite;
        only the latest correction for each timestamp is exposed.
        """

        for rows in self._iter_range_rows(
            scope,
            starts_at_utc=starts_at_utc,
            ends_at_utc=ends_at_utc,
            batch_size=batch_size,
            max_candles=max_candles,
            first_stream_receipts=False,
        ):
            yield tuple(_market_candle_from_row(row) for row in rows)

    def iter_first_stream_receipts(
        self,
        scope: MarketCandleScope,
        *,
        starts_at_utc: datetime,
        ends_at_utc: datetime,
        batch_size: int = 1_000,
        max_candles: int = 10_000,
    ) -> Iterator[tuple[StreamCandleReceipt, ...]]:
        """Yield first receipts only, never substituting later candle corrections."""

        for rows in self._iter_range_rows(
            scope,
            starts_at_utc=starts_at_utc,
            ends_at_utc=ends_at_utc,
            batch_size=batch_size,
            max_candles=max_candles,
            first_stream_receipts=True,
        ):
            yield tuple(
                StreamCandleReceipt(
                    candle=_market_candle_from_row(row),
                    received_at_utc=datetime.fromisoformat(str(row["ingested_at_utc"])),
                )
                for row in rows
            )

    def _iter_range_rows(
        self,
        scope: MarketCandleScope,
        *,
        starts_at_utc: datetime,
        ends_at_utc: datetime,
        batch_size: int,
        max_candles: int,
        first_stream_receipts: bool,
    ) -> Iterator[list[sqlite3.Row]]:
        _require_utc(starts_at_utc, "Candle range start")
        _require_utc(ends_at_utc, "Candle range end")
        if ends_at_utc <= starts_at_utc:
            raise ValueError("Candle range end must follow its start.")
        if batch_size <= 0 or max_candles <= 0:
            raise ValueError("Candle range batch size and limit must be positive.")

        if first_stream_receipts:
            revision_clause = """
                AND candle.correction_version = 1 AND candle.source = ?
                AND candle.quality = 'closed'
            """
            source_parameters = (CandleSource.STREAM.value,)
        else:
            revision_clause = """
                AND correction_version = (
                    SELECT MAX(revision.correction_version)
                    FROM market_candles AS revision
                    WHERE revision.environment = candle.environment
                      AND revision.account_ref = candle.account_ref
                      AND revision.source_epic = candle.source_epic
                      AND revision.price_basis = candle.price_basis
                      AND revision.resolution_seconds = candle.resolution_seconds
                      AND revision.timestamp_utc = candle.timestamp_utc
                )
            """
            source_parameters = ()

        emitted = 0
        cursor: str | None = None
        while emitted < max_candles:
            limit = min(batch_size, max_candles - emitted)
            cursor_clause = "" if cursor is None else "AND candle.timestamp_utc > ?"
            parameters: tuple[object, ...] = (
                *_market_candle_scope_values(scope),
                _utc_text(starts_at_utc),
                _utc_text(ends_at_utc),
                *((cursor,) if cursor is not None else ()),
                *source_parameters,
                limit,
            )
            with self._store.connection() as connection:
                rows = connection.execute(
                    f"""
                    SELECT timestamp_utc, open_value, high_value, low_value,
                           close_value, volume_value, ingested_at_utc
                    FROM market_candles AS candle
                    WHERE environment = ? AND account_ref = ? AND source_epic = ?
                      AND price_basis = ? AND resolution_seconds = ?
                      AND candle.timestamp_utc >= ? AND candle.timestamp_utc < ?
                      {cursor_clause}
                      {revision_clause}
                    ORDER BY candle.timestamp_utc ASC
                    LIMIT ?
                    """,
                    parameters,
                ).fetchall()
            if not rows:
                return
            yield rows
            emitted += len(rows)
            cursor = str(rows[-1]["timestamp_utc"])
            if len(rows) < limit:
                return

    def scopes(
        self,
        *,
        environment: str | None = None,
        account_ref: str | None = None,
        limit: int = 500,
    ) -> tuple[MarketCandleScope, ...]:
        if limit <= 0:
            return ()
        clauses: list[str] = []
        parameters: list[object] = []
        if environment is not None:
            clauses.append("environment = ?")
            parameters.append(environment)
        if account_ref is not None:
            clauses.append("account_ref = ?")
            parameters.append(account_ref)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._store.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT environment, account_ref, source_epic, price_basis,
                       resolution_seconds, MAX(timestamp_utc) AS latest_at_utc
                FROM market_candles
                {where}
                GROUP BY environment, account_ref, source_epic, price_basis,
                         resolution_seconds
                ORDER BY latest_at_utc DESC
                LIMIT ?
                """,
                (*parameters, limit),
            ).fetchall()
        return tuple(
            MarketCandleScope(
                environment=str(row["environment"]),
                account_ref=str(row["account_ref"]),
                source_epic=str(row["source_epic"]),
                price_basis=ChartPriceBasis(str(row["price_basis"])),
                resolution_seconds=int(row["resolution_seconds"]),
            )
            for row in rows
        )


class MarketDataEventRepository:
    """Append and query attested data-quality events."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def append(self, event: MarketDataEvent) -> None:
        try:
            with self._store.connection() as connection:
                connection.execute(
                    """
                    INSERT INTO market_data_events(
                        event_id, observed_at_utc, environment, account_ref, source_epic,
                        price_basis, resolution_seconds, issue_kind, starts_at_utc,
                        ends_at_utc, reason_code, provider_state, provenance_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.event_id,
                        _utc_text(event.observed_at_utc),
                        event.environment,
                        event.account_ref,
                        event.source_epic,
                        event.price_basis.value,
                        event.resolution_seconds,
                        event.issue_kind.value,
                        _utc_text(event.starts_at_utc),
                        _utc_text(event.ends_at_utc),
                        event.reason_code,
                        event.provider_state.value if event.provider_state else None,
                        _json_tuple(event.provenance),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateResearchRecordError(event.event_id) from exc

    def list_for_scope(
        self,
        scope: MarketCandleScope,
        *,
        limit: int = 1_000,
    ) -> tuple[MarketDataEvent, ...]:
        if limit <= 0:
            return ()
        with self._store.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM market_data_events
                WHERE environment = ? AND account_ref = ? AND source_epic = ?
                  AND price_basis = ? AND resolution_seconds = ?
                ORDER BY sequence DESC LIMIT ?
                """,
                (*_market_candle_scope_values(scope), limit),
            ).fetchall()
        return tuple(_market_data_event_from_row(row) for row in reversed(rows))


class StrategyEvaluationRepository:
    """Compact append-only strategy evaluation projection."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    _INSERT = """
        INSERT INTO strategy_evaluations(
            evaluation_id, evaluated_at_utc, environment, account_ref,
            source_epic, resolution_seconds, strategy_id, strategy_version,
            config_fingerprint, status, signal_id, side, data_state,
            valid_until_utc, reason_codes_json, indicator_fingerprint,
            provenance_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """

    @staticmethod
    def _values(record: StrategyEvaluationRecord) -> tuple[Any, ...]:
        return (
            record.evaluation_id, _utc_text(record.evaluated_at_utc), record.environment,
            record.account_ref, record.source_epic, record.resolution_seconds,
            record.strategy_id, record.strategy_version, record.config_fingerprint,
            record.status.value, record.signal_id, record.side, record.data_state,
            _utc_text(record.valid_until_utc) if record.valid_until_utc else None,
            _json_tuple(record.reason_codes), record.indicator_fingerprint,
            _json_tuple(record.provenance),
        )

    def append(self, record: StrategyEvaluationRecord) -> None:
        try:
            with self._store.connection() as connection:
                connection.execute(self._INSERT, self._values(record))
        except sqlite3.IntegrityError as exc:
            raise DuplicateResearchRecordError(record.evaluation_id) from exc

    @classmethod
    def _append_new(
        cls, connection: sqlite3.Connection, records: tuple[StrategyEvaluationRecord, ...],
    ) -> None:
        if records:
            connection.executemany(
                cls._INSERT + " ON CONFLICT(evaluation_id) DO NOTHING",
                (cls._values(record) for record in records),
            )

    def latest(
        self,
        *,
        environment: str,
        account_ref: str,
        source_epic: str,
        strategy_id: str,
    ) -> StrategyEvaluationRecord | None:
        with self._store.connection() as connection:
            row = connection.execute(
                """
                SELECT * FROM strategy_evaluations
                WHERE environment = ? AND account_ref = ? AND source_epic = ?
                  AND strategy_id = ? ORDER BY sequence DESC LIMIT 1
                """,
                (environment, account_ref, source_epic, strategy_id),
            ).fetchone()
        return _strategy_evaluation_from_row(row) if row is not None else None


class TradeProposalRepository:
    """Append-only proposal and transition repository for local simulation."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def append_proposal(self, proposal: TradeProposalRecord) -> None:
        try:
            with self._store.connection() as connection:
                self._insert_proposal(connection, proposal)
        except sqlite3.IntegrityError as exc:
            raise DuplicateResearchRecordError(proposal.proposal_id) from exc

    def append_unsubmitted_proposal(
        self, proposal: TradeProposalRecord, detected: ProposalTransition,
        outcome: ProposalTransition,
    ) -> None:
        """Store the complete no-order lifecycle or preserve the exact previous write."""
        if (
            detected.proposal_id != proposal.proposal_id
            or detected.to_state is not ProposalState.DETECTED
            or detected.from_state is not None
            or detected.occurred_at_utc != proposal.created_at_utc
            or outcome.proposal_id != proposal.proposal_id
            or outcome.from_state is not ProposalState.DETECTED
            or outcome.to_state not in {ProposalState.CANCELLED, ProposalState.EXPIRED}
            or outcome.occurred_at_utc < detected.occurred_at_utc
            or any(
                item.risk_decision_id or item.order_id or item.position_id
                for item in (detected, outcome)
            )
        ):
            raise ProposalLifecycleError("Invalid unsubmitted proposal lifecycle.")
        with self._store.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            stored = connection.execute(
                "SELECT * FROM trade_proposals WHERE proposal_id = ?", (proposal.proposal_id,),
            ).fetchone()
            if stored is not None:
                history = connection.execute(
                    "SELECT * FROM proposal_transitions WHERE proposal_id = ? ORDER BY sequence",
                    (proposal.proposal_id,),
                ).fetchall()
                if (
                    _trade_proposal_from_row(stored) == proposal
                    and tuple(map(_proposal_transition_from_row, history)) == (detected, outcome)
                ):
                    return
                raise DuplicateResearchRecordError(proposal.proposal_id)
            self._insert_proposal(connection, proposal)
            self._insert_proposal_transition(connection, detected)
            self._insert_proposal_transition(connection, outcome)

    @staticmethod
    def _insert_proposal(connection: sqlite3.Connection, proposal: TradeProposalRecord) -> None:
        connection.execute(
            """
            INSERT INTO trade_proposals(
                proposal_id, created_at_utc, environment, account_ref,
                instrument_id, strategy_id, signal_id, expires_at_utc,
                provenance_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                proposal.proposal_id,
                _utc_text(proposal.created_at_utc),
                proposal.environment,
                proposal.account_ref,
                proposal.instrument_id,
                proposal.strategy_id,
                proposal.signal_id,
                _utc_text(proposal.expires_at_utc),
                _json_tuple(proposal.provenance),
            ),
        )

    def append_transition(self, transition: ProposalTransition) -> None:
        try:
            with self._store.connection() as connection:
                exists = connection.execute(
                    "SELECT 1 FROM trade_proposals WHERE proposal_id = ?",
                    (transition.proposal_id,),
                ).fetchone()
                if exists is None:
                    raise ProposalLifecycleError("Proposal does not exist.")
                last = connection.execute(
                    """
                    SELECT to_state, occurred_at_utc FROM proposal_transitions
                    WHERE proposal_id = ? ORDER BY sequence DESC LIMIT 1
                    """,
                    (transition.proposal_id,),
                ).fetchone()
                persisted_state = ProposalState(str(last["to_state"])) if last else None
                if transition.from_state is not persisted_state:
                    raise ProposalLifecycleError("Transition does not continue persisted state.")
                if last is not None and transition.occurred_at_utc < _datetime(
                    last["occurred_at_utc"]
                ):
                    raise ProposalLifecycleError("Transition time cannot move backwards.")
                validate_proposal_transition(persisted_state, transition.to_state)
                self._insert_proposal_transition(connection, transition)
        except sqlite3.IntegrityError as exc:
            raise DuplicateResearchRecordError(transition.transition_id) from exc

    @staticmethod
    def _insert_proposal_transition(
        connection: sqlite3.Connection, transition: ProposalTransition,
    ) -> None:
        connection.execute(
            """
            INSERT INTO proposal_transitions(
                transition_id, proposal_id, occurred_at_utc, from_state, to_state,
                reason_codes_json, provenance_json, risk_decision_id, order_id, position_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transition.transition_id,
                transition.proposal_id,
                _utc_text(transition.occurred_at_utc),
                transition.from_state.value if transition.from_state else None,
                transition.to_state.value,
                _json_tuple(transition.reason_codes),
                _json_tuple(transition.provenance),
                transition.risk_decision_id,
                transition.order_id,
                transition.position_id,
            ),
        )

    def proposal(self, proposal_id: str) -> TradeProposalRecord | None:
        with self._store.connection() as connection:
            row = connection.execute(
                "SELECT * FROM trade_proposals WHERE proposal_id = ?",
                (proposal_id,),
            ).fetchone()
        return _trade_proposal_from_row(row) if row is not None else None

    def transitions(self, proposal_id: str) -> tuple[ProposalTransition, ...]:
        with self._store.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM proposal_transitions WHERE proposal_id = ? ORDER BY sequence",
                (proposal_id,),
            ).fetchall()
        return tuple(_proposal_transition_from_row(row) for row in rows)

    def proposals(self, *, limit: int = 200) -> tuple[TradeProposalRecord, ...]:
        with self._store.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM trade_proposals
                ORDER BY created_at_utc DESC, proposal_id DESC LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
        return tuple(_trade_proposal_from_row(row) for row in rows)

    def scoped_journal(
        self,
        *,
        account_ref: str,
        limit: int = 200,
    ) -> ProposalJournalSnapshot:
        """Read the recent proposals and their full journal from one SQLite snapshot."""
        with self._store.connection() as connection:
            connection.execute("BEGIN")
            proposal_rows = connection.execute(
                """
                SELECT * FROM trade_proposals
                WHERE environment = 'simulation' AND account_ref = ?
                ORDER BY rtrim(created_at_utc, 'Z') DESC, sequence DESC LIMIT ?
                """,
                (account_ref, max(1, limit)),
            ).fetchall()
            if not proposal_rows:
                return ProposalJournalSnapshot((), (), ())
            proposal_ids = tuple(row["proposal_id"] for row in proposal_rows)
            placeholders = ",".join("?" for _ in proposal_ids)
            transition_rows = connection.execute(
                f"SELECT * FROM proposal_transitions WHERE proposal_id IN ({placeholders}) "
                "ORDER BY sequence",
                proposal_ids,
            ).fetchall()
            correlation_rows = connection.execute(
                f"SELECT * FROM proposal_correlations WHERE proposal_id IN ({placeholders}) "
                "ORDER BY sequence",
                proposal_ids,
            ).fetchall()
        return ProposalJournalSnapshot(
            proposals=tuple(_trade_proposal_from_row(row) for row in proposal_rows),
            transitions=tuple(_proposal_transition_from_row(row) for row in transition_rows),
            correlations=tuple(_proposal_correlation_from_row(row) for row in correlation_rows),
        )

    def append_correlation(self, record: ProposalCorrelationRecord) -> None:
        try:
            with self._store.connection() as connection:
                exists = connection.execute(
                    "SELECT 1 FROM trade_proposals WHERE proposal_id = ?",
                    (record.proposal_id,),
                ).fetchone()
                if exists is None:
                    raise ProposalLifecycleError("Proposal does not exist.")
                connection.execute(
                    """
                    INSERT INTO proposal_correlations(
                        correlation_id, proposal_id, occurred_at_utc,
                        entity_type, entity_id, provenance_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.correlation_id,
                        record.proposal_id,
                        _utc_text(record.occurred_at_utc),
                        record.entity_type.value,
                        record.entity_id,
                        _json_tuple(record.provenance),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateResearchRecordError(record.correlation_id) from exc

    def correlations(self, proposal_id: str) -> tuple[ProposalCorrelationRecord, ...]:
        with self._store.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM proposal_correlations
                WHERE proposal_id = ? ORDER BY sequence
                """,
                (proposal_id,),
            ).fetchall()
        return tuple(_proposal_correlation_from_row(row) for row in rows)


class MarketAIAnalysisRepository:
    """Persist only structured analysis/facts and source references, never excerpts."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def save(
        self,
        snapshot: MarketContextSnapshot,
        evidence: ArticleEvidenceBundle | None,
    ) -> None:
        self._store.initialize()
        analysis = snapshot.ai_analysis
        source_by_id = {
            article.signal_id: {
                "signal_id": article.signal_id,
                "headline": article.headline,
                "source": article.source,
                "source_url": article.source_url,
                "published_at_utc": _utc_text(article.published_at_utc),
                "content_origin": article.content_origin.value,
            }
            for article in evidence.articles
        } if evidence is not None else {}
        source_refs = tuple(
            source_by_id.get(source_id, {"signal_id": source_id})
            for source_id in analysis.source_signal_ids
        )
        analysis_payload = {
            "status": analysis.status.value,
            "directional_bias": analysis.directional_bias.value,
            "event_risk": analysis.event_risk.value,
            "confidence": str(analysis.confidence) if analysis.confidence is not None else None,
            "summary": analysis.summary,
            "risk_flags": analysis.risk_flags,
            "source_signal_ids": analysis.source_signal_ids,
        }
        analysis_json = json.dumps(analysis_payload, ensure_ascii=False, separators=(",", ":"))
        source_refs_json = json.dumps(source_refs, ensure_ascii=False, separators=(",", ":"))
        with self._store.connection() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO market_ai_analyses(
                    analysis_id, generated_at_utc, valid_until_utc, model_id,
                    prompt_version, market_scope, analysis_json, source_refs_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.snapshot_id,
                    _utc_text(analysis.generated_at_utc),
                    _utc_text(analysis.valid_until_utc),
                    analysis.model_id,
                    analysis.prompt_version,
                    analysis.market_scope,
                    analysis_json,
                    source_refs_json,
                ),
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO historical_market_contexts(
                    snapshot_id, instrument_id, effective_at_utc, valid_until_utc,
                    model_id, prompt_version, directional_bias, event_risk,
                    confidence_value, source_signal_ids_json, reason_codes_json,
                    provenance_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.snapshot_id,
                    snapshot.instrument_id,
                    _utc_text(snapshot.generated_at_utc),
                    _utc_text(snapshot.valid_until_utc),
                    analysis.model_id,
                    analysis.prompt_version,
                    analysis.directional_bias.value,
                    analysis.event_risk.value,
                    str(analysis.confidence) if analysis.confidence is not None else None,
                    _json_tuple(analysis.source_signal_ids),
                    _json_tuple(snapshot.reason_codes),
                    _json_tuple(snapshot.provenance),
                ),
            )
            for index, fact in enumerate(analysis.facts):
                fact_sources = tuple(
                    source_by_id.get(source_id, {"signal_id": source_id})
                    for source_id in fact.source_signal_ids
                )
                fact_material = (
                    f"{snapshot.snapshot_id}:{index}:{fact.category}:{fact.statement}"
                )
                fact_id = sha256(fact_material.encode("utf-8")).hexdigest()
                connection.execute(
                    """
                    INSERT OR IGNORE INTO market_facts(
                        fact_id, analysis_id, observed_at_utc, valid_until_utc,
                        category, statement, source_refs_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fact_id,
                        snapshot.snapshot_id,
                        _utc_text(fact.observed_at_utc),
                        _utc_text(fact.valid_until_utc),
                        fact.category,
                        fact.statement,
                        json.dumps(fact_sources, ensure_ascii=False, separators=(",", ":")),
                    ),
                )


class HistoricalMarketContextRepository:
    """Append and resolve only context that was available at replay time."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def append(self, record: HistoricalMarketContextRecord) -> None:
        try:
            with self._store.connection() as connection:
                connection.execute(
                    """
                    INSERT INTO historical_market_contexts(
                        snapshot_id, instrument_id, effective_at_utc, valid_until_utc,
                        model_id, prompt_version, directional_bias, event_risk,
                        confidence_value, source_signal_ids_json, reason_codes_json,
                        provenance_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.snapshot_id,
                        record.instrument_id,
                        _utc_text(record.effective_at_utc),
                        _utc_text(record.valid_until_utc),
                        record.model_id,
                        record.prompt_version,
                        record.directional_bias.value,
                        record.event_risk.value,
                        str(record.confidence) if record.confidence is not None else None,
                        _json_tuple(record.source_signal_ids),
                        _json_tuple(record.reason_codes),
                        _json_tuple(record.provenance),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateResearchRecordError(record.snapshot_id) from exc

    def get(self, snapshot_id: str) -> HistoricalMarketContextRecord | None:
        if not snapshot_id.strip():
            raise ValueError("Historical context snapshot identity is required")
        with self._store.connection() as connection:
            row = connection.execute(
                "SELECT * FROM historical_market_contexts WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
        return _historical_context_from_row(row) if row is not None else None

    def latest_as_of(
        self,
        *,
        instrument_id: str,
        as_of_utc: datetime,
    ) -> HistoricalMarketContextRecord | None:
        _require_utc(as_of_utc, "Historical context query time")
        with self._store.connection() as connection:
            row = connection.execute(
                """
                SELECT * FROM historical_market_contexts
                WHERE instrument_id = ?
                  AND effective_at_utc <= ?
                  AND valid_until_utc > ?
                ORDER BY effective_at_utc DESC, sequence DESC
                LIMIT 1
                """,
                (instrument_id, _utc_text(as_of_utc), _utc_text(as_of_utc)),
            ).fetchone()
        return _historical_context_from_row(row) if row is not None else None


class ResearchExperimentRepository:
    """Immutable experiment definitions and partitioned replay results."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def append_experiment(self, record: ResearchExperimentRecord) -> None:
        try:
            with self._store.connection() as connection:
                connection.execute(
                    """
                    INSERT INTO research_experiments(
                        experiment_id, created_at_utc, dataset_id, dataset_version,
                        dataset_sha256, strategy_id, strategy_version, code_revision,
                        replay_mode, parameters_json, execution_assumptions_json,
                        provenance_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.experiment_id,
                        _utc_text(record.created_at_utc),
                        record.dataset_id,
                        record.dataset_version,
                        record.dataset_sha256,
                        record.strategy_id,
                        record.strategy_version,
                        record.code_revision,
                        record.replay_mode.value,
                        record.parameters_json,
                        record.execution_assumptions_json,
                        _json_tuple(record.provenance),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateResearchRecordError(record.experiment_id) from exc

    def append_result(self, record: ResearchResultRecord) -> None:
        try:
            with self._store.connection() as connection:
                connection.execute(
                    """
                    INSERT INTO research_results(
                        result_id, experiment_id, recorded_at_utc, partition_label,
                        candidate_status, trade_count, net_pnl_value,
                        expectancy_r_value, profit_factor_value, max_drawdown_value,
                        average_mfe_value, average_mae_value, uncertainty_codes_json,
                        metrics_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.result_id,
                        record.experiment_id,
                        _utc_text(record.recorded_at_utc),
                        record.partition_label,
                        record.candidate_status.value,
                        record.trade_count,
                        str(record.net_pnl),
                        str(record.expectancy_r),
                        str(record.profit_factor) if record.profit_factor is not None else None,
                        str(record.max_drawdown),
                        str(record.average_mfe) if record.average_mfe is not None else None,
                        str(record.average_mae) if record.average_mae is not None else None,
                        _json_tuple(record.uncertainty_codes),
                        record.metrics_json,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateResearchRecordError(record.result_id) from exc

    def results(self, experiment_id: str) -> tuple[ResearchResultRecord, ...]:
        with self._store.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM research_results
                WHERE experiment_id = ? ORDER BY sequence
                """,
                (experiment_id,),
            ).fetchall()
        return tuple(_research_result_from_row(row) for row in rows)

    def experiments(self, *, limit: int = 200) -> tuple[ResearchExperimentRecord, ...]:
        if limit <= 0:
            return ()
        with self._store.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM research_experiments
                ORDER BY created_at_utc DESC, experiment_id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return tuple(_research_experiment_from_row(row) for row in rows)


@dataclass(frozen=True)
class PaperSessionSnapshotRecord:
    snapshot_id: str
    session_id: str
    saved_at_utc: datetime
    payload: dict[str, Any]
    payload_sha256: str


class PaperSessionSnapshotRepository:
    FORMAT_VERSION = 1

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def save(
        self,
        *,
        snapshot_id: str,
        session_id: str,
        saved_at_utc: datetime,
        payload: dict[str, Any],
    ) -> PaperSessionSnapshotRecord:
        if not snapshot_id.strip() or not session_id.strip():
            raise ValueError("Paper snapshot and session identifiers are required.")
        if saved_at_utc.tzinfo is None or saved_at_utc.utcoffset().total_seconds() != 0:
            raise ValueError("Paper snapshot timestamp must use UTC.")
        _reject_secret_keys(payload)
        try:
            payload_json = json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("Paper snapshot payload must be valid JSON data.") from exc
        digest = sha256(payload_json.encode("utf-8")).hexdigest()
        with self._store.connection() as connection:
            connection.execute(
                """
                INSERT INTO paper_session_snapshots(
                    snapshot_id, session_id, saved_at_utc, format_version,
                    payload_json, payload_sha256
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    session_id,
                    saved_at_utc.isoformat().replace("+00:00", "Z"),
                    self.FORMAT_VERSION,
                    payload_json,
                    digest,
                ),
            )
        return PaperSessionSnapshotRecord(
            snapshot_id=snapshot_id,
            session_id=session_id,
            saved_at_utc=saved_at_utc,
            payload=payload,
            payload_sha256=digest,
        )

    def latest(self) -> PaperSessionSnapshotRecord | None:
        with self._store.connection() as connection:
            row = connection.execute(
                """
                SELECT snapshot_id, session_id, saved_at_utc, format_version,
                       payload_json, payload_sha256
                FROM paper_session_snapshots
                ORDER BY sequence DESC
                LIMIT 1
                """
            ).fetchone()
        if row is None:
            return None
        if int(row["format_version"]) != self.FORMAT_VERSION:
            raise CorruptPaperSnapshotError("Unsupported Paper snapshot format version.")
        payload_json = str(row["payload_json"])
        expected_digest = str(row["payload_sha256"])
        actual_digest = sha256(payload_json.encode("utf-8")).hexdigest()
        if actual_digest != expected_digest:
            raise CorruptPaperSnapshotError("Paper snapshot checksum mismatch.")
        try:
            payload = json.loads(payload_json)
        except (TypeError, ValueError) as exc:
            raise CorruptPaperSnapshotError("Paper snapshot JSON is invalid.") from exc
        if not isinstance(payload, dict):
            raise CorruptPaperSnapshotError("Paper snapshot payload must be an object.")
        _reject_secret_keys(payload)
        saved_at_utc = datetime.fromisoformat(str(row["saved_at_utc"]).replace("Z", "+00:00"))
        if saved_at_utc.utcoffset() is None or saved_at_utc.utcoffset().total_seconds() != 0:
            raise CorruptPaperSnapshotError("Paper snapshot timestamp is not UTC.")
        return PaperSessionSnapshotRecord(
            snapshot_id=str(row["snapshot_id"]),
            session_id=str(row["session_id"]),
            saved_at_utc=saved_at_utc,
            payload=payload,
            payload_sha256=expected_digest,
        )


@dataclass(frozen=True)
class _AvailabilityCursor:
    """Last committed journal prefix observed for a single account and database."""

    identity: tuple[int, int, int | None]
    account_ref: str
    event_types: tuple[str, ...]
    sequence: int
    event_id: str | None
    latest: Mapping[str, JournalEvent]


class JournalEventRepository:
    _INSERT = """
        INSERT INTO journal_events(
            event_id, timestamp_utc, event_type, correlation_id,
            account_ref, instrument_id, payload_json, pnl_amount,
            pnl_currency, pnl_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store
        self._availability: _AvailabilityCursor | None = None

    def _read_availability(
        self, connection: sqlite3.Connection, account_ref: str, event_types: tuple[str, ...],
        previous: _AvailabilityCursor | None,
    ) -> _AvailabilityCursor:
        stat = self._store.path.stat()
        identity = stat.st_dev, stat.st_ino, getattr(stat, "st_birthtime_ns", None)
        head = connection.execute(
            "SELECT sequence, event_id FROM journal_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        sequence, event_id = (head["sequence"], head["event_id"]) if head else (0, None)
        # Replacing a database or restoring an earlier snapshot must invalidate the cache.
        if previous is not None and (
            previous.identity != identity or previous.account_ref != account_ref
            or previous.event_types != event_types or previous.sequence > sequence
            or previous.sequence and connection.execute(
                "SELECT 1 FROM journal_events WHERE sequence = ? AND event_id = ?",
                (previous.sequence, previous.event_id),
            ).fetchone() is None
        ):
            previous = None
        if previous is not None and previous.sequence == sequence:
            return previous
        latest = dict(previous.latest) if previous is not None else {}
        after = previous.sequence if previous is not None else 0
        if sequence:
            placeholders = ",".join("?" for _ in event_types)
            rows = connection.execute(
                f"""
                SELECT event.* FROM journal_events AS event
                JOIN (
                    SELECT MAX(sequence) AS last_seen FROM journal_events
                    WHERE sequence > ? AND sequence <= ? AND account_ref = ?
                      AND event_type IN ({placeholders}) AND instrument_id IS NOT NULL
                    GROUP BY instrument_id
                ) AS scope ON event.sequence = scope.last_seen
                """,
                (after, sequence, account_ref, *event_types),
            )
            latest.update((row["instrument_id"], _event_from_row(row)) for row in rows)
        return _AvailabilityCursor(identity, account_ref, event_types, sequence, event_id, latest)

    def append_technical_batch(
        self, *, account_ref: str, availability_types: tuple[str, ...],
        signals: tuple[JournalEvent, ...], evaluations: tuple[StrategyEvaluationRecord, ...],
        transitions: Callable[[Mapping[str, JournalEvent]], tuple[tuple[JournalEvent, ...], int]],
    ) -> tuple[int, int]:
        """Decide transitions against committed evidence and persist one atomic Scanner batch."""
        with self._store.connection() as connection:
            # Read the initial backlog without a writer lock. Recheck the tail under
            # the lock so concurrent recorders cannot both log the same transition.
            cursor = self._read_availability(
                connection, account_ref, availability_types, self._availability,
            )
            connection.execute("BEGIN IMMEDIATE")
            cursor = self._read_availability(connection, account_ref, availability_types, cursor)
            changes, skipped = transitions(cursor.latest)
            events = signals + changes
            if any(row.account_ref != account_ref for row in (*events, *evaluations)):
                raise ValueError("Mixed accounts in a technical research batch.")
            ids = tuple(event.event_id for event in events)
            existing = self._existing_event_ids(connection, ids)
            pending = tuple(event for event in events if event.event_id not in existing)
            if len({event.event_id for event in pending}) != len(pending):
                raise DuplicateJournalEventError("Journal batch contains duplicate event IDs.")
            if pending:
                connection.executemany(self._INSERT, map(_journal_event_values, pending))
            StrategyEvaluationRepository._append_new(connection, evaluations)
        # Only cache the verified prefix. The next read includes our own writes
        # and anything a different recorder appended before or after this commit.
        self._availability = cursor
        return len(pending), skipped + len(events) - len(pending)

    def append(self, event: JournalEvent) -> None:
        values = _journal_event_values(event)
        try:
            with self._store.connection() as connection:
                connection.execute(
                    self._INSERT, values,
                )
        except sqlite3.IntegrityError as exc:
            if "event_id" in str(exc).lower() or "unique" in str(exc).lower():
                raise DuplicateJournalEventError(
                    f"Journal event {event.event_id!r} already exists."
                ) from exc
            raise

    def append_many(self, events: tuple[JournalEvent, ...]) -> None:
        """Append a validated batch atomically without weakening event immutability."""

        if not events:
            return
        event_ids = tuple(event.event_id for event in events)
        if len(set(event_ids)) != len(event_ids):
            raise DuplicateJournalEventError("Journal batch contains duplicate event IDs.")
        rows = tuple(_journal_event_values(event) for event in events)
        try:
            with self._store.connection() as connection:
                connection.executemany(
                    self._INSERT, rows,
                )
        except sqlite3.IntegrityError as exc:
            if "event_id" in str(exc).lower() or "unique" in str(exc).lower():
                raise DuplicateJournalEventError(
                    "One or more immutable journal events already exist."
                ) from exc
            raise

    def unreleased_reservations(
        self, *, account_ref: str, instrument_id: str, event_type: str,
        starts_at_utc: datetime, proposals: tuple[JournalEvent, ...] = (),
        approve: Callable[[tuple[JournalEvent, ...]], bool] | None = None,
    ) -> tuple[JournalEvent, ...]:
        """Read a quota ledger and optionally append a group in the same writer transaction.

        An immutable ":released" counterpart cancels only its own unused slot. The callback
        is a pure policy check. No network operation runs while holding the SQLite lock.
        """
        _require_utc(starts_at_utc, "Ledger window")
        if proposals and (approve is None or any(
            (event.account_ref, event.instrument_id, event.event_type)
            != (account_ref, instrument_id, event_type) for event in proposals
        )):
            raise ValueError("Invalid reservation scope")
        with self._store.connection() as connection:
            if proposals:
                connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """
                SELECT grant.* FROM journal_events AS grant
                WHERE grant.account_ref = ? AND grant.instrument_id = ?
                  AND grant.event_type = ? AND grant.timestamp_utc >= ?
                  AND NOT EXISTS (
                      SELECT 1 FROM journal_events AS reversal
                      WHERE reversal.event_id = grant.event_id || ':released'
                        AND reversal.event_type = grant.event_type || '_released'
                        AND reversal.account_ref = grant.account_ref
                        AND reversal.instrument_id = grant.instrument_id
                        AND reversal.correlation_id = grant.correlation_id
                  )
                """,
                (account_ref, instrument_id, event_type,
                 starts_at_utc.isoformat(timespec="microseconds").replace("+00:00", "Z")),
            ).fetchall()
            active = tuple(_event_from_row(row) for row in rows)
            if proposals and approve is not None and approve(active):
                connection.executemany(
                    """
                    INSERT INTO journal_events(
                        event_id, timestamp_utc, event_type, correlation_id,
                        account_ref, instrument_id, payload_json, pnl_amount,
                        pnl_currency, pnl_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    tuple(_journal_event_values(event) for event in proposals),
                )
        return active

    def existing_event_ids(self, event_ids: tuple[str, ...]) -> frozenset[str]:
        """Return immutable event IDs already present, using bound parameters only."""

        if not event_ids:
            return frozenset()
        with self._store.connection() as connection:
            return self._existing_event_ids(connection, event_ids)

    @staticmethod
    def _existing_event_ids(
        connection: sqlite3.Connection, event_ids: tuple[str, ...],
    ) -> frozenset[str]:
        unique_ids = tuple(dict.fromkeys(event_id for event_id in event_ids if event_id))
        if not unique_ids:
            return frozenset()
        placeholders = ",".join("?" for _event_id in unique_ids)
        rows = connection.execute(
            f"SELECT event_id FROM journal_events WHERE event_id IN ({placeholders})",
            unique_ids,
        )
        return frozenset(str(row["event_id"]) for row in rows)

    def pending_manual_demo_event(self, account_ref: str) -> JournalEvent | None:
        return self.pending_manual_ig_event(account_ref, environment="demo")

    def pending_manual_ig_event(
        self, account_ref: str, *, environment: str
    ) -> JournalEvent | None:
        prefix, id_prefix = _manual_ig_journal_scope(environment)
        with self._store.connection() as connection:
            row = self._pending_manual_ig_row(connection, account_ref, prefix, id_prefix)
        return _event_from_row(row) if row is not None else None

    def manual_demo_opening_account_allowed(self, account_ref: str) -> bool:
        return self.manual_ig_opening_account_allowed(account_ref, environment="demo")

    def manual_ig_opening_account_allowed(self, account_ref: str, *, environment: str) -> bool:
        """Bind exposure-increasing operations to the pilot account within one environment."""

        prefix, id_prefix = _manual_ig_journal_scope(environment)
        with self._store.connection() as connection:
            return self._manual_ig_opening_account_allowed(
                connection, account_ref, prefix, id_prefix
            )

    def reserve_manual_demo_event(self, event: JournalEvent) -> bool:
        return self.reserve_manual_ig_event(event, environment="demo")

    def reserve_manual_ig_event(self, event: JournalEvent, *, environment: str) -> bool:
        """Record one in-flight mutation before contacting IG, even across processes."""

        prefix, id_prefix = _manual_ig_journal_scope(environment)
        if event.event_type != f"{prefix}_started" or (
            id_prefix and event.event_id != f"{id_prefix}{event.correlation_id}:started"
        ):
            raise ValueError("a manual IG reservation requires a start event in its environment")
        with self._store.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if self._pending_manual_ig_row(connection, event.account_ref, prefix, id_prefix):
                return False
            if (
                event.payload.get("action") in ("open", "pending_create", "pending_edit")
                and not self._manual_ig_opening_account_allowed(
                    connection, event.account_ref, prefix, id_prefix
                )
            ):
                return False
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO journal_events(
                    event_id, timestamp_utc, event_type, correlation_id,
                    account_ref, instrument_id, payload_json, pnl_amount,
                    pnl_currency, pnl_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _journal_event_values(event),
            )
            return cursor.rowcount == 1

    @staticmethod
    def _manual_ig_opening_account_allowed(
        connection: sqlite3.Connection, account_ref: str, prefix: str, id_prefix: str
    ) -> bool:
        return connection.execute(
            """
            SELECT 1 FROM journal_events AS started
            WHERE started.event_type = ? || '_started' AND started.account_ref <> ?
              AND json_extract(started.payload_json, '$.action')
                  IN ('open', 'pending_create', 'pending_edit')
              AND NOT EXISTS (
                SELECT 1 FROM journal_events AS terminal
                WHERE terminal.event_id = ? || started.correlation_id || ':terminal'
                  AND terminal.account_ref = started.account_ref
                  AND terminal.event_type IN (? || '_cancelled', ? || '_rejected')
              )
            LIMIT 1
            """,
            (prefix, account_ref, id_prefix, prefix, prefix),
        ).fetchone() is None

    @staticmethod
    def _pending_manual_ig_row(
        connection: sqlite3.Connection, account_ref: str, prefix: str, id_prefix: str
    ) -> sqlite3.Row | None:
        return connection.execute(
            """
            SELECT started.* FROM journal_events AS started
            WHERE started.account_ref = ? AND started.event_type = ? || '_started'
              AND NOT EXISTS (
                SELECT 1 FROM journal_events AS terminal
                WHERE terminal.event_id = ? || started.correlation_id || ':terminal'
                  AND terminal.account_ref = started.account_ref
                  AND terminal.event_type IN (
                    ? || '_cancelled', ? || '_rejected', ? || '_confirmed'
                  )
              )
            ORDER BY started.sequence
            LIMIT 1
            """,
            (account_ref, prefix, id_prefix, prefix, prefix, prefix),
        ).fetchone()

    def list_events(self) -> tuple[JournalEvent, ...]:
        with self._store.connection() as connection:
            rows = connection.execute(
                """
                SELECT event_id, timestamp_utc, event_type, correlation_id,
                       account_ref, instrument_id, payload_json, pnl_amount,
                       pnl_currency, pnl_status
                FROM journal_events
                ORDER BY sequence
                """
            ).fetchall()
        return tuple(_event_from_row(row) for row in rows)

    def recent_scanner_draft_observations(
        self, *, account_ref: str, limit: int,
    ) -> tuple[JournalEvent, ...]:
        """Return the latest view per draft while its terminal outcome is absent."""
        if limit <= 0:
            return ()
        with self._store.connection() as connection:
            rows = connection.execute(
                """
                WITH latest AS (
                    SELECT MAX(sequence) AS sequence
                    FROM journal_events
                    WHERE account_ref = ? AND event_type = ?
                    GROUP BY correlation_id
                )
                SELECT observed.*
                FROM journal_events AS observed
                JOIN latest ON latest.sequence = observed.sequence
                WHERE observed.correlation_id NOT IN (
                    SELECT proposal.proposal_id
                    FROM trade_proposals AS proposal
                    WHERE proposal.account_ref = ?
                    UNION ALL
                    SELECT substr(evidence.value, length(?) + 1)
                    FROM trade_proposals AS proposal,
                         json_each(proposal.provenance_json) AS evidence
                    WHERE proposal.account_ref = ? AND instr(evidence.value, ?) = 1
                )
                ORDER BY observed.sequence DESC
                LIMIT ?
                """,
                (
                    account_ref, SCANNER_DRAFT_OBSERVED, account_ref, DRAFT_PROVENANCE_PREFIX,
                    account_ref, DRAFT_PROVENANCE_PREFIX, limit,
                ),
            ).fetchall()
        return tuple(_event_from_row(row) for row in rows)

    def latest_account_events(
        self, account_ref: str, event_type: str, *, limit: int,
    ) -> tuple[JournalEvent, ...]:
        if limit <= 0:
            return ()
        with self._store.connection() as connection:
            rows = connection.execute(
                """
                SELECT event.* FROM journal_events AS event
                JOIN (
                    SELECT MAX(sequence) AS latest FROM journal_events
                    WHERE account_ref = ? AND event_type = ?
                    GROUP BY correlation_id
                ) AS scope ON event.sequence = scope.latest
                ORDER BY event.sequence DESC LIMIT ?
                """,
                (account_ref, event_type, limit),
            ).fetchall()
        return tuple(_event_from_row(row) for row in rows)

    def event(self, account_ref: str, event_id: str) -> JournalEvent | None:
        with self._store.connection() as connection:
            row = connection.execute(
                "SELECT * FROM journal_events WHERE account_ref = ? AND event_id = ?",
                (account_ref, event_id),
            ).fetchone()
        return _event_from_row(row) if row is not None else None

    def has_confirmed_demo_scanner_open(self) -> bool:
        with self._store.connection() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM journal_events AS started
                JOIN journal_events AS result
                  ON result.event_id = started.correlation_id || ':terminal'
                  AND result.account_ref = started.account_ref
                WHERE started.event_type = 'ig_demo_started'
                  AND json_extract(started.payload_json, '$.origin') = 'scanner_workspace'
                  AND result.event_type = 'ig_demo_confirmed'
                LIMIT 1
                """
            ).fetchone()
        return row is not None

    def recent_events_for_instrument(
        self,
        *,
        account_ref: str,
        instrument_id: str,
        event_types: tuple[str, ...],
        limit: int = 50,
    ) -> tuple[JournalEvent, ...]:
        """Return a bounded newest-first history for one pseudonymized market scope."""

        if not event_types or limit <= 0:
            return ()
        placeholders = ",".join("?" for _event_type in event_types)
        parameters = (account_ref, instrument_id, *event_types, limit)
        with self._store.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT event_id, timestamp_utc, event_type, correlation_id,
                       account_ref, instrument_id, payload_json, pnl_amount,
                       pnl_currency, pnl_status
                FROM journal_events
                WHERE account_ref = ?
                  AND instrument_id = ?
                  AND event_type IN ({placeholders})
                ORDER BY sequence DESC
                LIMIT ?
                """,
                parameters,
            ).fetchall()
        return tuple(_event_from_row(row) for row in rows)


    def events_for_instruments_between(
        self,
        *,
        account_ref: str,
        instrument_ids: tuple[str, ...],
        event_type: str,
        starts_at_utc: datetime,
        ends_at_utc: datetime,
        limit: int,
    ) -> tuple[JournalEvent, ...]:
        """Read a bounded inclusive UTC interval from an explicit journal scope."""

        _require_utc(starts_at_utc, "Journal range start")
        _require_utc(ends_at_utc, "Journal range end")
        if ends_at_utc < starts_at_utc or limit <= 0:
            raise ValueError("Invalid journal time range or limit.")
        if not instrument_ids:
            return ()
        placeholders = ",".join("?" for _instrument_id in instrument_ids)
        start = starts_at_utc.isoformat(timespec="microseconds").replace("+00:00", "Z")
        end = ends_at_utc.isoformat(timespec="microseconds").replace("+00:00", "Z")
        with self._store.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT event_id, timestamp_utc, event_type, correlation_id,
                       account_ref, instrument_id, payload_json, pnl_amount,
                       pnl_currency, pnl_status
                FROM journal_events
                WHERE account_ref = ?
                  AND instrument_id IN ({placeholders})
                  AND event_type = ?
                  AND (CASE length(timestamp_utc)
                       WHEN 20 THEN substr(timestamp_utc, 1, 19) || '.000000Z'
                       ELSE timestamp_utc END) BETWEEN ? AND ?
                ORDER BY sequence
                LIMIT ?
                """,
                (account_ref, *instrument_ids, event_type, start, end, limit),
            ).fetchall()
        return tuple(_event_from_row(row) for row in rows)


def _manual_ig_journal_scope(environment: str) -> tuple[str, str]:
    if environment == "demo":
        return "ig_demo", ""
    if environment == "live":
        return "ig_live", "live:"
    raise ValueError("unsupported manual IG journal environment")


def _event_from_row(row: sqlite3.Row) -> JournalEvent:
    timestamp = datetime.fromisoformat(str(row["timestamp_utc"]).replace("Z", "+00:00"))
    amount = row["pnl_amount"]
    return JournalEvent(
        event_id=str(row["event_id"]),
        timestamp_utc=timestamp,
        event_type=str(row["event_type"]),
        correlation_id=str(row["correlation_id"]),
        account_ref=str(row["account_ref"]),
        instrument_id=str(row["instrument_id"]) if row["instrument_id"] is not None else None,
        payload=json.loads(str(row["payload_json"])),
        pnl_amount=Decimal(str(amount)) if amount is not None else None,
        pnl_currency=(str(row["pnl_currency"]) if row["pnl_currency"] is not None else None),
        pnl_status=PnlStatus(str(row["pnl_status"])),
    )


def _journal_event_values(event: JournalEvent) -> tuple[Any, ...]:
    _reject_secret_keys(event.payload)
    try:
        payload_json = json.dumps(
            event.payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("Journal payload must be valid JSON data.") from exc
    return (
        event.event_id,
        event.timestamp_text(),
        event.event_type,
        event.correlation_id,
        event.account_ref,
        event.instrument_id,
        payload_json,
        str(event.pnl_amount) if event.pnl_amount is not None else None,
        event.pnl_currency,
        event.pnl_status.value,
    )


def _utc_text(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset().total_seconds() != 0:
        raise ValueError("Persisted AI timestamps must use UTC.")
    return value.isoformat().replace("+00:00", "Z")


def _require_utc(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError(f"{label} must use UTC.")


def _market_candle_scope_values(scope: MarketCandleScope) -> tuple[Any, ...]:
    return (
        scope.environment,
        scope.account_ref,
        scope.source_epic,
        scope.price_basis.value,
        scope.resolution_seconds,
    )


def _market_candle_values(candle: Candle) -> tuple[str, str, str, str, str | None]:
    return (
        str(candle.open),
        str(candle.high),
        str(candle.low),
        str(candle.close),
        str(candle.volume) if candle.volume is not None else None,
    )


def _market_candle_from_row(row: sqlite3.Row) -> Candle:
    return Candle(
        timestamp=_datetime(row["timestamp_utc"]),
        open=Decimal(str(row["open_value"])),
        high=Decimal(str(row["high_value"])),
        low=Decimal(str(row["low_value"])),
        close=Decimal(str(row["close_value"])),
        volume=(Decimal(str(row["volume_value"])) if row["volume_value"] is not None else None),
    )


def _json_tuple(values: tuple[str, ...]) -> str:
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"))


def _datetime(value: object) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _market_data_event_from_row(row: sqlite3.Row) -> MarketDataEvent:
    state = row["provider_state"]
    return MarketDataEvent(
        event_id=str(row["event_id"]),
        observed_at_utc=_datetime(row["observed_at_utc"]),
        environment=str(row["environment"]),
        account_ref=str(row["account_ref"]),
        source_epic=str(row["source_epic"]),
        price_basis=ChartPriceBasis(str(row["price_basis"])),
        resolution_seconds=int(row["resolution_seconds"]),
        issue_kind=MarketDataIssueKind(str(row["issue_kind"])),
        starts_at_utc=_datetime(row["starts_at_utc"]),
        ends_at_utc=_datetime(row["ends_at_utc"]),
        reason_code=str(row["reason_code"]),
        provider_state=ProviderHealthState(str(state)) if state is not None else None,
        provenance=tuple(json.loads(str(row["provenance_json"]))),
    )


def _strategy_evaluation_from_row(row: sqlite3.Row) -> StrategyEvaluationRecord:
    valid_until = row["valid_until_utc"]
    return StrategyEvaluationRecord(
        evaluation_id=str(row["evaluation_id"]),
        evaluated_at_utc=_datetime(row["evaluated_at_utc"]),
        environment=str(row["environment"]),
        account_ref=str(row["account_ref"]),
        source_epic=str(row["source_epic"]),
        resolution_seconds=int(row["resolution_seconds"]),
        strategy_id=str(row["strategy_id"]),
        strategy_version=str(row["strategy_version"]),
        config_fingerprint=str(row["config_fingerprint"]),
        status=StrategyEvaluationStatus(str(row["status"])),
        signal_id=str(row["signal_id"]) if row["signal_id"] is not None else None,
        side=str(row["side"]) if row["side"] is not None else None,
        data_state=str(row["data_state"]),
        valid_until_utc=_datetime(valid_until) if valid_until is not None else None,
        reason_codes=tuple(json.loads(str(row["reason_codes_json"]))),
        indicator_fingerprint=str(row["indicator_fingerprint"]),
        provenance=tuple(json.loads(str(row["provenance_json"]))),
    )


def _proposal_transition_from_row(row: sqlite3.Row) -> ProposalTransition:
    from_state = row["from_state"]
    return ProposalTransition(
        transition_id=str(row["transition_id"]),
        proposal_id=str(row["proposal_id"]),
        occurred_at_utc=_datetime(row["occurred_at_utc"]),
        from_state=ProposalState(str(from_state)) if from_state is not None else None,
        to_state=ProposalState(str(row["to_state"])),
        reason_codes=tuple(json.loads(str(row["reason_codes_json"]))),
        provenance=tuple(json.loads(str(row["provenance_json"]))),
        risk_decision_id=(
            str(row["risk_decision_id"]) if row["risk_decision_id"] is not None else None
        ),
        order_id=str(row["order_id"]) if row["order_id"] is not None else None,
        position_id=str(row["position_id"]) if row["position_id"] is not None else None,
    )


def _trade_proposal_from_row(row: sqlite3.Row) -> TradeProposalRecord:
    return TradeProposalRecord(
        proposal_id=str(row["proposal_id"]),
        created_at_utc=_datetime(row["created_at_utc"]),
        environment=str(row["environment"]),
        account_ref=str(row["account_ref"]),
        instrument_id=str(row["instrument_id"]),
        strategy_id=str(row["strategy_id"]),
        signal_id=str(row["signal_id"]),
        expires_at_utc=_datetime(row["expires_at_utc"]),
        provenance=tuple(json.loads(str(row["provenance_json"]))),
    )


def _proposal_correlation_from_row(row: sqlite3.Row) -> ProposalCorrelationRecord:
    return ProposalCorrelationRecord(
        correlation_id=str(row["correlation_id"]),
        proposal_id=str(row["proposal_id"]),
        occurred_at_utc=_datetime(row["occurred_at_utc"]),
        entity_type=ProposalCorrelationType(str(row["entity_type"])),
        entity_id=str(row["entity_id"]),
        provenance=tuple(json.loads(str(row["provenance_json"]))),
    )


def _historical_context_from_row(row: sqlite3.Row) -> HistoricalMarketContextRecord:
    confidence = row["confidence_value"]
    return HistoricalMarketContextRecord(
        snapshot_id=str(row["snapshot_id"]),
        instrument_id=str(row["instrument_id"]),
        effective_at_utc=_datetime(row["effective_at_utc"]),
        valid_until_utc=_datetime(row["valid_until_utc"]),
        model_id=str(row["model_id"]),
        prompt_version=str(row["prompt_version"]),
        directional_bias=DirectionalBias(str(row["directional_bias"])),
        event_risk=EventRisk(str(row["event_risk"])),
        confidence=Decimal(str(confidence)) if confidence is not None else None,
        source_signal_ids=tuple(json.loads(str(row["source_signal_ids_json"]))),
        reason_codes=tuple(json.loads(str(row["reason_codes_json"]))),
        provenance=tuple(json.loads(str(row["provenance_json"]))),
    )


def _research_result_from_row(row: sqlite3.Row) -> ResearchResultRecord:
    profit_factor = row["profit_factor_value"]
    average_mfe = row["average_mfe_value"]
    average_mae = row["average_mae_value"]
    return ResearchResultRecord(
        result_id=str(row["result_id"]),
        experiment_id=str(row["experiment_id"]),
        recorded_at_utc=_datetime(row["recorded_at_utc"]),
        partition_label=str(row["partition_label"]),
        candidate_status=ResearchCandidateStatus(str(row["candidate_status"])),
        trade_count=int(row["trade_count"]),
        net_pnl=Decimal(str(row["net_pnl_value"])),
        expectancy_r=Decimal(str(row["expectancy_r_value"])),
        profit_factor=Decimal(str(profit_factor)) if profit_factor is not None else None,
        max_drawdown=Decimal(str(row["max_drawdown_value"])),
        average_mfe=Decimal(str(average_mfe)) if average_mfe is not None else None,
        average_mae=Decimal(str(average_mae)) if average_mae is not None else None,
        uncertainty_codes=tuple(json.loads(str(row["uncertainty_codes_json"]))),
        metrics_json=str(row["metrics_json"]),
    )


def _research_experiment_from_row(row: sqlite3.Row) -> ResearchExperimentRecord:
    return ResearchExperimentRecord(
        experiment_id=str(row["experiment_id"]),
        created_at_utc=_datetime(row["created_at_utc"]),
        dataset_id=str(row["dataset_id"]),
        dataset_version=str(row["dataset_version"]),
        dataset_sha256=str(row["dataset_sha256"]),
        strategy_id=str(row["strategy_id"]),
        strategy_version=str(row["strategy_version"]),
        code_revision=str(row["code_revision"]),
        replay_mode=ReplayMode(str(row["replay_mode"])),
        parameters_json=str(row["parameters_json"]),
        execution_assumptions_json=str(row["execution_assumptions_json"]),
        provenance=tuple(json.loads(str(row["provenance_json"]))),
    )


def _reject_secret_keys(value: Any, path: str = "payload") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            if is_secret_key(key_text):
                raise UnsafeJournalPayloadError(
                    f"Journal payload contains forbidden secret field at {path}.{key_text}."
                )
            _reject_secret_keys(child, f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _reject_secret_keys(child, f"{path}[{index}]")
