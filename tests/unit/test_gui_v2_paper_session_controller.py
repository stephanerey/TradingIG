from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import monotonic

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.projections.account_projection import (
    build_runtime_health_projection,
)
from trading_ig_assistant.app.qt_paper_session_controller import PaperSessionController
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
from trading_ig_assistant.domain.adapter_contracts import (
    ExecutionResult,
    ExecutionStatus,
    OrderDirection,
)
from trading_ig_assistant.domain.journal import JournalEvent, PnlStatus
from trading_ig_assistant.domain.market_data import (
    PriceEvidence,
    Quote,
    QuoteIdentity,
    opaque_ig_account_ref,
)
from trading_ig_assistant.domain.positions import (
    PaperExitReason,
    PaperFillAssumptions,
    PaperPositionStatus,
    PaperQuote,
)
from trading_ig_assistant.domain.proposal_risk_audit import ProposalRiskAudit
from trading_ig_assistant.domain.risk import (
    AccountRiskState,
    PortfolioRiskSnapshot,
    RiskExposureFacts,
)
from trading_ig_assistant.persistence.paper_session_codec import (
    decode_paper_session_state,
    encode_paper_session_state,
)
from trading_ig_assistant.persistence.repositories import PaperSessionSnapshotRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.paper_session import (
    LOCAL_PAPER_ACCOUNT,
    PaperSessionService,
    PaperSessionState,
    PaperTicketSubmission,
)
from trading_ig_assistant.services.research_read_model_service import ResearchReadModelService
from trading_ig_assistant.services.risk_engine import resolve_risk_settings
from trading_ig_assistant.services.ticket_builder import TicketBuilder
from trading_ig_assistant.ui.pages.dashboard_page import DashboardPage
from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

NOW = datetime(2026, 11, 9, 18, 0, tzinfo=UTC)


def _application() -> QtWidgets.QApplication:
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _session(session_id: str, event_id: str) -> PaperSessionService:
    event = JournalEvent(
        event_id=event_id,
        timestamp_utc=NOW,
        event_type="PAPER_POSITION_CLOSED",
        correlation_id=event_id,
        account_ref="paper:local-paper-preview",
        instrument_id="IX.D.CAC.IMF.IP",
        pnl_amount=Decimal("12.50"),
        pnl_currency="EUR",
        pnl_status=PnlStatus.REALIZED,
    )
    return PaperSessionService.from_checkpoint_state(
        PaperSessionState(
            session_id=session_id,
            orders=(),
            positions=(),
            events=(event,),
            latest_quotes=(),
            assumptions=(),
            currencies=(),
        ),
        now_provider=lambda: NOW,
    )


def _paper_submission(
    at: datetime,
    *,
    intent_id: str = "gui-v2-paper-submit",
    product_id: str = "IX.D.CAC.IMF.IP",
    underlying_id: str = "FRANCE_40",
    scanner_strategy_id: str | None = None,
) -> PaperTicketSubmission:
    quote = PaperQuote(
        product_id=product_id,
        observed_at_utc=at,
        bid=Decimal("8261.7"),
        ask=Decimal("8264.2"),
        currency="EUR",
        provenance="gui-received-quote",
    )
    assumptions = PaperFillAssumptions(
        fee_per_unit_per_side=Decimal("0"),
        slippage_points_per_side=Decimal("0"),
        model_version="gui-v2-controller-test",
    )
    ticket = TicketBuilder().build(
        intent_id=intent_id,
        account=LOCAL_PAPER_ACCOUNT,
        quote=quote,
        underlying_id=underlying_id,
        direction=OrderDirection.BUY,
        quantity=Decimal("0.5"),
        stop=Decimal("8259.2"),
        target=Decimal("8275.2"),
        knockout=None,
        expires_at_utc=at + timedelta(minutes=15),
        assumptions=assumptions,
        signal_id=f"{scanner_strategy_id}:{product_id}:{at.isoformat()}"
        if scanner_strategy_id is not None
        else None,
    )
    return PaperTicketSubmission(
        ticket=ticket,
        risk_request=TicketBuilder.risk_request(ticket, maximum_ko_loss=None),
        risk_snapshot=PortfolioRiskSnapshot(
            reference_currency="EUR",
            accounts=(
                AccountRiskState(
                    account=LOCAL_PAPER_ACCOUNT,
                    currency="EUR",
                    equity_reference_day=Decimal("1000"),
                    equity_current=Decimal("1000"),
                    daily_net_pnl=Decimal("0"),
                    confirmed=True,
                ),
            ),
        ),
        risk_settings=resolve_risk_settings(),
        quote=quote,
        assumptions=assumptions,
        scanner_strategy_id=scanner_strategy_id,
        price_evidence=PriceEvidence(
            identity=QuoteIdentity(
                product_epic=quote.product_id,
                source_epic=quote.product_id,
                environment="DEMO",
                account_ref=opaque_ig_account_ref("GUI-V2-CONTROLLER-ACCOUNT"),
                product_type="cash_or_dfb",
                currency=quote.currency,
                price_scale=1,
                rights=("price:bid", "price:ask", "use:simulation-only"),
            ),
            bid=quote.bid,
            ask=quote.ask,
            mid=(quote.bid + quote.ask) / Decimal("2"),
            market_timestamp_utc=at,
            received_at_utc=at,
            source="ig-lightstreamer",
            fresh_until_utc=at + timedelta(seconds=30),
            market_state="TRADEABLE",
            delayed=False,
            provenance=("gui-v2-controller-test",),
        ),
    )


def test_controller_explicit_save_and_restore_publish_local_paper_state(tmp_path) -> None:
    database_path = tmp_path / "paper.sqlite"
    source_runtime = TradingRuntime(now_provider=lambda: NOW)
    source = PaperSessionController(
        runtime=source_runtime,
        database_path=database_path,
        session=_session("source-session", "SOURCE-EVENT"),
        now_provider=lambda: NOW,
    )
    messages: list[str] = []
    source.message.connect(messages.append)

    source.save()

    assert database_path.exists()
    assert messages == ["paper.save_succeeded"]
    paper_health = {item.service_id: item for item in source_runtime.read_health()}["paper-sqlite"]
    assert paper_health.summary == "snapshot saved"
    assert paper_health.last_success_at_utc == NOW

    restored_runtime = TradingRuntime(now_provider=lambda: NOW)
    restored = PaperSessionController(
        runtime=restored_runtime,
        database_path=database_path,
        now_provider=lambda: NOW,
    )
    restored.message.connect(messages.append)

    restored.request_restore()

    assert restored.session.session_id == "source-session"
    assert len(restored.session.events()) == 2
    assert restored_runtime.read_dashboard().availability.value == "ready"
    assert restored_runtime.read_dashboard().realized_pnl
    assert len(restored_runtime.read_paper_history().rows) == 2
    assert {row.event_type for row in restored_runtime.read_paper_history().rows} == {
        "PAPER_POSITION_CLOSED",
        "PAPER_SESSION_RESTORED",
    }
    assert messages[-1] == "paper.restore_succeeded"


def test_restore_requires_confirmation_before_replacing_nonempty_session(tmp_path) -> None:
    database_path = tmp_path / "paper.sqlite"
    source = PaperSessionController(
        runtime=TradingRuntime(now_provider=lambda: NOW),
        database_path=database_path,
        session=_session("saved-session", "SAVED-EVENT"),
        now_provider=lambda: NOW,
    )
    source.save()
    target = PaperSessionController(
        runtime=TradingRuntime(now_provider=lambda: NOW),
        database_path=database_path,
        session=_session("current-session", "CURRENT-EVENT"),
        now_provider=lambda: NOW,
    )
    confirmations: list[bool] = []
    target.restore_confirmation_required.connect(lambda: confirmations.append(True))

    target.request_restore()
    assert confirmations == [True]
    assert target.session.session_id == "current-session"

    target.confirm_restore(False)
    assert target.session.session_id == "current-session"

    target.request_restore()
    target.confirm_restore(True)
    assert target.session.session_id == "saved-session"


def test_invalid_checkpoint_is_rejected_without_replacing_current_session(tmp_path) -> None:
    database_path = tmp_path / "paper.sqlite"
    store = SQLiteStore(database_path)
    store.initialize()
    PaperSessionSnapshotRepository(store).save(
        snapshot_id="invalid",
        session_id="invalid-session",
        saved_at_utc=NOW,
        payload={"format_version": 999},
    )
    current = _session("current-session", "CURRENT-EVENT")
    controller = PaperSessionController(
        runtime=TradingRuntime(now_provider=lambda: NOW),
        database_path=database_path,
        session=current,
        now_provider=lambda: NOW,
    )
    errors: list[str] = []
    controller.error.connect(errors.append)

    controller.request_restore()

    assert controller.session is current
    assert errors and errors[0].startswith("paper.restore_failed|")


def test_empty_session_cannot_create_a_snapshot(tmp_path) -> None:
    database_path = tmp_path / "paper.sqlite"
    controller = PaperSessionController(
        runtime=TradingRuntime(now_provider=lambda: NOW),
        database_path=database_path,
        now_provider=lambda: NOW,
    )
    errors: list[str] = []
    controller.error.connect(errors.append)

    controller.save()

    assert errors == ["paper.save_empty"]
    assert not database_path.exists()


def test_explicit_confirmed_submission_opens_only_the_local_paper_session(tmp_path) -> None:
    _application()
    runtime = TradingRuntime(now_provider=lambda: NOW)
    controller = PaperSessionController(
        runtime=runtime,
        database_path=tmp_path / "paper.sqlite",
        now_provider=lambda: NOW,
    )
    completed: list[object] = []
    messages: list[str] = []
    controller.submission_completed.connect(completed.append)
    controller.message.connect(messages.append)

    controller.submit(_paper_submission(NOW))

    assert len(completed) == 1
    assert len(controller.session.position_snapshots()) == 1
    assert len(runtime.read_dashboard().open_positions) == 1
    assert messages == ["paper.open_succeeded"]


def _wait_for_monitoring(predicate, *, timeout: float = 4) -> None:
    deadline = monotonic() + timeout
    while not predicate() and monotonic() < deadline:
        QtTest.QTest.qWait(20)
    assert predicate(), "The supervision view did not receive the expected state"


def test_gui_supervision_replays_confirmed_simulation_refusal_and_close_from_sqlite(tmp_path):
    app = _application()
    database_path = tmp_path / "paper.sqlite"
    research = ResearchReadModelService(SQLiteStore(database_path))
    runtime = TradingRuntime(now_provider=lambda: NOW)
    controller = PaperSessionController(
        runtime=runtime,
        database_path=database_path,
        now_provider=lambda: NOW,
    )
    account_id = "GUI-V2-CONTROLLER-ACCOUNT"
    window = MainWindowV2(
        config=AppConfig(selected_account_id=account_id),
        facade=RuntimeUIFacade(runtime),
        paper_session_controller=controller,
        research_read_model_service=research,
    )
    window.show()
    try:
        window.router.open_page("dashboard")
        page = window.findChild(DashboardPage)
        assert page is not None
        panel = page.simulation_monitoring
        page.tabs.setCurrentWidget(panel)
        proposal_model = panel.proposal_table.model()
        position_model = panel.position_table.model()
        _wait_for_monitoring(lambda: window.router._research_dashboard_snapshot is not None)

        for intent, product, underlying in (
            ("france", "IX.D.CAC.IMF.IP", "FRANCE_40"),
            ("germany", "IX.D.DAX.IMF.IP", "GERMANY_40"),
            ("us-tech", "IX.D.NASDAQ.IFM.IP", "US_TECH_100"),
        ):
            draft = _paper_submission(
                NOW,
                intent_id=intent,
                product_id=product,
                underlying_id=underlying,
                scanner_strategy_id="breakout" if intent == "us-tech" else None,
            )
            settings = replace(
                draft.risk_settings,
                limits=replace(draft.risk_settings.limits, max_open_global=2),
            )
            controller.submit(replace(draft, risk_settings=settings))

        _wait_for_monitoring(
            lambda: proposal_model.rowCount() == 3 and position_model.rowCount() == 2
        )
        proposals = window.router._research_dashboard_snapshot.proposals
        refused = next(row for row in proposals if row.state == "blocked")
        assert refused.instrument_id == "IX.D.NASDAQ.IFM.IP"
        assert refused.reason_codes == ("global_exposure_limit",)
        assert refused.scanner_origin
        assert refused.strategy_id == "breakout"
        assert refused.signal_id == f"breakout:{refused.instrument_id}:{NOW.isoformat()}"
        assert refused.scanner_review_audit is None
        assert all(not row.scanner_origin for row in proposals if row != refused)
        risk = next(
            row.risk_audit
            for row in window.router._research_dashboard_snapshot.decisions
            if row.proposal_id == refused.proposal_id and row.decision == "blocked"
        )
        assert risk == ProposalRiskAudit(
            currency="EUR",
            budget=Decimal("10"),
            estimated_loss=Decimal("3.75"),
            exposure=RiskExposureFacts(2, 2, 0, 1),
        )
        refused_row = next(
            row
            for row in range(proposal_model.rowCount())
            if proposal_model.index(row, 0).data(QtCore.Qt.UserRole) == refused.proposal_id
        )
        panel.proposal_table.setCurrentIndex(proposal_model.index(refused_row, 0))
        panel.proposal_table.selectRow(refused_row)
        detail = panel.detail_text.toPlainText()
        assert detail.index("Détectée") < detail.index("Plafond global atteint")

        controller.confirm_close("PAPER-france", True)
        _wait_for_monitoring(
            lambda: any(
                row.state == "closed"
                for row in window.router._research_dashboard_snapshot.positions
            )
        )
        assert proposal_model.rowCount() == 3
        assert position_model.rowCount() == 2
        closed = next(
            row
            for row in window.router._research_dashboard_snapshot.positions
            if row.state == "closed"
        )
        assert closed.position_id == "PAPER-france"
        closed_row = next(
            row
            for row in range(position_model.rowCount())
            if position_model.index(row, 0).data(QtCore.Qt.UserRole) == closed.position_id
        )
        assert "-1,25 EUR" in {
            position_model.index(closed_row, column).data()
            for column in range(position_model.columnCount())
        }
        panel.position_table.setCurrentIndex(position_model.index(closed_row, 0))
        panel.position_table.selectRow(closed_row)
        assert panel.proposal_table.currentIndex().data(QtCore.Qt.UserRole) == closed.proposal_id
        detail = panel.detail_text.toPlainText()
        assert "Clôture simulée" in detail and "Clôture manuelle" in detail
        chronology = [
            detail.index(code)
            for code in (
                "LOCAL_SIMULATION_PROPOSAL_DETECTED",
                "RISK_INPUTS_ATTESTED",
                "LOCAL_SIMULATION_CONFIRMED",
                "LOCAL_PAPER_BROKER_SUBMISSION",
                "LOCAL_SIMULATION_FILL_CONFIRMED",
                "LOCAL_SIMULATION_POSITION_CLOSED",
            )
        ]
        assert chronology == sorted(chronology)

        # A later close cannot alter the recorded proof of 2/2 at refusal time.
        restored = ResearchReadModelService(SQLiteStore(database_path)).dashboard(
            environment="demo", account_id=account_id
        )
        assert refused in restored.proposals
        assert any(row.risk_audit == risk for row in restored.decisions)
        checkpoint = encode_paper_session_state(controller.session.checkpoint_state())
        restored_orders = decode_paper_session_state(checkpoint).orders
        assert restored_orders[-1].submission.scanner_strategy_id == "breakout"
        for order in checkpoint["orders"]:
            order["submission"].pop("scanner_strategy_id")
        assert all(
            order.submission.scanner_strategy_id is None
            for order in decode_paper_session_state(checkpoint).orders
        )

        window._activate_watchlist_context("demo", "GUI-V2-OTHER-ACCOUNT")
        assert proposal_model.rowCount() == 0
        _wait_for_monitoring(lambda: window.router._research_dashboard_snapshot is not None)
        assert proposal_model.rowCount() == 0
        window._activate_watchlist_context("demo", account_id)
        _wait_for_monitoring(lambda: proposal_model.rowCount() == 3)
    finally:
        window.close()
        app.processEvents()


@pytest.mark.parametrize(
    ("exit_reason", "bid", "stop", "net_pnl"),
    (
        (PaperExitReason.MANUAL, Decimal("8263.3"), Decimal("8259.2"), Decimal("-0.77")),
        (PaperExitReason.STOP, Decimal("8260.0"), Decimal("8260.8"), Decimal("-2.10")),
        (PaperExitReason.TARGET, Decimal("8276.5"), Decimal("8259.2"), Decimal("6.15")),
    ),
)
def test_closed_simulation_facts_reopen_from_proposal_journal(
    tmp_path, exit_reason, bid, stop, net_pnl,
):
    _application()
    database_path = tmp_path / "paper-close.sqlite"
    clock = [NOW]
    account_id = "GUI-V2-CONTROLLER-ACCOUNT"

    def now():
        return clock[0]

    def reopen_journal(account=account_id):
        return ResearchReadModelService(SQLiteStore(database_path)).dashboard(
            environment="demo", account_id=account, generated_at_utc=now(),
        )

    controller = PaperSessionController(
        runtime=TradingRuntime(now_provider=now), database_path=database_path, now_provider=now,
    )
    submission = _paper_submission(now(), intent_id=f"durable-{exit_reason.value}")
    controller.submit(submission)
    (opened,) = controller.session.position_snapshots()
    position_id = opened.position.position_id
    (journal_open,) = reopen_journal().positions
    assert journal_open.state == "executed" and journal_open.close_audit is None

    if exit_reason is PaperExitReason.MANUAL:
        execution = controller.session.close_position_partial(position_id, Decimal("0.2"))
        assert execution.status is ExecutionStatus.CONFIRMED
        assert controller.session.position_snapshots()[0].position.quantity == Decimal("0.3")
    elif exit_reason is PaperExitReason.STOP:
        controller.move_stop(position_id, str(stop))
        assert controller.session.position_snapshots()[0].position.current_stop == stop

    clock[0] += timedelta(seconds=1)
    controller.process_market_quote(Quote(
        epic=submission.ticket.intent.product_id,
        bid=float(bid), offer=float(bid + Decimal("2.5")), market_state="TRADEABLE",
    ))
    if exit_reason is PaperExitReason.MANUAL:
        controller.confirm_close(position_id, False)
        (still_open,) = reopen_journal().positions
        assert still_open.state == "executed" and still_open.close_audit is None
        controller.confirm_close(position_id, True)

    (snapshot,) = controller.session.position_snapshots()
    assert snapshot.position.status is PaperPositionStatus.CLOSED
    assert snapshot.position.exit_reason is exit_reason
    assert snapshot.position.realized_pnl == net_pnl

    reopened = reopen_journal()
    (proposal,) = reopened.proposals
    (closed,) = reopened.positions
    assert proposal.state == "closed" and proposal.scanner_review_audit is None
    assert closed.proposal_id == proposal.proposal_id
    assert closed.position_id == position_id and closed.state == "closed"
    (closing_decision,) = (row for row in reopened.decisions if row.decision == "closed")
    assert closing_decision.position_id == position_id
    assert closing_decision.occurred_at_utc == now()
    assert closed.observed_at_utc == closing_decision.occurred_at_utc
    audit = closed.close_audit
    assert audit is not None
    assert audit.position_id == position_id
    assert audit.currency == "EUR" and audit.direction is OrderDirection.BUY
    assert audit.quantity == Decimal("0.5")
    assert audit.entry_price == Decimal("8264.2") and audit.close_price == bid
    assert audit.stop == stop and audit.target == Decimal("8275.2")
    assert audit.exit_reason is exit_reason and audit.net_pnl == net_pnl
    assert reopen_journal(account="GUI-V2-OTHER-ACCOUNT").positions == ()


def test_controller_rejects_a_submission_whose_quote_expired_before_confirmation(
    tmp_path,
) -> None:
    _application()
    controller = PaperSessionController(
        runtime=TradingRuntime(now_provider=lambda: NOW),
        database_path=tmp_path / "paper.sqlite",
        now_provider=lambda: NOW,
    )
    errors: list[str] = []
    controller.error.connect(errors.append)

    controller.submit(_paper_submission(NOW - timedelta(minutes=1)))

    assert errors == ["paper.open_stale"]
    assert controller.session.position_snapshots() == ()


def test_runtime_health_updates_preserve_unrelated_paper_service(tmp_path) -> None:
    runtime = TradingRuntime(now_provider=lambda: NOW)
    PaperSessionController(
        runtime=runtime,
        database_path=tmp_path / "paper.sqlite",
        now_provider=lambda: NOW,
    )
    runtime.publish_health(
        build_runtime_health_projection(
            generation_id=runtime.generation_id,
            rest_status="connected",
            stream_status="live",
            ai_status="not_configured",
            observed_at_utc=NOW,
        ),
        generation_id=runtime.generation_id,
    )

    health = {item.service_id: item for item in runtime.read_health()}

    assert set(health) == {"paper-sqlite", "ig-rest", "ig-streaming", "openai"}
    assert health["paper-sqlite"].summary == "empty session"


def test_observed_quotes_update_only_already_tracked_local_paper_products(tmp_path) -> None:
    _application()
    tracked = PaperSessionService.from_checkpoint_state(
        PaperSessionState(
            session_id="tracked-session",
            orders=(),
            positions=(),
            events=(),
            latest_quotes=(),
            assumptions=(),
            currencies=(("TRACKED.EPIC", "EUR"),),
        ),
        now_provider=lambda: NOW,
    )
    controller = PaperSessionController(
        runtime=TradingRuntime(now_provider=lambda: NOW),
        database_path=tmp_path / "paper.sqlite",
        session=tracked,
        now_provider=lambda: NOW,
    )

    controller.process_market_quote(
        Quote(
            epic="UNTRACKED.EPIC",
            bid=10.0,
            offer=11.0,
            market_state="TRADEABLE",
        )
    )
    assert tracked.checkpoint_state().latest_quotes == ()

    controller.process_market_quote(
        Quote(
            epic="TRACKED.EPIC",
            bid=10.0,
            offer=11.0,
            market_state="TRADEABLE",
        )
    )
    QtTest.QTest.qWait(300)

    latest_quotes = dict(tracked.checkpoint_state().latest_quotes)
    assert latest_quotes["TRACKED.EPIC"].bid == Decimal("10.0")
    assert latest_quotes["TRACKED.EPIC"].fresh is True

    controller.invalidate_market_quotes()
    assert dict(tracked.checkpoint_state().latest_quotes)["TRACKED.EPIC"].fresh is False


def test_local_stop_and_close_actions_require_explicit_intents(tmp_path) -> None:
    class FakePaperSession:
        session_id = "fake-paper-session"

        def __init__(self) -> None:
            self.stop_calls: list[tuple[str, Decimal]] = []
            self.close_calls: list[str] = []

        def position_snapshots(self) -> tuple[object, ...]:
            return ()

        def events(self) -> tuple[JournalEvent, ...]:
            return ()

        def has_state(self) -> bool:
            return False

        def move_stop(self, position_id: str, stop: Decimal) -> ExecutionResult:
            self.stop_calls.append((position_id, stop))
            return ExecutionResult(
                intent_id=position_id,
                account=LOCAL_PAPER_ACCOUNT,
                status=ExecutionStatus.CONFIRMED,
            )

        def close_position(self, position_id: str) -> ExecutionResult:
            self.close_calls.append(position_id)
            return ExecutionResult(
                intent_id=position_id,
                account=LOCAL_PAPER_ACCOUNT,
                status=ExecutionStatus.CONFIRMED,
            )

    session = FakePaperSession()
    controller = PaperSessionController(
        runtime=TradingRuntime(now_provider=lambda: NOW),
        database_path=tmp_path / "paper.sqlite",
        session=session,  # type: ignore[arg-type]
        now_provider=lambda: NOW,
    )
    messages: list[str] = []
    confirmations: list[str] = []
    controller.message.connect(messages.append)
    controller.close_confirmation_required.connect(confirmations.append)

    controller.move_stop("PAPER-1", "99,5")
    controller.request_close("PAPER-1")
    controller.confirm_close("PAPER-1", False)
    controller.confirm_close("PAPER-1", True)

    assert session.stop_calls == [("PAPER-1", Decimal("99.5"))]
    assert confirmations == ["PAPER-1"]
    assert session.close_calls == ["PAPER-1"]
    assert messages == ["paper.stop_succeeded", "paper.close_succeeded"]
