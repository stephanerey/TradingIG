"""Fictional M5 candidates, received opinions, and common event suspensions."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from trading_ig_assistant.services.demo_calendar import Protection
from trading_ig_assistant.services.intraday_context import Bias
from trading_ig_assistant.services.intraday_engine import Context, IntradayEngine, Quote
from trading_ig_assistant.services.intraday_signal import Setup

EPIC = "CS.D.CFEGOLD.CEF.IP"
BASE = datetime(2026, 12, 21, 9, tzinfo=UTC)
MIN = timedelta(minutes=1)
NEWS = Bias(
    EPIC,
    1,
    BASE,
    BASE + MIN,
    BASE + 5 * MIN,
    5,
    ("source-test",),
    "Annonce de test",
    "Annulation de la mesure",
    "QUALIFIED",
)
HOLD = Protection(
    "fixture",
    "SPOT_GOLD",
    BASE,
    BASE + 5 * MIN,
    "Suspension fictive",
    BASE + MIN,
    sides=("buy",),
)


def _candidate(engine, sign, offset=0):
    closed = BASE + offset * MIN
    at = closed + 2 * MIN
    engine.tracks[EPIC].pending[5] = Setup(
        EPIC,
        closed,
        at - timedelta(seconds=1),
        closed + 5 * MIN,
        sign,
        "trend_follow",
        D("99.5"),
        D("100.5"),
        D(2),
        D(4),
    )
    engine.quote(Quote(EPIC, D(100), D(101), at, at))
    return {r["lane"]: r for r in engine.records if r["event"] == "candidate" and r["utc"] == at}


@pytest.mark.parametrize("sign", [1, -1])
def test_opposition_delays_only_assisted_entry_and_requires_a_new_m5_close(sign):
    engine = IntradayEngine()
    bias = replace(NEWS, side=-sign)
    engine.context(Context(EPIC, bias.received, bias))
    first = _candidate(engine, sign)
    assert first["D"]["action"] == "enter"
    decision = first["GPT"]
    assert decision["before"] == "enter" and decision["action"].startswith("Opposition")
    assert decision["changed"] and decision["covered"] and decision["sources"] == bias.sources
    assert decision["advice_received"] == bias.received
    assert (EPIC, "GPT") not in engine.opened
    assert engine.opened[EPIC, "D"].sign == sign
    # The next close equals the expiry. The later quote does not refresh it.
    second = _candidate(engine, sign, 5)
    assert "après report" in second["GPT"]["action"] and not second["GPT"]["covered"]
    assert (EPIC, "GPT") not in engine.opened
    third = _candidate(engine, sign, 10)
    assert third["GPT"]["action"] == "enter" and not third["GPT"]["changed"]
    assert third["D"]["action"] == "occupied"
    assert engine.opened[EPIC, "GPT"].sign == engine.opened[EPIC, "D"].sign == sign
    assert not any(r["event"] == "exit" for r in engine.records)


@pytest.mark.parametrize("sign", [1, -1])
def test_unseen_until_expiry_does_not_veto_or_extend_a_two_minute_opinion(sign):
    engine = IntradayEngine()
    bias = replace(NEWS, side=-sign, horizon=2, expires=BASE + 2 * MIN)
    engine.context(Context(EPIC, bias.received, bias, quota="épuisé"))
    result = _candidate(engine, sign)
    assert not result["GPT"]["covered"] and not result["GPT"]["changed"]
    assert result["GPT"]["quota"] == "épuisé"
    assert result["GPT"]["action"] == result["D"]["action"] == "enter"
    assert engine.tracks[EPIC].assisted == "Technique seule"


@pytest.mark.parametrize("sign", [1, -1])
def test_favorable_bias_cannot_increase_risk_and_an_opposite_bias_cannot_reverse(sign):
    engine = IntradayEngine()
    engine.context(Context(EPIC, NEWS.received, replace(NEWS, side=sign)))
    first = _candidate(engine, sign)
    assert first["GPT"]["covered"] and not first["GPT"]["changed"]
    for field in ("entry", "stop", "target", "deadline", "sign"):
        assert first["GPT"][field] == first["D"][field]
    start = engine.opened[EPIC, "GPT"]
    opposite = replace(
        NEWS, side=-sign, as_of=BASE + 5 * MIN, received=BASE + 6 * MIN, expires=BASE + 10 * MIN
    )
    engine.context(Context(EPIC, opposite.received, opposite))
    second = _candidate(engine, -sign, 5)
    assert second["GPT"]["action"] == "occupied" and not second["GPT"]["changed"]
    engine.advance(opposite.expires)
    assert engine.opened[EPIC, "GPT"] is start and start.sign == sign
    assert not any(r["event"] == "exit" for r in engine.records)


@pytest.mark.parametrize("sign,side", [(1, "buy"), (-1, "sell")])
def test_common_protection_precedes_advice_and_release_requires_a_fresh_signal(sign, side):
    engine = IntradayEngine()
    hold = replace(HOLD, sides=(side,))
    engine.context(Context(EPIC, hold.received, replace(NEWS, side=sign), holds=(hold,)))
    first = _candidate(engine, sign)
    for lane in ("B", "D", "GPT", "eurB", "eurD", "eurGPT", "syncB", "syncD"):
        assert hold.title in first[lane]["action"] and hold.end.isoformat() in first[lane]["action"]
        assert not first[lane]["changed"]
    assert not engine.opened
    engine.context(Context(EPIC, hold.end))
    second = _candidate(engine, sign, 5)
    assert "après suspension" in second["D"]["action"] and not engine.opened
    third = _candidate(engine, sign, 10)
    assert third["D"]["action"] == third["GPT"]["action"] == "enter"
    assert engine.opened[EPIC, "GPT"].sign == engine.opened[EPIC, "D"].sign == sign


@pytest.mark.parametrize("hold", [HOLD, replace(HOLD, market="FRANCE_40", sides=("sell",))])
def test_unrelated_market_or_direction_is_outside_the_suspension(hold):
    engine = IntradayEngine()
    engine.context(Context(EPIC, hold.received, holds=(hold,)))
    result = _candidate(engine, -1)
    assert result["D"]["action"] == result["GPT"]["action"] == "enter"
