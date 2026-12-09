import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.domain.ai_context import (
    AIAnalysisStatus,
    MarketAIAnalysis,
    MarketAIFact,
    MarketContextSnapshot,
)
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.journal import JournalEvent, PnlStatus
from trading_ig_assistant.domain.macro_context import (
    ContextSeverity,
    ContextSignal,
    DirectionalBias,
    EventRisk,
)
from trading_ig_assistant.domain.market_data import Candle, CandleSource, ChartPriceBasis
from trading_ig_assistant.domain.market_intelligence import (
    ArticleContentOrigin,
    ArticleEvidence,
    ArticleEvidenceBundle,
    VerificationStatus,
)
from trading_ig_assistant.persistence.repositories import (
    CorruptPaperSnapshotError,
    DuplicateJournalEventError,
    JournalEventRepository,
    MarketAIAnalysisRepository,
    MarketCandleRepository,
    MarketCandleScope,
    PaperSessionSnapshotRepository,
    UnsafeJournalPayloadError,
)
from trading_ig_assistant.persistence.sqlite_store import (
    CURRENT_SCHEMA_VERSION,
    MigrationError,
    SQLiteStore,
    StoreNotInitializedError,
    UnsupportedSchemaError,
)
from trading_ig_assistant.services.macro_context_service import MacroContextService


def _event(event_id: str = "EVENT-1") -> JournalEvent:
    return JournalEvent(
        event_id=event_id,
        timestamp_utc=datetime(2026, 10, 22, 12, 0, tzinfo=UTC),
        event_type="TRADE_CLOSED",
        correlation_id="CORRELATION-1",
        account_ref="ACCOUNT-OPAQUE-1",
        instrument_id="CRUDE-OIL",
        payload={"source": "synthetic-test"},
        pnl_amount=Decimal("7.25"),
        pnl_currency="EUR",
        pnl_status=PnlStatus.REALIZED,
    )


def test_store_initialization_is_explicit_versioned_and_wal(tmp_path) -> None:
    database_path = tmp_path / "trading.sqlite"
    store = SQLiteStore(database_path)

    assert database_path.exists() is False
    report = store.initialize()

    assert report.previous_version == 0
    assert report.current_version == CURRENT_SCHEMA_VERSION
    assert report.migrated is True
    connection = sqlite3.connect(database_path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert "paper_session_snapshots" in tables
    finally:
        connection.close()


def test_read_only_store_allows_reads_but_never_initializes_or_mutates(tmp_path) -> None:
    path = tmp_path / "offline data #1.sqlite"
    writable = SQLiteStore(path)
    writable.initialize()
    JournalEventRepository(writable).append(_event())
    read_only = SQLiteStore(path, read_only=True)

    assert JournalEventRepository(read_only).list_events() == (_event(),)
    with pytest.raises(UnsupportedSchemaError, match="cannot initialize"):
        read_only.initialize()
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        with read_only.connection() as connection:
            connection.execute("PRAGMA query_only = OFF")
            connection.execute("ALTER TABLE journal_events ADD COLUMN invalid TEXT")
    assert JournalEventRepository(read_only).list_events() == (_event(),)


def test_opening_missing_read_only_database_does_not_create_it(tmp_path) -> None:
    path = tmp_path / "missing" / "offline.sqlite"
    store = SQLiteStore(path, read_only=True)
    with pytest.raises(StoreNotInitializedError):
        with store.connection():
            pytest.fail("A missing database must fail before entering the connection body")
    with pytest.raises(UnsupportedSchemaError, match="cannot initialize"):
        store.initialize()
    assert not path.parent.exists()


def test_journal_repository_round_trip_is_append_only_and_deduplicated(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "trading.sqlite")
    store.initialize()
    repository = JournalEventRepository(store)
    event = _event()

    repository.append(event)

    assert repository.list_events() == (event,)
    with pytest.raises(DuplicateJournalEventError):
        repository.append(event)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with store.connection() as connection:
            connection.execute(
                "UPDATE journal_events SET event_type = 'MUTATED' WHERE event_id = ?",
                (event.event_id,),
            )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with store.connection() as connection:
            connection.execute(
                "DELETE FROM journal_events WHERE event_id = ?",
                (event.event_id,),
            )
    assert repository.list_events() == (event,)


def test_journal_repository_appends_batch_atomically_and_reports_existing_ids(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "trading.sqlite")
    store.initialize()
    repository = JournalEventRepository(store)
    first = _event("EVENT-BATCH-1")
    second = _event("EVENT-BATCH-2")

    repository.append_many((first, second))

    assert repository.existing_event_ids(
        ("EVENT-BATCH-2", "EVENT-MISSING", "EVENT-BATCH-1")
    ) == frozenset({"EVENT-BATCH-1", "EVENT-BATCH-2"})
    assert repository.list_events() == (first, second)
    with pytest.raises(DuplicateJournalEventError):
        repository.append_many((first, _event("EVENT-BATCH-3")))
    assert repository.list_events() == (first, second)


def test_journal_repository_rejects_nested_secret_fields(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "trading.sqlite")
    store.initialize()
    repository = JournalEventRepository(store)
    unsafe = JournalEvent(
        event_id="EVENT-SECRET",
        timestamp_utc=datetime(2026, 10, 22, 12, 0, tzinfo=UTC),
        event_type="DIAGNOSTIC",
        correlation_id="CORRELATION-1",
        account_ref="ACCOUNT-OPAQUE-1",
        payload={"nested": {"api_key": "synthetic-secret"}},
    )

    with pytest.raises(UnsafeJournalPayloadError):
        repository.append(unsafe)

    assert repository.list_events() == ()


def test_ai_repository_persists_facts_and_source_refs_but_never_excerpts(tmp_path) -> None:
    now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
    valid_until = now + timedelta(hours=6)
    signal = ContextSignal(
        signal_id="article:one",
        label="Central bank statement",
        severity=ContextSeverity.GRAY,
        score=None,
        summary="Transient full excerpt that must never reach SQLite.",
        source="official.example",
        source_url="https://official.example/statement",
        observed_at_utc=now,
        valid_until_utc=valid_until,
        confidence=None,
        tags=("ai_evidence", "article_excerpt"),
    )
    macro_state = MacroContextService().build_state((signal,), now)
    fact = MarketAIFact(
        statement="The central bank kept its policy rate unchanged.",
        category="monetary_policy",
        source_signal_ids=(signal.signal_id,),
        observed_at_utc=now,
        valid_until_utc=valid_until,
    )
    analysis = MarketAIAnalysis(
        status=AIAnalysisStatus.AVAILABLE,
        model_id="openai-responses:gpt-6-luna",
        prompt_version="test-v1",
        market_scope="GLOBAL-MARKET-CONTEXT",
        directional_bias=DirectionalBias.UNKNOWN,
        event_risk=EventRisk.UNKNOWN,
        confidence=Decimal("0.5"),
        summary="Evidence remains insufficient for a directional conclusion.",
        risk_flags=("WAIT_INSUFFICIENT_EVIDENCE",),
        source_signal_ids=(signal.signal_id,),
        generated_at_utc=now,
        valid_until_utc=valid_until,
        facts=(fact,),
    )
    snapshot = MarketContextSnapshot(
        schema_version=1,
        snapshot_id="AI-SNAPSHOT-1",
        instrument_id="GLOBAL-MARKET-CONTEXT",
        macro_state=macro_state,
        ai_analysis=analysis,
        generated_at_utc=now,
        valid_until_utc=valid_until,
        reason_codes=(),
        provenance=("test",),
    )
    evidence = ArticleEvidenceBundle(
        articles=(
            ArticleEvidence(
                signal_id=signal.signal_id,
                headline=signal.label,
                source=signal.source,
                source_url=signal.source_url or "",
                provider_id="tavily-news",
                category=ContextCategory.CENTRAL_BANK,
                verification_status=VerificationStatus.SINGLE_SOURCE,
                published_at_utc=now,
                observed_at_utc=now,
                valid_until_utc=valid_until,
                excerpt=signal.summary,
                content_origin=ArticleContentOrigin.TAVILY_EXTRACT_BASIC,
            ),
        ),
        generated_at_utc=now,
        estimated_input_tokens=100,
        estimated_output_tokens=200,
        estimated_openai_cost_usd=0.001,
        tavily_extract_credits=1,
    )
    store = SQLiteStore(tmp_path / "trading.sqlite")
    MarketAIAnalysisRepository(store).save(snapshot, evidence)

    with store.connection() as connection:
        analysis_row = connection.execute(
            "SELECT analysis_json, source_refs_json FROM market_ai_analyses"
        ).fetchone()
        fact_row = connection.execute(
            "SELECT statement, source_refs_json FROM market_facts"
        ).fetchone()

    persisted = f"{analysis_row['analysis_json']} {analysis_row['source_refs_json']} " \
        f"{fact_row['statement']} {fact_row['source_refs_json']}"
    assert "kept its policy rate unchanged" in persisted
    assert "https://official.example/statement" in persisted
    assert "Transient full excerpt" not in persisted


def test_failed_migration_restores_existing_database_backup(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "trading.sqlite"
    original = sqlite3.connect(database_path)
    try:
        original.execute("PRAGMA application_id = 4242")
        original.commit()
    finally:
        original.close()
    store = SQLiteStore(database_path)

    def fail_migration(connection) -> None:
        connection.execute("CREATE TABLE transient_data(value TEXT)")
        raise RuntimeError("synthetic migration failure")

    monkeypatch.setattr(store, "_apply_schema_v1", fail_migration)

    with pytest.raises(MigrationError) as error:
        store.initialize()

    assert error.value.backup_path is not None
    assert error.value.backup_path.exists()
    restored = sqlite3.connect(database_path)
    try:
        assert restored.execute("PRAGMA application_id").fetchone()[0] == 4242
        tables = {
            row[0]
            for row in restored.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    finally:
        restored.close()
    assert "transient_data" not in tables


def test_unversioned_database_with_user_tables_is_refused_without_mutation(tmp_path) -> None:
    database_path = tmp_path / "unknown.sqlite"
    connection = sqlite3.connect(database_path)
    try:
        connection.execute("CREATE TABLE unknown_data(value TEXT)")
        connection.execute("INSERT INTO unknown_data(value) VALUES ('preserve-me')")
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(UnsupportedSchemaError):
        SQLiteStore(database_path).initialize()

    connection = sqlite3.connect(database_path)
    try:
        assert connection.execute("SELECT value FROM unknown_data").fetchone()[0] == "preserve-me"
    finally:
        connection.close()
    assert list(tmp_path.glob("*.backup-*")) == []


def test_declared_current_schema_with_missing_objects_is_rejected(tmp_path) -> None:
    database_path = tmp_path / "incomplete.sqlite"
    connection = sqlite3.connect(database_path)
    try:
        connection.execute("PRAGMA user_version = 1")
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(MigrationError, match="migration failed"):
        SQLiteStore(database_path).initialize()


def test_version_one_database_is_backed_up_and_migrated_without_losing_journal(
    tmp_path,
) -> None:
    database_path = tmp_path / "version-one.sqlite"
    connection = sqlite3.connect(database_path)
    try:
        connection.executescript(
            """
            CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at_utc TEXT NOT NULL
            );
            CREATE TABLE journal_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                timestamp_utc TEXT NOT NULL,
                event_type TEXT NOT NULL,
                correlation_id TEXT NOT NULL,
                account_ref TEXT NOT NULL,
                instrument_id TEXT,
                payload_json TEXT NOT NULL,
                pnl_amount TEXT,
                pnl_currency TEXT,
                pnl_status TEXT NOT NULL,
                CHECK ((pnl_amount IS NULL) = (pnl_currency IS NULL))
            );
            CREATE TRIGGER journal_events_no_update BEFORE UPDATE ON journal_events
            BEGIN SELECT RAISE(ABORT, 'journal_events is append-only'); END;
            CREATE TRIGGER journal_events_no_delete BEFORE DELETE ON journal_events
            BEGIN SELECT RAISE(ABORT, 'journal_events is append-only'); END;
            INSERT INTO schema_migrations(version, applied_at_utc)
            VALUES (1, '2026-10-22T12:00:00Z');
            INSERT INTO journal_events(
                event_id, timestamp_utc, event_type, correlation_id, account_ref,
                payload_json, pnl_status
            ) VALUES (
                'PRESERVED', '2026-10-22T12:00:00Z', 'DIAGNOSTIC', 'C-1',
                'ACCOUNT-OPAQUE-1', '{}', 'unknown'
            );
            PRAGMA user_version = 1;
            """
        )
        connection.commit()
    finally:
        connection.close()

    report = SQLiteStore(database_path).initialize()

    assert report.previous_version == 1
    assert report.current_version == CURRENT_SCHEMA_VERSION
    assert report.backup_path is not None and report.backup_path.exists()
    migrated = sqlite3.connect(database_path)
    try:
        assert migrated.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        assert migrated.execute("SELECT event_id FROM journal_events").fetchone()[0] == "PRESERVED"
        assert migrated.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).fetchall() == [(version,) for version in range(1, CURRENT_SCHEMA_VERSION + 1)]
    finally:
        migrated.close()


def test_market_candles_are_append_only_idempotent_and_version_corrections(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "trading.sqlite")
    store.initialize()
    repository = MarketCandleRepository(store)
    scope = MarketCandleScope(
        environment="live",
        account_ref="ig-account:opaque-one",
        source_epic="IX.D.NASDAQ.IFD.IP",
        price_basis=ChartPriceBasis.BID,
    )
    timestamp = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)
    initial = Candle(
        timestamp=timestamp,
        open=Decimal("21000.1"),
        high=Decimal("21002.5"),
        low=Decimal("20999.8"),
        close=Decimal("21001.4"),
    )
    corrected = Candle(
        timestamp=timestamp,
        open=initial.open,
        high=Decimal("21003.0"),
        low=initial.low,
        close=Decimal("21002.0"),
    )

    assert repository.append_closed(scope, initial, source=CandleSource.STREAM) is True
    assert repository.append_closed(scope, initial, source=CandleSource.STREAM) is False
    assert repository.append_closed(scope, corrected, source=CandleSource.STREAM) is True
    assert repository.load_latest(scope) == (corrected,)

    with store.connection() as connection:
        versions = connection.execute(
            "SELECT correction_version FROM market_candles ORDER BY sequence"
        ).fetchall()
        assert [int(row[0]) for row in versions] == [1, 2]
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM market_candles")


def test_market_candle_history_never_mixes_environment_account_or_price_basis(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "trading.sqlite")
    store.initialize()
    repository = MarketCandleRepository(store)
    timestamp = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)
    for environment, account_ref, basis, close in (
        ("live", "ig-account:one", ChartPriceBasis.BID, "100"),
        ("demo", "ig-account:one", ChartPriceBasis.BID, "200"),
        ("live", "ig-account:two", ChartPriceBasis.BID, "300"),
        ("live", "ig-account:one", ChartPriceBasis.ASK, "400"),
    ):
        repository.append_closed(
            MarketCandleScope(
                environment=environment,
                account_ref=account_ref,
                source_epic="SOURCE",
                price_basis=basis,
            ),
            Candle(
                timestamp=timestamp,
                open=Decimal(close),
                high=Decimal(close),
                low=Decimal(close),
                close=Decimal(close),
            ),
        )

    loaded = repository.load_latest(
        MarketCandleScope(
            environment="live",
            account_ref="ig-account:one",
            source_epic="SOURCE",
            price_basis=ChartPriceBasis.BID,
        )
    )
    assert tuple(candle.close for candle in loaded) == (Decimal("100"),)


def test_paper_snapshot_round_trip_is_append_only_and_rejects_secrets(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "trading.sqlite")
    store.initialize()
    repository = PaperSessionSnapshotRepository(store)
    saved_at = datetime(2026, 10, 23, 15, 0, tzinfo=UTC)

    saved = repository.save(
        snapshot_id="SNAPSHOT-1",
        session_id="SESSION-1",
        saved_at_utc=saved_at,
        payload={"format_version": 1, "decimal": "12.50"},
    )

    assert repository.latest() == saved
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with store.connection() as connection:
            connection.execute("UPDATE paper_session_snapshots SET session_id = 'MUTATED'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with store.connection() as connection:
            connection.execute("DELETE FROM paper_session_snapshots")
    with pytest.raises(UnsafeJournalPayloadError):
        repository.save(
            snapshot_id="SNAPSHOT-SECRET",
            session_id="SESSION-1",
            saved_at_utc=saved_at,
            payload={"nested": {"api_key": "never-store-this"}},
        )


def test_paper_snapshot_checksum_detects_tampering(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "trading.sqlite")
    store.initialize()
    repository = PaperSessionSnapshotRepository(store)
    repository.save(
        snapshot_id="SNAPSHOT-1",
        session_id="SESSION-1",
        saved_at_utc=datetime(2026, 10, 23, 15, 0, tzinfo=UTC),
        payload={"format_version": 1},
    )
    with store.connection() as connection:
        connection.execute("DROP TRIGGER paper_session_snapshots_no_update")
        connection.execute(
            "UPDATE paper_session_snapshots SET payload_json = '{\"format_version\":2}'"
        )

    with pytest.raises(CorruptPaperSnapshotError, match="checksum"):
        repository.latest()
