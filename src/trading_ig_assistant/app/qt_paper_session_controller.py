"""Qt boundary for explicit, local-only Paper session persistence."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from PyQt5 import QtCore

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.dashboard_projection import (
    build_paper_dashboard_projection,
    merge_account_metrics_into_dashboard,
)
from trading_ig_assistant.app.projections.health import HealthServiceVM
from trading_ig_assistant.app.projections.optimization_projection import (
    build_optimization_review,
)
from trading_ig_assistant.app.projections.paper_history_projection import (
    build_paper_history_projection,
)
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.adapter_contracts import ExecutionStatus
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS, Quote
from trading_ig_assistant.domain.positions import PaperPosition, PaperPositionStatus
from trading_ig_assistant.domain.proposal_close_audit import close_audit_provenance
from trading_ig_assistant.domain.proposal_lifecycle import (
    SCANNER_PROPOSAL_ORIGIN,
    UNSUBMITTED_SCANNER_PROPOSAL,
    ProposalCorrelationType,
    ProposalState,
    TradeProposalRecord,
    proposal_scope_ref,
)
from trading_ig_assistant.domain.proposal_risk_audit import risk_audit_provenance
from trading_ig_assistant.domain.proposal_scanner_audit import (
    UnsubmittedScannerDraft,
    scanner_draft_provenance,
    scanner_review_audit_provenance,
)
from trading_ig_assistant.persistence.paper_session_codec import (
    decode_paper_session_state,
    encode_paper_session_state,
)
from trading_ig_assistant.persistence.repositories import (
    CorruptPaperSnapshotError,
    PaperSessionSnapshotRepository,
    TradeProposalRepository,
)
from trading_ig_assistant.persistence.sqlite_store import (
    MigrationError,
    SQLiteStore,
    UnsupportedSchemaError,
)
from trading_ig_assistant.services.paper_session import (
    PaperOrderRecord,
    PaperSessionService,
    PaperTicketSubmission,
)
from trading_ig_assistant.services.proposal_lifecycle_service import (
    ProposalLifecycleService,
)

LOGGER = logging.getLogger(__name__)

_PERSISTENCE_ERRORS = (
    CorruptPaperSnapshotError,
    MigrationError,
    OSError,
    RuntimeError,
    sqlite3.DatabaseError,
    UnsupportedSchemaError,
    ValueError,
)


class PaperSessionController(QtCore.QObject):
    """Own one local Paper session without exposing any IG execution command."""

    message = QtCore.pyqtSignal(str)
    error = QtCore.pyqtSignal(str)
    restore_confirmation_required = QtCore.pyqtSignal()
    close_confirmation_required = QtCore.pyqtSignal(str)
    submission_completed = QtCore.pyqtSignal(object)
    scanner_draft_archived = QtCore.pyqtSignal(str, str)
    lifecycle_changed = QtCore.pyqtSignal()
    state_changed = QtCore.pyqtSignal(bool)

    def __init__(
        self,
        *,
        runtime: TradingRuntime,
        database_path: Path,
        session: PaperSessionService | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__()
        self._runtime = runtime
        self._database_path = Path(database_path)
        self._now_provider = now_provider or (lambda: datetime.now(UTC))
        self._session = session or PaperSessionService(now_provider=self._now_provider)
        self._proposal_service: ProposalLifecycleService | None = None
        self._pending_restore: PaperSessionService | None = None
        self._last_checkpoint_at: datetime | None = None
        self._last_error_at: datetime | None = None
        self._projection_timer = QtCore.QTimer(self)
        self._projection_timer.setSingleShot(True)
        self._projection_timer.setInterval(250)
        self._projection_timer.timeout.connect(self.publish_projection)
        self.publish_projection()

    @property
    def session(self) -> PaperSessionService:
        return self._session

    @QtCore.pyqtSlot()
    def publish_projection(self) -> None:
        """Publish current Paper state for the runtime's active generation."""

        now = self._now_provider()
        dashboard = build_paper_dashboard_projection(
            generation_id=self._runtime.generation_id,
            positions=self._session.position_snapshots(),
            events=self._session.events(),
            generated_at_utc=now,
        )
        dashboard = merge_account_metrics_into_dashboard(
            dashboard,
            self._runtime.read_account_header(),
        )
        self._runtime.publish_dashboard(dashboard)
        self._runtime.publish_paper_history(
            build_paper_history_projection(
                generation_id=self._runtime.generation_id,
                events=self._session.events(),
                generated_at_utc=now,
            )
        )
        self._runtime.publish_optimization(
            build_optimization_review(
                generation_id=self._runtime.generation_id,
                events=self._session.events(),
                generated_at_utc=now,
            )
        )
        self._publish_health()
        self.state_changed.emit(self._session.has_state())

    @QtCore.pyqtSlot()
    def save(self) -> None:
        """Persist one explicit append-only checkpoint of local Paper state."""

        if not self._session.has_state():
            self.error.emit("paper.save_empty")
            return
        saved_at = self._now_provider()
        snapshot_id = f"paper-snapshot-{uuid4().hex}"
        try:
            repository = self._repository()
            repository.save(
                snapshot_id=snapshot_id,
                session_id=self._session.session_id,
                saved_at_utc=saved_at,
                payload=encode_paper_session_state(self._session.checkpoint_state()),
            )
        except _PERSISTENCE_ERRORS as exc:
            LOGGER.error("Explicit GUI V2 Paper save failed: %s", exc)
            self._last_error_at = self._now_provider()
            self._publish_health()
            self.error.emit(f"paper.save_failed|{exc}")
            return
        self._last_checkpoint_at = saved_at
        self._last_error_at = None
        self._publish_health()
        self.message.emit("paper.save_succeeded")

    @QtCore.pyqtSlot(object)
    def submit(self, value: object) -> None:
        """Submit one explicitly confirmed immutable request to the local Paper session."""

        if not isinstance(value, PaperTicketSubmission):
            self.error.emit("paper.open_invalid")
            return
        now = self._now_provider()
        quote_age = (now - value.quote.observed_at_utc).total_seconds()
        if not 0 <= quote_age <= QUOTE_FRESHNESS_SECONDS:
            self.error.emit("paper.open_stale")
            return
        if value.ticket.intent.expires_at_utc <= now:
            self.error.emit("paper.open_expired")
            return
        try:
            record = self._session.submit(value)
        except ValueError as exc:
            self.error.emit(f"paper.open_failed|{exc}")
            return
        self._record_submission_lifecycle(record)
        self.publish_projection()
        self.submission_completed.emit(record)
        if record.outcome.execution_result.status is ExecutionStatus.CONFIRMED:
            self.message.emit("paper.open_succeeded")
        else:
            detail = (
                record.outcome.execution_result.message
                or record.outcome.execution_result.status.value
            )
            self.error.emit(
                f"paper.open_failed|{detail}"
            )

    @QtCore.pyqtSlot(object)
    def archive_scanner_draft(self, value: object) -> None:
        """Record a terminal draft decision directly in the local journal."""
        if not isinstance(value, UnsubmittedScannerDraft):
            return
        reasons = {
            ProposalState.CANCELLED: "SCANNER_TICKET_WITHDRAWN",
            ProposalState.EXPIRED: "SCANNER_TICKET_EXPIRED",
        }
        try:
            reason = reasons.get(value.state)
            audit = scanner_review_audit_provenance(value.review)
            if (
                reason is None
                or not audit
                or value.account_ref == "ig-account:unknown"
                or not value.account_ref.startswith("ig-account:")
                or (
                    value.state is ProposalState.EXPIRED
                    and value.decided_at_utc < value.expires_at_utc
                )
            ):
                raise ValueError("Invalid unsubmitted Scanner draft evidence.")
            proposal = TradeProposalRecord(
                proposal_id=value.draft_id,
                created_at_utc=value.prepared_at_utc,
                environment="simulation",
                account_ref=proposal_scope_ref(value.environment, value.account_ref),
                instrument_id=value.instrument_id,
                strategy_id=value.strategy_id,
                signal_id=value.review.final_signal_id,
                expires_at_utc=value.expires_at_utc,
                provenance=(SCANNER_PROPOSAL_ORIGIN, UNSUBMITTED_SCANNER_PROPOSAL, *audit),
            )
            self._proposal_lifecycle().archive_unsubmitted(
                proposal, occurred_at_utc=value.decided_at_utc,
                state=value.state, reason_code=reason,
            )
        except _PERSISTENCE_ERRORS as exc:
            LOGGER.error("Unsubmitted Scanner draft could not be archived: %s", exc)
            self.error.emit("paper.ticket.archive_failed")
            return
        self.scanner_draft_archived.emit(value.instrument_id, value.draft_id)
        if value.state is ProposalState.CANCELLED:
            self.message.emit("paper.ticket.withdrawn")
        self.lifecycle_changed.emit()

    @QtCore.pyqtSlot(object)
    def process_market_quote(self, value: object) -> None:
        """Apply an observed quote only to products already tracked by local Paper."""

        if not isinstance(value, Quote) or not self._session.tracks_product(value.epic):
            return
        results = self._session.process_market_quote(
            value,
            observed_at_utc=self._now_provider(),
        )
        self._record_confirmed_closures({
            result.broker_reference for result in results
            if result.status is ExecutionStatus.CONFIRMED and result.broker_reference is not None
        })
        if results:
            self._projection_timer.stop()
            self.publish_projection()
        elif not self._projection_timer.isActive():
            self._projection_timer.start()

    @QtCore.pyqtSlot()
    def invalidate_market_quotes(self) -> None:
        """Mark local Paper valuations stale when their read-only source disconnects."""

        self._projection_timer.stop()
        self._session.invalidate_market_quotes()
        self.publish_projection()

    @QtCore.pyqtSlot(str, str)
    def move_stop(self, position_id: str, stop_text: str) -> None:
        try:
            stop = Decimal(stop_text.strip().replace(",", "."))
        except (InvalidOperation, ValueError):
            self.error.emit("paper.stop_invalid")
            return
        try:
            result = self._session.move_stop(position_id, stop)
        except (KeyError, ValueError) as exc:
            self.error.emit(f"paper.stop_failed|{exc}")
            return
        self.publish_projection()
        if result.status is ExecutionStatus.CONFIRMED:
            self.message.emit("paper.stop_succeeded")
        else:
            self.error.emit(f"paper.stop_failed|{result.message or result.status.value}")

    @QtCore.pyqtSlot(str)
    def request_close(self, position_id: str) -> None:
        if position_id.strip():
            self.close_confirmation_required.emit(position_id)

    @QtCore.pyqtSlot(str, bool)
    def confirm_close(self, position_id: str, confirmed: bool) -> None:
        if not confirmed:
            return
        try:
            result = self._session.close_position(position_id)
        except (KeyError, ValueError) as exc:
            self.error.emit(f"paper.close_failed|{exc}")
            return
        if result.status is ExecutionStatus.CONFIRMED:
            self._record_confirmed_closures({position_id})
        self.publish_projection()
        if result.status is ExecutionStatus.CONFIRMED:
            self.message.emit("paper.close_succeeded")
        else:
            self.error.emit(f"paper.close_failed|{result.message or result.status.value}")

    @QtCore.pyqtSlot()
    def request_restore(self) -> None:
        """Validate the latest checkpoint, then request confirmation if destructive."""

        self._pending_restore = None
        if not self._database_path.exists():
            self.error.emit("paper.restore_missing")
            return
        try:
            snapshot = self._repository().latest()
            if snapshot is None:
                self.error.emit("paper.restore_empty")
                return
            restored = PaperSessionService.from_checkpoint_state(
                decode_paper_session_state(snapshot.payload)
            )
            restored.record_restore(snapshot.snapshot_id)
        except _PERSISTENCE_ERRORS as exc:
            LOGGER.error("Explicit GUI V2 Paper restore failed: %s", exc)
            self._last_error_at = self._now_provider()
            self._publish_health()
            self.error.emit(f"paper.restore_failed|{exc}")
            return
        self._pending_restore = restored
        if self._session.has_state():
            self.restore_confirmation_required.emit()
            return
        self.confirm_restore(True)

    @QtCore.pyqtSlot(bool)
    def confirm_restore(self, confirmed: bool) -> None:
        """Apply a previously validated checkpoint after explicit confirmation."""

        restored = self._pending_restore
        self._pending_restore = None
        if not confirmed or restored is None:
            return
        self._session = restored
        self._last_checkpoint_at = self._now_provider()
        self._last_error_at = None
        self.publish_projection()
        self.message.emit("paper.restore_succeeded")

    def _repository(self) -> PaperSessionSnapshotRepository:
        store = SQLiteStore(self._database_path)
        store.initialize()
        return PaperSessionSnapshotRepository(store)

    def _proposal_lifecycle(self) -> ProposalLifecycleService:
        if self._proposal_service is None:
            store = SQLiteStore(self._database_path)
            store.initialize()
            self._proposal_service = ProposalLifecycleService(TradeProposalRepository(store))
        return self._proposal_service

    def _record_submission_lifecycle(self, record: PaperOrderRecord) -> None:
        """Project a local simulation order into the append-only R10 lifecycle."""

        evidence = record.submission.price_evidence
        if evidence is None:
            return
        intent = record.submission.ticket.intent
        proposal_id = _proposal_id(intent.intent_id)
        provenance = (
            "qt-paper-session-controller:v1",
            f"price-source:{evidence.source}",
            "execution:local-simulation-only",
        )
        scanner_strategy_id = record.submission.scanner_strategy_id
        if scanner_strategy_id is not None:
            provenance = (*provenance, SCANNER_PROPOSAL_ORIGIN)
        strategy_id = scanner_strategy_id or (
            intent.signal_id.split(":", 1)[0]
            if intent.signal_id and ":" in intent.signal_id
            else "manual-paper"
        )
        decision = record.outcome.risk_decision
        decision_id = _risk_decision_id(intent.intent_id, decision.status.value)
        decision_provenance = (
            *provenance,
            *risk_audit_provenance(decision, record.submission.risk_snapshot.reference_currency),
        )
        try:
            proposal = TradeProposalRecord(
                proposal_id=proposal_id,
                created_at_utc=record.submitted_at_utc,
                environment="simulation",
                account_ref=proposal_scope_ref(
                    evidence.identity.environment, evidence.identity.account_ref
                ),
                instrument_id=intent.product_id,
                strategy_id=strategy_id,
                signal_id=intent.signal_id or intent.intent_id,
                expires_at_utc=intent.expires_at_utc,
                provenance=(
                    *provenance,
                    *scanner_draft_provenance(record.submission.scanner_review_audit),
                    *scanner_review_audit_provenance(record.submission.scanner_review_audit),
                ),
            )
            lifecycle = self._proposal_lifecycle()
            lifecycle.ensure_detected(proposal)
            lifecycle.correlate(
                proposal_id,
                occurred_at_utc=record.submitted_at_utc,
                entity_type=ProposalCorrelationType.ORDER_INTENT,
                entity_id=intent.intent_id,
                provenance=provenance,
            )
            lifecycle.correlate(
                proposal_id,
                occurred_at_utc=record.submitted_at_utc,
                entity_type=ProposalCorrelationType.RISK_DECISION,
                entity_id=decision_id,
                provenance=provenance,
            )
            if not decision.approved:
                lifecycle.ensure_transition(
                    proposal_id,
                    occurred_at_utc=record.submitted_at_utc,
                    to_state=ProposalState.BLOCKED,
                    reason_codes=tuple(reason.value for reason in decision.reasons)
                    or ("RISK_REJECTED",),
                    provenance=decision_provenance,
                    risk_decision_id=decision_id,
                )
                return
            lifecycle.ensure_transition(
                proposal_id,
                occurred_at_utc=record.submitted_at_utc,
                to_state=ProposalState.QUALIFIED,
                reason_codes=("RISK_INPUTS_ATTESTED",),
                provenance=decision_provenance,
                risk_decision_id=decision_id,
            )
            lifecycle.ensure_transition(
                proposal_id,
                occurred_at_utc=record.submitted_at_utc,
                to_state=ProposalState.APPROVED,
                reason_codes=("LOCAL_SIMULATION_CONFIRMED",),
                provenance=provenance,
                risk_decision_id=decision_id,
            )
            lifecycle.ensure_transition(
                proposal_id,
                occurred_at_utc=record.submitted_at_utc,
                to_state=ProposalState.SUBMITTED,
                reason_codes=("LOCAL_PAPER_BROKER_SUBMISSION",),
                provenance=provenance,
                risk_decision_id=decision_id,
                order_id=intent.intent_id,
            )
            lifecycle.correlate(
                proposal_id,
                occurred_at_utc=record.submitted_at_utc,
                entity_type=ProposalCorrelationType.ORDER,
                entity_id=intent.intent_id,
                provenance=provenance,
            )
            execution = record.outcome.execution_result
            if execution.status is not ExecutionStatus.CONFIRMED or not execution.broker_reference:
                reason = (
                    "SIMULATED_POSITION_UNATTESTED"
                    if execution.status is ExecutionStatus.CONFIRMED
                    else execution.message or execution.status.value
                )
                lifecycle.ensure_transition(
                    proposal_id,
                    occurred_at_utc=record.submitted_at_utc,
                    to_state=ProposalState.FAILED,
                    reason_codes=(reason,),
                    provenance=provenance,
                    order_id=intent.intent_id,
                )
                return
            position_id = execution.broker_reference
            lifecycle.ensure_transition(
                proposal_id,
                occurred_at_utc=record.submitted_at_utc,
                to_state=ProposalState.EXECUTED,
                reason_codes=("LOCAL_SIMULATION_FILL_CONFIRMED",),
                provenance=provenance,
                order_id=intent.intent_id,
                position_id=position_id,
            )
            for entity_type in (
                ProposalCorrelationType.POSITION,
                ProposalCorrelationType.FILL,
            ):
                lifecycle.correlate(
                    proposal_id,
                    occurred_at_utc=record.submitted_at_utc,
                    entity_type=entity_type,
                    entity_id=position_id,
                    provenance=provenance,
                )
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            LOGGER.error("Local simulation lifecycle projection failed: %s", exc)
        finally:
            self.lifecycle_changed.emit()

    def _record_confirmed_closures(self, position_ids: set[str]) -> None:
        if not position_ids:
            return
        for snapshot in self._session.position_snapshots():
            position = snapshot.position
            if (
                position.position_id in position_ids
                and position.status is PaperPositionStatus.CLOSED
            ):
                self._record_closed_position_lifecycle(position)

    def _record_closed_position_lifecycle(self, position: PaperPosition) -> None:
        proposal_id = _proposal_id(position.intent_id)
        provenance = (
            "qt-paper-session-controller:v1",
            "execution:local-simulation-only",
        )
        occurred_at = self._now_provider()
        try:
            lifecycle = self._proposal_lifecycle()
            lifecycle.ensure_transition(
                proposal_id,
                occurred_at_utc=occurred_at,
                to_state=ProposalState.CLOSED,
                reason_codes=("LOCAL_SIMULATION_POSITION_CLOSED",),
                provenance=(*provenance, *close_audit_provenance(position)),
                position_id=position.position_id,
            )
            lifecycle.correlate(
                proposal_id,
                occurred_at_utc=occurred_at,
                entity_type=ProposalCorrelationType.CLOSE,
                entity_id=position.position_id,
                provenance=provenance,
            )
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            LOGGER.error("Local simulation close lifecycle projection failed: %s", exc)
        finally:
            self.lifecycle_changed.emit()

    def _publish_health(self) -> None:
        now = self._now_provider()
        if self._last_error_at is not None:
            status = Availability.UNAVAILABLE
            summary = "error"
            reasons = ("PAPER_PERSISTENCE_ERROR",)
        elif self._session.has_state() and self._last_checkpoint_at is None:
            status = Availability.WARMING_UP
            summary = "unsaved changes"
            reasons = ("PAPER_SESSION_DIRTY",)
        elif self._last_checkpoint_at is not None:
            status = Availability.READY
            summary = "snapshot saved"
            reasons = ("PAPER_SNAPSHOT_AVAILABLE",)
        else:
            status = Availability.READY
            summary = "empty session"
            reasons = ("PAPER_SESSION_EMPTY",)
        self._runtime.publish_health_service(
            HealthServiceVM(
                generation_id=self._runtime.generation_id,
                service_id="paper-sqlite",
                status=status,
                summary=summary,
                observed_at_utc=now,
                last_success_at_utc=self._last_checkpoint_at,
                last_error_at_utc=self._last_error_at,
                reason_codes=reasons,
            )
        )


def _proposal_id(intent_id: str) -> str:
    return f"simulation-proposal:{intent_id}"


def _risk_decision_id(intent_id: str, status: str) -> str:
    material = f"{intent_id}|{status}"
    return f"risk-decision:{sha256(material.encode()).hexdigest()}"
