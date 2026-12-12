import argparse

import trading_ig_assistant.main as main_module
from trading_ig_assistant.adapters.ig_rest import IGSession


def test_main_without_arguments_launches_gui(monkeypatch) -> None:
    called = {}

    def fake_launch_gui(_args: argparse.Namespace) -> int:
        called["gui"] = True
        return 0

    monkeypatch.setattr(main_module, "launch_gui", fake_launch_gui)

    assert main_module.main([]) == 0
    assert called["gui"] is True


def test_main_help_still_prints_usage(capsys) -> None:
    try:
        main_module.main(["--help"])
    except SystemExit as exc:
        assert exc.code == 0

    captured = capsys.readouterr()
    assert "check-ig-connectivity" in captured.out
    assert "discover-products" in captured.out
    assert "stream-market" in captured.out
    assert "export-technical-validation" in captured.out
    assert "gui" in captured.out


def test_gui_parser_keeps_legacy_default_and_accepts_v2() -> None:
    parser = main_module.build_parser()

    assert parser.parse_args(["gui"]).ui == "legacy"
    assert parser.parse_args(["gui", "--ui", "v2"]).ui == "v2"
    assert not parser.parse_args(["gui", "--ui", "v2"]).enable_live_manual
    assert parser.parse_args(["gui", "--ui", "v2", "--enable-live-manual"]).enable_live_manual
    assert not parser.parse_args(["gui", "--ui", "v2"]).enable_x_watch


def test_live_manual_flag_requires_v2(capsys) -> None:
    assert main_module.main(["gui", "--enable-live-manual"]) == 2
    assert "requires --ui v2" in capsys.readouterr().err


def test_direct_x_watch_requires_explicit_token(monkeypatch, capsys) -> None:
    monkeypatch.delenv("TRADINGIG_X_BEARER_TOKEN", raising=False)
    assert main_module.main(["gui", "--ui", "v2", "--enable-x-watch"]) == 2
    assert "requires TRADINGIG_X_BEARER_TOKEN" in capsys.readouterr().err


def test_technical_validation_export_parser_requires_new_output_directory(tmp_path) -> None:
    args = main_module.build_parser().parse_args(
        [
            "export-technical-validation",
            "--database",
            str(tmp_path / "journal.sqlite"),
            "--output",
            str(tmp_path / "rooms-bundle"),
        ]
    )

    assert args.database == tmp_path / "journal.sqlite"
    assert args.output == tmp_path / "rooms-bundle"
    assert args.func is main_module.export_technical_validation


def test_stream_market_redacts_account_and_secrets(monkeypatch, capsys) -> None:
    class FakeRestAdapter:
        def __init__(self, environment, read_only=True):
            self.environment = environment
            self.read_only = read_only

        def login(self, credentials):
            assert credentials.username == "user"
            assert credentials.password.reveal() == "pass123"
            assert credentials.api_key.reveal() == "key123"
            return IGSession(
                cst="secret-cst",
                security_token="secret-xst",
                current_account_id="ABCDEF1234",
                lightstreamer_endpoint="https://stream.example",
            )

        def logout(self):
            return None

    class FakeStreamingAdapter:
        def __init__(self, session, account_id, event_sink):
            self.event_sink = event_sink

        def start(self):
            self.event_sink.on_stream_status("CONNECTED:WS-STREAMING")

        def stop(self):
            self.event_sink.on_stream_status("DISCONNECTED")

        def subscribe_quote(self, epic, *, spec):
            self.event_sink.on_stream_status(f"SUBSCRIBED:{spec.name}")
            self.event_sink.on_quote(
                type(
                    "QuoteLike",
                    (),
                    {
                        "raw": {
                            "ACCOUNT": "ABCDEF1234",
                            "API_KEY": "key123",
                            "BID": "100.1",
                        }
                    },
                )()
            )

        def subscribe_chart(self, epic, scale="1MINUTE", *, spec):
            self.event_sink.on_stream_status(f"SUBSCRIBED:{spec.name}")

    monkeypatch.setattr(main_module, "IGRestAdapter", FakeRestAdapter)
    monkeypatch.setattr(main_module, "IGStreamingAdapter", FakeStreamingAdapter)
    monkeypatch.setenv("TRADING_IG_PASSWORD", "pass123")
    monkeypatch.setenv("TRADING_IG_API_KEY", "key123")

    exit_code = main_module.main(
        [
            "stream-market",
            "--environment",
            "live",
            "--username",
            "user",
            "--epic",
            "IX.D.TEST.IP",
            "--duration",
            "0",
        ]
    )

    assert exit_code == 0
    captured = capsys.readouterr()
    assert "ABCDEF1234" not in captured.out
    assert "key123" not in captured.out
    assert "pass123" not in captured.out
    assert "AB...34" in captured.out
    assert "First update received: yes" in captured.out


def test_history_market_reports_fallback_attempts(monkeypatch, capsys) -> None:
    class FakeRestAdapter:
        def __init__(self, environment, read_only=True):
            self.environment = environment
            self.read_only = read_only
            self.calls = []

        def login(self, credentials):
            return IGSession(
                cst="secret-cst",
                security_token="secret-xst",
                current_account_id="ABCDEF1234",
                lightstreamer_endpoint="https://stream.example",
            )

        def get_prices(
            self,
            epic,
            *,
            resolution=None,
            max_points=None,
            start_time=None,
            end_time=None,
        ):
            self.calls.append((epic, resolution, max_points))
            if max_points == 5000:
                raise RuntimeError(
                    "HTTP 403 {'errorCode': "
                    "'error.public-api.exceeded-account-historical-data-allowance'}"
                )
            return type("Series", (), {"prices": [{"snapshotTime": "2026/05/07 10:00:00"}]})()

        def logout(self):
            return None

    monkeypatch.setattr(main_module, "IGRestAdapter", FakeRestAdapter)
    monkeypatch.setenv("TRADING_IG_PASSWORD", "pass123")
    monkeypatch.setenv("TRADING_IG_API_KEY", "key123")

    exit_code = main_module.main(
        [
            "history-market",
            "--environment",
            "live",
            "--username",
            "user",
            "--epic",
            "IX.D.TEST.IP",
            "--resolution",
            "MINUTE_5",
            "--max-points",
            "5000",
            "--fallback-ladder",
        ]
    )

    assert exit_code == 0
    captured = capsys.readouterr()
    assert "Requested max_points: 5000" in captured.out
    assert "Attempt 5000: failed" in captured.out
    assert "Final selected max_points:" in captured.out


def test_history_market_accepts_multiple_epics(monkeypatch, capsys) -> None:
    class FakeRestAdapter:
        def __init__(self, environment, read_only=True):
            self.environment = environment
            self.read_only = read_only

        def login(self, credentials):
            return IGSession(
                cst="secret-cst",
                security_token="secret-xst",
                current_account_id="ABCDEF1234",
                lightstreamer_endpoint="https://stream.example",
            )

        def get_prices(
            self,
            epic,
            *,
            resolution=None,
            max_points=None,
            start_time=None,
            end_time=None,
        ):
            return type(
                "Series",
                (),
                {
                    "prices": [
                        {
                            "snapshotTime": "2026/05/07 10:00:00",
                        }
                    ]
                },
            )()

        def logout(self):
            return None

    monkeypatch.setattr(main_module, "IGRestAdapter", FakeRestAdapter)
    monkeypatch.setenv("TRADING_IG_PASSWORD", "pass123")
    monkeypatch.setenv("TRADING_IG_API_KEY", "key123")

    exit_code = main_module.main(
        [
            "history-market",
            "--environment",
            "live",
            "--username",
            "user",
            "--epic",
            "IX.D.TEST.ONE",
            "--epic",
            "IX.D.TEST.TWO",
            "--resolution",
            "MINUTE_5",
            "--max-points",
            "120",
        ]
    )

    assert exit_code == 0
    captured = capsys.readouterr()
    assert "Epic: IX.D.TEST.ONE" in captured.out
    assert "Epic: IX.D.TEST.TWO" in captured.out


def test_history_market_can_switch_account(monkeypatch, capsys) -> None:
    class FakeRestAdapter:
        def __init__(self, environment, read_only=True):
            self.environment = environment
            self.read_only = read_only
            self.session = None

        def login(self, credentials):
            self.session = IGSession(
                cst="secret-cst",
                security_token="secret-xst",
                current_account_id="ABCDEF1234",
                lightstreamer_endpoint="https://stream.example",
            )
            return self.session

        def get_accounts(self):
            return [
                type(
                    "AccountLike",
                    (),
                    {
                        "account_id": "ABCDEF1234",
                        "account_name": "Primary",
                        "account_type": "CFD",
                        "currency": "EUR",
                        "preferred": True,
                    },
                )(),
                type(
                    "AccountLike",
                    (),
                    {
                        "account_id": "UVWXYZ9876",
                        "account_name": "Secondary",
                        "account_type": "CFD",
                        "currency": "USD",
                        "preferred": False,
                    },
                )(),
            ]

        def switch_account(self, account_id, set_default=False):
            self.session = IGSession(
                cst="secret-cst",
                security_token="secret-xst",
                current_account_id=account_id,
                lightstreamer_endpoint="https://stream.example",
            )
            return self.session

        def get_prices(self, epic, **kwargs):
            return type(
                "Series",
                (),
                {
                    "prices": [
                        {
                            "snapshotTime": "2026/05/07 10:00:00",
                        }
                    ]
                },
            )()

        def logout(self):
            return None

    monkeypatch.setattr(main_module, "IGRestAdapter", FakeRestAdapter)
    monkeypatch.setenv("TRADING_IG_PASSWORD", "pass123")
    monkeypatch.setenv("TRADING_IG_API_KEY", "key123")

    exit_code = main_module.main(
        [
            "history-market",
            "--environment",
            "live",
            "--username",
            "user",
            "--account-id",
            "UVWXYZ9876",
            "--epic",
            "IX.D.TEST.ONE",
            "--resolution",
            "MINUTE_5",
            "--max-points",
            "120",
        ]
    )

    assert exit_code == 0
    captured = capsys.readouterr()
    assert "Accounts:" in captured.out
    assert "UV...76" in captured.out
    assert "Selected account: UV...76" in captured.out
    assert "UVWXYZ9876" not in captured.out
    assert "preferred=yes" in captured.out


def test_history_smoke_stops_after_allowance_error(monkeypatch, capsys) -> None:
    class FakeRestAdapter:
        def __init__(self, environment, read_only=True):
            self.environment = environment
            self.read_only = read_only

        def login(self, credentials):
            return IGSession(
                cst="secret-cst",
                security_token="secret-xst",
                current_account_id="ABCDEF1234",
                lightstreamer_endpoint="https://stream.example",
            )

        def get_accounts(self):
            return []

        def get_prices(self, epic, **kwargs):
            raise RuntimeError(
                "HTTP 403 {'errorCode': "
                "'error.public-api.exceeded-account-historical-data-allowance'}"
            )

        def logout(self):
            return None

    monkeypatch.setattr(main_module, "IGRestAdapter", FakeRestAdapter)
    monkeypatch.setenv("TRADING_IG_PASSWORD", "pass123")
    monkeypatch.setenv("TRADING_IG_API_KEY", "key123")

    exit_code = main_module.main(
        [
            "history-smoke",
            "--environment",
            "live",
            "--username",
            "user",
            "--epic",
            "IX.D.TEST.ONE",
        ]
    )

    assert exit_code == 1
    captured = capsys.readouterr()
    assert "Selected account: AB...34" in captured.out
    assert "Allowance status: blocked for this account" in captured.out
    assert "ABCDEF1234" not in captured.out
    assert "pass123" not in captured.out
