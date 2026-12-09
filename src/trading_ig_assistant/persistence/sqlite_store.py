"""Explicit, versioned SQLite initialization with recoverable migrations."""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

CURRENT_SCHEMA_VERSION = 7


class StoreNotInitializedError(RuntimeError):
    """Raised when repository access is attempted before explicit initialization."""


class UnsupportedSchemaError(RuntimeError):
    """Raised when a database cannot be migrated without an explicit design."""


class MigrationError(RuntimeError):
    """Raised after a failed migration has been rolled back or restored."""

    def __init__(self, message: str, backup_path: Path | None) -> None:
        super().__init__(message)
        self.backup_path = backup_path


@dataclass(frozen=True)
class MigrationReport:
    previous_version: int
    current_version: int
    migrated: bool
    backup_path: Path | None = None


_SCHEMA_V1_STATEMENTS = (
    """
    CREATE TABLE schema_migrations (
        version INTEGER PRIMARY KEY,
        applied_at_utc TEXT NOT NULL
    )
    """,
    """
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
        pnl_status TEXT NOT NULL CHECK (
            pnl_status IN ('realized', 'unrealized', 'estimated', 'unknown')
        ),
        CHECK ((pnl_amount IS NULL) = (pnl_currency IS NULL))
    )
    """,
    """
    CREATE TRIGGER journal_events_no_update
    BEFORE UPDATE ON journal_events
    BEGIN
        SELECT RAISE(ABORT, 'journal_events is append-only');
    END
    """,
    """
    CREATE TRIGGER journal_events_no_delete
    BEFORE DELETE ON journal_events
    BEGIN
        SELECT RAISE(ABORT, 'journal_events is append-only');
    END
    """,
)

_SCHEMA_V2_STATEMENTS = (
    """
    CREATE TABLE paper_session_snapshots (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        snapshot_id TEXT NOT NULL UNIQUE,
        session_id TEXT NOT NULL,
        saved_at_utc TEXT NOT NULL,
        format_version INTEGER NOT NULL CHECK (format_version = 1),
        payload_json TEXT NOT NULL,
        payload_sha256 TEXT NOT NULL CHECK (length(payload_sha256) = 64)
    )
    """,
    """
    CREATE TRIGGER paper_session_snapshots_no_update
    BEFORE UPDATE ON paper_session_snapshots
    BEGIN
        SELECT RAISE(ABORT, 'paper_session_snapshots is append-only');
    END
    """,
    """
    CREATE TRIGGER paper_session_snapshots_no_delete
    BEFORE DELETE ON paper_session_snapshots
    BEGIN
        SELECT RAISE(ABORT, 'paper_session_snapshots is append-only');
    END
    """,
)

_SCHEMA_V3_STATEMENTS = (
    """
    CREATE TABLE market_ai_analyses (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        analysis_id TEXT NOT NULL UNIQUE,
        generated_at_utc TEXT NOT NULL,
        valid_until_utc TEXT NOT NULL,
        model_id TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        market_scope TEXT NOT NULL,
        analysis_json TEXT NOT NULL,
        source_refs_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE market_facts (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        fact_id TEXT NOT NULL UNIQUE,
        analysis_id TEXT NOT NULL,
        observed_at_utc TEXT NOT NULL,
        valid_until_utc TEXT NOT NULL,
        category TEXT NOT NULL,
        statement TEXT NOT NULL,
        source_refs_json TEXT NOT NULL,
        FOREIGN KEY(analysis_id) REFERENCES market_ai_analyses(analysis_id)
    )
    """,
    """
    CREATE TRIGGER market_ai_analyses_no_update
    BEFORE UPDATE ON market_ai_analyses
    BEGIN
        SELECT RAISE(ABORT, 'market_ai_analyses is append-only');
    END
    """,
    """
    CREATE TRIGGER market_ai_analyses_no_delete
    BEFORE DELETE ON market_ai_analyses
    BEGIN
        SELECT RAISE(ABORT, 'market_ai_analyses is append-only');
    END
    """,
    """
    CREATE TRIGGER market_facts_no_update
    BEFORE UPDATE ON market_facts
    BEGIN
        SELECT RAISE(ABORT, 'market_facts is append-only');
    END
    """,
    """
    CREATE TRIGGER market_facts_no_delete
    BEFORE DELETE ON market_facts
    BEGIN
        SELECT RAISE(ABORT, 'market_facts is append-only');
    END
    """,
)

_SCHEMA_V4_STATEMENTS = (
    """
    CREATE TABLE market_candles (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        environment TEXT NOT NULL CHECK (environment IN ('demo', 'live')),
        account_ref TEXT NOT NULL,
        source_epic TEXT NOT NULL,
        price_basis TEXT NOT NULL CHECK (price_basis IN ('bid', 'mid', 'ask')),
        resolution_seconds INTEGER NOT NULL CHECK (resolution_seconds > 0),
        timestamp_utc TEXT NOT NULL,
        open_value TEXT NOT NULL,
        high_value TEXT NOT NULL,
        low_value TEXT NOT NULL,
        close_value TEXT NOT NULL,
        volume_value TEXT,
        source TEXT NOT NULL,
        quality TEXT NOT NULL,
        correction_version INTEGER NOT NULL CHECK (correction_version > 0),
        ingested_at_utc TEXT NOT NULL,
        UNIQUE (
            environment, account_ref, source_epic, price_basis,
            resolution_seconds, timestamp_utc, correction_version
        )
    )
    """,
    """
    CREATE INDEX market_candles_scope_timestamp
    ON market_candles(
        environment, account_ref, source_epic, price_basis,
        resolution_seconds, timestamp_utc
    )
    """,
    """
    CREATE TRIGGER market_candles_no_update
    BEFORE UPDATE ON market_candles
    BEGIN
        SELECT RAISE(ABORT, 'market_candles is append-only');
    END
    """,
    """
    CREATE TRIGGER market_candles_no_delete
    BEFORE DELETE ON market_candles
    BEGIN
        SELECT RAISE(ABORT, 'market_candles is append-only');
    END
    """,
)

_SCHEMA_V5_STATEMENTS = (
    """
    CREATE TABLE market_data_events (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT NOT NULL UNIQUE,
        observed_at_utc TEXT NOT NULL,
        environment TEXT NOT NULL CHECK (environment IN ('demo', 'live')),
        account_ref TEXT NOT NULL,
        source_epic TEXT NOT NULL,
        price_basis TEXT NOT NULL CHECK (price_basis IN ('bid', 'mid', 'ask')),
        resolution_seconds INTEGER NOT NULL CHECK (resolution_seconds > 0),
        issue_kind TEXT NOT NULL,
        starts_at_utc TEXT NOT NULL,
        ends_at_utc TEXT NOT NULL,
        reason_code TEXT NOT NULL,
        provider_state TEXT,
        provenance_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE strategy_evaluations (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        evaluation_id TEXT NOT NULL UNIQUE,
        evaluated_at_utc TEXT NOT NULL,
        environment TEXT NOT NULL CHECK (environment IN ('demo', 'live')),
        account_ref TEXT NOT NULL,
        source_epic TEXT NOT NULL,
        resolution_seconds INTEGER NOT NULL CHECK (resolution_seconds > 0),
        strategy_id TEXT NOT NULL,
        strategy_version TEXT NOT NULL,
        config_fingerprint TEXT NOT NULL,
        status TEXT NOT NULL,
        signal_id TEXT,
        side TEXT,
        data_state TEXT NOT NULL,
        valid_until_utc TEXT,
        reason_codes_json TEXT NOT NULL,
        indicator_fingerprint TEXT NOT NULL,
        provenance_json TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX strategy_evaluations_scope_time
    ON strategy_evaluations(environment, account_ref, source_epic, strategy_id, evaluated_at_utc)
    """,
    """
    CREATE TABLE trade_proposals (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        proposal_id TEXT NOT NULL UNIQUE,
        created_at_utc TEXT NOT NULL,
        environment TEXT NOT NULL CHECK (environment = 'simulation'),
        account_ref TEXT NOT NULL,
        instrument_id TEXT NOT NULL,
        strategy_id TEXT NOT NULL,
        signal_id TEXT NOT NULL,
        expires_at_utc TEXT NOT NULL,
        provenance_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE proposal_transitions (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        transition_id TEXT NOT NULL UNIQUE,
        proposal_id TEXT NOT NULL,
        occurred_at_utc TEXT NOT NULL,
        from_state TEXT,
        to_state TEXT NOT NULL,
        reason_codes_json TEXT NOT NULL,
        provenance_json TEXT NOT NULL,
        risk_decision_id TEXT,
        order_id TEXT,
        position_id TEXT,
        FOREIGN KEY(proposal_id) REFERENCES trade_proposals(proposal_id)
    )
    """,
    """
    CREATE INDEX proposal_transitions_proposal_sequence
    ON proposal_transitions(proposal_id, sequence)
    """,
    """
    CREATE TRIGGER market_data_events_no_update BEFORE UPDATE ON market_data_events
    BEGIN SELECT RAISE(ABORT, 'market_data_events is append-only'); END
    """,
    """
    CREATE TRIGGER market_data_events_no_delete BEFORE DELETE ON market_data_events
    BEGIN SELECT RAISE(ABORT, 'market_data_events is append-only'); END
    """,
    """
    CREATE TRIGGER strategy_evaluations_no_update BEFORE UPDATE ON strategy_evaluations
    BEGIN SELECT RAISE(ABORT, 'strategy_evaluations is append-only'); END
    """,
    """
    CREATE TRIGGER strategy_evaluations_no_delete BEFORE DELETE ON strategy_evaluations
    BEGIN SELECT RAISE(ABORT, 'strategy_evaluations is append-only'); END
    """,
    """
    CREATE TRIGGER trade_proposals_no_update BEFORE UPDATE ON trade_proposals
    BEGIN SELECT RAISE(ABORT, 'trade_proposals is append-only'); END
    """,
    """
    CREATE TRIGGER trade_proposals_no_delete BEFORE DELETE ON trade_proposals
    BEGIN SELECT RAISE(ABORT, 'trade_proposals is append-only'); END
    """,
    """
    CREATE TRIGGER proposal_transitions_no_update BEFORE UPDATE ON proposal_transitions
    BEGIN SELECT RAISE(ABORT, 'proposal_transitions is append-only'); END
    """,
    """
    CREATE TRIGGER proposal_transitions_no_delete BEFORE DELETE ON proposal_transitions
    BEGIN SELECT RAISE(ABORT, 'proposal_transitions is append-only'); END
    """,
)

_SCHEMA_V6_STATEMENTS = (
    """
    CREATE TABLE historical_market_contexts (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        snapshot_id TEXT NOT NULL UNIQUE,
        instrument_id TEXT NOT NULL,
        effective_at_utc TEXT NOT NULL,
        valid_until_utc TEXT NOT NULL,
        model_id TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        directional_bias TEXT NOT NULL,
        event_risk TEXT NOT NULL,
        confidence_value TEXT,
        source_signal_ids_json TEXT NOT NULL,
        reason_codes_json TEXT NOT NULL,
        provenance_json TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX historical_market_contexts_scope_time
    ON historical_market_contexts(instrument_id, effective_at_utc, valid_until_utc)
    """,
    """
    CREATE TABLE research_experiments (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        experiment_id TEXT NOT NULL UNIQUE,
        created_at_utc TEXT NOT NULL,
        dataset_id TEXT NOT NULL,
        dataset_version TEXT NOT NULL,
        dataset_sha256 TEXT NOT NULL CHECK(length(dataset_sha256) = 64),
        strategy_id TEXT NOT NULL,
        strategy_version TEXT NOT NULL,
        code_revision TEXT NOT NULL,
        replay_mode TEXT NOT NULL,
        parameters_json TEXT NOT NULL,
        execution_assumptions_json TEXT NOT NULL,
        provenance_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE research_results (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        result_id TEXT NOT NULL UNIQUE,
        experiment_id TEXT NOT NULL,
        recorded_at_utc TEXT NOT NULL,
        partition_label TEXT NOT NULL,
        candidate_status TEXT NOT NULL,
        trade_count INTEGER NOT NULL CHECK(trade_count >= 0),
        net_pnl_value TEXT NOT NULL,
        expectancy_r_value TEXT NOT NULL,
        profit_factor_value TEXT,
        max_drawdown_value TEXT NOT NULL,
        average_mfe_value TEXT,
        average_mae_value TEXT,
        uncertainty_codes_json TEXT NOT NULL,
        metrics_json TEXT NOT NULL,
        FOREIGN KEY(experiment_id) REFERENCES research_experiments(experiment_id)
    )
    """,
    """
    CREATE INDEX research_results_experiment_sequence
    ON research_results(experiment_id, sequence)
    """,
    """
    CREATE TRIGGER historical_market_contexts_no_update
    BEFORE UPDATE ON historical_market_contexts
    BEGIN SELECT RAISE(ABORT, 'historical_market_contexts is append-only'); END
    """,
    """
    CREATE TRIGGER historical_market_contexts_no_delete
    BEFORE DELETE ON historical_market_contexts
    BEGIN SELECT RAISE(ABORT, 'historical_market_contexts is append-only'); END
    """,
    """
    CREATE TRIGGER research_experiments_no_update
    BEFORE UPDATE ON research_experiments
    BEGIN SELECT RAISE(ABORT, 'research_experiments is append-only'); END
    """,
    """
    CREATE TRIGGER research_experiments_no_delete
    BEFORE DELETE ON research_experiments
    BEGIN SELECT RAISE(ABORT, 'research_experiments is append-only'); END
    """,
    """
    CREATE TRIGGER research_results_no_update
    BEFORE UPDATE ON research_results
    BEGIN SELECT RAISE(ABORT, 'research_results is append-only'); END
    """,
    """
    CREATE TRIGGER research_results_no_delete
    BEFORE DELETE ON research_results
    BEGIN SELECT RAISE(ABORT, 'research_results is append-only'); END
    """,
)

_SCHEMA_V7_STATEMENTS = (
    """
    CREATE TABLE proposal_correlations (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        correlation_id TEXT NOT NULL UNIQUE,
        proposal_id TEXT NOT NULL,
        occurred_at_utc TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        entity_id TEXT NOT NULL,
        provenance_json TEXT NOT NULL,
        FOREIGN KEY(proposal_id) REFERENCES trade_proposals(proposal_id)
    )
    """,
    """
    CREATE INDEX proposal_correlations_proposal_sequence
    ON proposal_correlations(proposal_id, sequence)
    """,
    """
    CREATE TRIGGER proposal_correlations_no_update
    BEFORE UPDATE ON proposal_correlations
    BEGIN SELECT RAISE(ABORT, 'proposal_correlations is append-only'); END
    """,
    """
    CREATE TRIGGER proposal_correlations_no_delete
    BEFORE DELETE ON proposal_correlations
    BEGIN SELECT RAISE(ABORT, 'proposal_correlations is append-only'); END
    """,
)


class SQLiteStore:
    """Local store that performs no I/O until ``initialize`` or ``connection``."""

    def __init__(self, path: Path, *, read_only: bool = False) -> None:
        self.path = Path(path)
        self._read_only = read_only

    def initialize(self) -> MigrationReport:
        if self._read_only:
            raise UnsupportedSchemaError("Read-only SQLite stores cannot initialize or migrate.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existed = self.path.exists() and self.path.stat().st_size > 0
        inspection = sqlite3.connect(self.path)
        try:
            previous_version = int(inspection.execute("PRAGMA user_version").fetchone()[0])
            user_tables = {
                str(row[0])
                for row in inspection.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                )
            }
        finally:
            inspection.close()

        if previous_version > CURRENT_SCHEMA_VERSION:
            raise UnsupportedSchemaError(
                f"Database schema {previous_version} is newer than supported "
                f"schema {CURRENT_SCHEMA_VERSION}."
            )
        if previous_version == 0 and user_tables:
            raise UnsupportedSchemaError(
                "Refusing to migrate an unversioned database containing user tables."
            )
        if previous_version == CURRENT_SCHEMA_VERSION:
            self._validate_integrity()
            self._validate_schema()
            self._enable_wal()
            return MigrationReport(previous_version, CURRENT_SCHEMA_VERSION, False)

        backup_path = self._create_backup() if existed else None
        connection = sqlite3.connect(self.path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            if previous_version == 0:
                self._apply_schema_v1(connection)
            if previous_version <= 1:
                self._apply_schema_v2(connection)
            if previous_version <= 2:
                self._apply_schema_v3(connection)
            if previous_version <= 3:
                self._apply_schema_v4(connection)
            if previous_version <= 4:
                self._apply_schema_v5(connection)
            if previous_version <= 5:
                self._apply_schema_v6(connection)
            if previous_version <= 6:
                self._apply_schema_v7(connection)
            connection.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION}")
            connection.commit()
        except Exception as exc:
            connection.rollback()
            connection.close()
            if backup_path is not None:
                shutil.copy2(backup_path, self.path)
            raise MigrationError(
                "SQLite migration failed; the previous database was restored."
                if backup_path is not None
                else "SQLite initialization failed; no previous database existed.",
                backup_path,
            ) from exc
        finally:
            if connection:
                connection.close()

        try:
            self._validate_integrity()
            self._validate_schema()
            self._enable_wal()
        except Exception as exc:
            if backup_path is not None:
                shutil.copy2(backup_path, self.path)
            raise MigrationError(
                "SQLite integrity validation failed; the previous database was restored.",
                backup_path,
            ) from exc
        return MigrationReport(
            previous_version=previous_version,
            current_version=CURRENT_SCHEMA_VERSION,
            migrated=True,
            backup_path=backup_path,
        )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        if not self.path.exists():
            raise StoreNotInitializedError("SQLite store has not been initialized.")
        if self._read_only:
            connection = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        else:
            connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            if self._read_only:
                connection.execute("PRAGMA query_only = ON")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != CURRENT_SCHEMA_VERSION:
                raise StoreNotInitializedError(
                    f"SQLite schema {version} is not initialized for version "
                    f"{CURRENT_SCHEMA_VERSION}."
                )
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _apply_schema_v1(self, connection: sqlite3.Connection) -> None:
        for statement in _SCHEMA_V1_STATEMENTS:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at_utc) VALUES (?, ?)",
            (1, _utc_now_text()),
        )

    def _apply_schema_v2(self, connection: sqlite3.Connection) -> None:
        for statement in _SCHEMA_V2_STATEMENTS:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at_utc) VALUES (?, ?)",
            (2, _utc_now_text()),
        )

    def _apply_schema_v3(self, connection: sqlite3.Connection) -> None:
        for statement in _SCHEMA_V3_STATEMENTS:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at_utc) VALUES (?, ?)",
            (3, _utc_now_text()),
        )

    def _apply_schema_v4(self, connection: sqlite3.Connection) -> None:
        for statement in _SCHEMA_V4_STATEMENTS:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at_utc) VALUES (?, ?)",
            (4, _utc_now_text()),
        )

    def _apply_schema_v5(self, connection: sqlite3.Connection) -> None:
        for statement in _SCHEMA_V5_STATEMENTS:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at_utc) VALUES (?, ?)",
            (5, _utc_now_text()),
        )

    def _apply_schema_v6(self, connection: sqlite3.Connection) -> None:
        for statement in _SCHEMA_V6_STATEMENTS:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at_utc) VALUES (?, ?)",
            (6, _utc_now_text()),
        )

    def _apply_schema_v7(self, connection: sqlite3.Connection) -> None:
        for statement in _SCHEMA_V7_STATEMENTS:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at_utc) VALUES (?, ?)",
            (7, _utc_now_text()),
        )

    def _create_backup(self) -> Path:
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup_path = self.path.with_name(f"{self.path.name}.backup-{timestamp}")
        # SQLite's backup API produces a transactionally consistent copy even
        # while the source database uses WAL.  Copying only the main file can
        # silently omit committed pages that still live in the WAL sidecar.
        source = sqlite3.connect(self.path)
        destination = sqlite3.connect(backup_path)
        try:
            source.backup(destination)
            destination.commit()
        finally:
            destination.close()
            source.close()
        return backup_path

    def _validate_integrity(self) -> None:
        connection = sqlite3.connect(self.path)
        try:
            result = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
        finally:
            connection.close()
        if result.lower() != "ok":
            raise MigrationError("SQLite integrity check failed.", None)

    def _enable_wal(self) -> None:
        connection = sqlite3.connect(self.path)
        try:
            mode = str(connection.execute("PRAGMA journal_mode = WAL").fetchone()[0])
        finally:
            connection.close()
        if mode.lower() != "wal":
            raise MigrationError("SQLite WAL mode could not be enabled.", None)

    def _validate_schema(self) -> None:
        connection = sqlite3.connect(self.path)
        try:
            tables = {
                str(row[0])
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            triggers = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'trigger'"
                )
            }
            migration = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        except sqlite3.DatabaseError as exc:
            raise MigrationError("SQLite schema validation failed.", None) from exc
        finally:
            connection.close()
        required_tables = {
            "schema_migrations",
            "journal_events",
            "paper_session_snapshots",
            "market_ai_analyses",
            "market_facts",
            "market_candles",
            "market_data_events",
            "strategy_evaluations",
            "trade_proposals",
            "proposal_transitions",
            "proposal_correlations",
            "historical_market_contexts",
            "research_experiments",
            "research_results",
        }
        required_triggers = {
            "journal_events_no_update",
            "journal_events_no_delete",
            "paper_session_snapshots_no_update",
            "paper_session_snapshots_no_delete",
            "market_ai_analyses_no_update",
            "market_ai_analyses_no_delete",
            "market_facts_no_update",
            "market_facts_no_delete",
            "market_candles_no_update",
            "market_candles_no_delete",
            "market_data_events_no_update",
            "market_data_events_no_delete",
            "strategy_evaluations_no_update",
            "strategy_evaluations_no_delete",
            "trade_proposals_no_update",
            "trade_proposals_no_delete",
            "proposal_transitions_no_update",
            "proposal_transitions_no_delete",
            "proposal_correlations_no_update",
            "proposal_correlations_no_delete",
            "historical_market_contexts_no_update",
            "historical_market_contexts_no_delete",
            "research_experiments_no_update",
            "research_experiments_no_delete",
            "research_results_no_update",
            "research_results_no_delete",
        }
        if not required_tables.issubset(tables) or not required_triggers.issubset(triggers):
            raise MigrationError("SQLite schema objects are incomplete.", None)
        if migration is None or migration[0] != CURRENT_SCHEMA_VERSION:
            raise MigrationError("SQLite migration history is inconsistent.", None)


def _utc_now_text() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")
