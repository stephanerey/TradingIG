"""Les intervalles sans preuve ne comptent jamais comme disponibilité."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Record
from unittest.mock import Mock

from trading_ig_assistant.v2.observability import ObservedReadiness


def test_observed_authority_separate_from_connection_and_per_contract_capacity():
    start = datetime(2026, 12, 24, 10, tzinfo=UTC)
    a, b = Record(epic="A", qualified=True), Record(epic="B", qualified=False)
    desk = Record(scope="demo", connected=True, account=Record(confirmed=True), log=Mock())
    data = Record(authorized=False, contracts=[a, b])
    watch = ObservedReadiness()

    def sample(seconds):
        return watch.sample(desk, data, start + timedelta(seconds=seconds))

    sample(0)
    sample(3)
    data.authorized = True
    sample(4)
    sample(6)
    b.qualified = True
    sample(7)
    sample(8)
    sample(60)
    data.authorized = False
    sample(61)
    assert sample(62) == {
        "connexion": "00:00:10",
        "compte": "00:00:04",
        "A": "00:00:04",
        "B": "00:00:01",
    }
    assert desk.log.append.call_count == 5
    desk.connected = False
    sample(63)
    assert desk.log.append.call_args.kwargs["available"] == []
