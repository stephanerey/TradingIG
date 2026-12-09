import csv
import io
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant import main as main_module
from trading_ig_assistant.app.config import AppConfig, IGEnvironment, save_config
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis, opaque_ig_account_ref
from trading_ig_assistant.persistence.repositories import MarketCandleRepository, MarketCandleScope
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_watch_service import MarketWatchService

_START = datetime(2026, 6, 15, 10, tzinfo=UTC)
_MINUTE = timedelta(minutes=1)
_EPIC = "IX.D.CAC.IMF.IP"
_ACCOUNT = "TEST-LOCAL-SELECTED-ACCOUNT"


def _block_live_services(monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("This offline command must not reach network services")

    monkeypatch.setattr(main_module, "configure_logging", lambda: None)
    monkeypatch.setattr(main_module, "load_read_only_runtime", forbidden)
    monkeypatch.setattr(main_module, "IGRestAdapter", forbidden)
    monkeypatch.setattr(main_module, "IGStreamingAdapter", forbidden)
    monkeypatch.setattr(MarketWatchService, "collect", forbidden)


def _argv(config, database, *, epic=_EPIC, mode="demo", basis="mid"):
    return [
        "replay-economics",
        "--config",
        str(config),
        "--database",
        str(database),
        "--market",
        "FRANCE_40",
        "--epic",
        epic,
        "--environment",
        mode,
        "--price-basis",
        basis,
        "--start",
        "2026-06-15T10:00:00Z",
        "--end",
        "2026-06-15T11:10:00Z",
        "--currency",
        "EUR",
        "--initial-equity",
        "10000",
        "--cash-per-point",
        "1",
        "--spread-points",
        "0.02",
        "--fee-per-unit-per-side",
        "0.01",
        "--slippage-points-per-side",
        "0.01",
        "--train-points",
        "24",
        "--validation-points",
        "6",
    ]


def _write_config(path):
    config = AppConfig()
    config.connection_profiles[IGEnvironment.DEMO] = replace(
        config.connection_profiles[IGEnvironment.DEMO], selected_account_id=_ACCOUNT
    )
    save_config(config, path)


def test_cli_example_works_offline_on_windows_console_and_is_reproducible(monkeypatch):
    _block_live_services(monkeypatch)
    outputs = []
    for _ in range(2):
        sink = io.BytesIO()
        out = io.TextIOWrapper(sink, encoding="cp1252")
        with redirect_stdout(out):
            assert main_module.main(["replay-economics", "--example"]) == 0
        out.flush()
        outputs.append(sink.getvalue().decode("cp1252"))
    first, second = outputs
    assert first == second
    assert "Données fictives" in first
    assert "Partition chronologique de test : 92 bougies" in first
    assert "SHA-256" in first
    assert "10000.00 EUR de capital" in first
    assert "Technique + calendrier + actualité" in first
    rows = [line for line in first.splitlines() if line.startswith("Technique") and " | " in line]
    assert len(rows) == 3
    assert all(int(row.split("|")[3].strip()) > 0 for row in rows)


def test_cli_rejects_epic_alias_and_missing_database_without_writes(tmp_path, monkeypatch, capsys):
    _block_live_services(monkeypatch)
    config, database = tmp_path / "conf.json", tmp_path / "unknown.sqlite"
    _write_config(config)

    assert main_module.main(_argv(config, database, epic="IX.D.CAC.OPTCALL2.IP")) == 1
    assert "référence approuvée" in capsys.readouterr().err
    assert main_module.main(_argv(config, database)) == 1
    assert not database.exists()
    err = capsys.readouterr().err
    assert "Base locale inaccessible" in err
    assert _ACCOUNT not in err
    assert str(tmp_path) not in err


def test_cli_replays_exact_local_series_in_read_only_mode(tmp_path, monkeypatch, capsys):
    _block_live_services(monkeypatch)
    config, database = tmp_path / "conf.json", tmp_path / "historique.sqlite"
    _write_config(config)
    store = SQLiteStore(database)
    store.initialize()
    scope = MarketCandleScope(
        "demo",
        opaque_ig_account_ref(_ACCOUNT),
        _EPIC,
        ChartPriceBasis.MID,
    )
    repository = MarketCandleRepository(store)
    for index in range(70):
        timestamp = _START + index * _MINUTE
        price = Decimal("100") + index * Decimal("0.10")
        repository.append_closed(
            scope,
            Candle(
                timestamp=timestamp,
                open=price,
                high=price + Decimal("0.80"),
                low=price - Decimal("0.70"),
                close=price + Decimal("0.10"),
                volume=None,
            ),
            ingested_at_utc=timestamp + _MINUTE + timedelta(milliseconds=50),
        )
    before = database.read_bytes()

    assert main_module.main(_argv(config, database)) == 0
    captured = capsys.readouterr()
    assert "FRANCE_40 · IX.D.CAC.IMF.IP · DEMO · M1 · MID" in captured.out
    assert "Partition chronologique de test : 40 bougies" in captured.out
    assert "calendrier indisponible" in captured.out
    assert _ACCOUNT not in captured.out
    assert opaque_ig_account_ref(_ACCOUNT) not in captured.out
    assert str(tmp_path) not in captured.out
    assert database.read_bytes() == before

    assert main_module.main(_argv(config, database, basis="bid")) == 1
    assert "Aucune bougie STREAM attestée" in capsys.readouterr().err
    assert database.read_bytes() == before


def test_cli_post_mortem_displays_divergences_and_exports_only_simulated_facts(
    tmp_path, monkeypatch, capsys
):
    _block_live_services(monkeypatch)
    destination = tmp_path / "post_mortem.csv"

    assert (
        main_module.main(
            [
                "replay-economics",
                "--example",
                "--post-mortem",
                "--post-mortem-csv",
                str(destination),
            ]
        )
        == 0
    )
    displayed = capsys.readouterr().out
    assert "Post-mortem de la simulation" in displayed
    assert "avec un écart entre variantes" in displayed
    assert "temporisation calendrier" in displayed
    assert "conditions d'entrée remplies" in displayed
    assert "commissions" in displayed
    assert "Export post-mortem CSV écrit." in displayed
    assert _ACCOUNT not in displayed
    assert str(tmp_path) not in displayed

    before = destination.read_bytes()
    assert before.startswith(b"\xef\xbb\xbf")
    with destination.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter=";"))
    assert len(rows) == 92 * 3
    assert len({row["signal_ref"] for row in rows}) == 92
    assert {row["synthetic"] for row in rows} == {"1"}
    assert {row["partition"] for row in rows} == {"test"}
    assert {row["price_basis"] for row in rows} == {"mid"}
    assert all(len(row["dataset_sha256"]) == len(row["signal_ref"]) == 64 for row in rows)
    closed = [row for row in rows if row["status"] == "executed"]
    assert closed
    assert all(
        row["opened_at_utc"] and row["net_pnl"] and row["entry_delay_seconds"] for row in closed
    )
    assert all(not row["net_pnl"] for row in rows if row["status"] != "executed")
    assert any(row["reasons"] == "POSITION_ALREADY_OPEN" for row in rows)
    assert b"account_ref" not in before and b"position_id" not in before
    assert _ACCOUNT.encode() not in before
    assert b"https://" not in before

    assert (
        main_module.main(["replay-economics", "--example", "--post-mortem-csv", str(destination)])
        == 1
    )
    assert "existe déjà" in capsys.readouterr().err
    assert destination.read_bytes() == before


def test_cli_csv_neutralizes_formulas_without_reformatting_signed_numbers():
    from trading_ig_assistant.app.replay_economics_cli import _safe_csv_cell

    assert _safe_csv_cell("  =SOMME(1)") == "'  =SOMME(1)"
    assert _safe_csv_cell("\t@SOMME(1)") == "'\t@SOMME(1)"
    assert _safe_csv_cell("\ufeff\x00+SOMME(1)") == "'\ufeff\x00+SOMME(1)"
    assert _safe_csv_cell(Decimal("-12.50")) == Decimal("-12.50")
    assert _safe_csv_cell(None) is None


def test_cli_capacity_example_reports_cap_refusals_offline(tmp_path, monkeypatch, capsys):
    _block_live_services(monkeypatch)
    assert main_module.main(["replay-economics", "--capacity-example"]) == 0
    captured = capsys.readouterr()
    assert "Portefeuille en simulation locale · Données fictives" in captured.out
    assert "Capital initial 10000.00 EUR" in captured.out
    rows = [line for line in captured.out.splitlines() if line[:3] in {"1 |", "2 |", "3 |"}]
    assert len(rows) == 3
    cap_two = captured.out.split("\n2 | ", 1)[1].split("\n3 | ", 1)[0]
    assert "France 40 · entrée à" in cap_two
    assert "Allemagne 40 · entrée à" in cap_two
    assert "clôture à 10:05:00 UTC (objectif)" in cap_two
    assert "US Tech 100 · plafond global atteint à 10:02:00 UTC" in cap_two
    assert "2/2 places occupées" in cap_two

    destination = tmp_path / "report.csv"
    assert (
        main_module.main(
            ["replay-economics", "--capacity-example", "--post-mortem-csv", str(destination)]
        )
        == 1
    )
    assert "s'utilise seul" in capsys.readouterr().err
    assert not destination.exists()
