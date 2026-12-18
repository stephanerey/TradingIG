"""Two independent observations, no execution candidate or live catalogue."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.app.projections.plan_evidence import contract_gaps, scanner_geometry
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerSignalVM
from trading_ig_assistant.domain.market_plans import ContractTerms
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.ui.pages.plan_evidence import qualification_text, scanner_text

FR = "IX.D.CAC.IMF.IP"
IEN = "IX.D.NASDAQ.IEN.IP"
T = datetime(2026, 12, 17, 21, 52, tzinfo=UTC)


def test_december_17_france_sell_costs_are_visible_even_without_a_candidate():
    atr = D("1.000857921909844290650837399")
    price = D("8067.60")
    when = T + timedelta(seconds=3)
    signal = ScannerSignalVM(
        "one", FR, "pullback", "sell", "ready", price - atr / 10, price + atr / 10,
        price + atr, price - 2 * atr, None, None, (("atr", atr),), (), (),
        T, T + timedelta(minutes=5),
        ("execution_price_scale:verified", "product_spread:4.0", "round_trip_fee_points:0"),
    )
    quote_time = T + timedelta(minutes=1)
    row = ScannerMarketRowVM(
        "FRANCE_40", FR, "France", "indices", D("8068.50"), D("8072.50"), None, None,
        DataProvenance("test", quote_time, quote_time, "FR", Availability.READY),
        D(100), D(50), "sell", "watch", 108, 24, (), when, (signal,),
        selected_signal_id="one", ranking_score=D("72.06"),
    )
    geometry = scanner_geometry(row)
    assert round(geometry.gross, 6) == D("1.901630")
    assert round(geometry.after_fees, 6) == D("-2.098370")
    text = scanner_text(row, quote_time, False)
    assert "72,06" in text and "cible non rentable" in text and "-2,098370" in text
    assert "8067,499914" in text and "8065,598284" in text
    assert "52:03" in text and "53:00" in text and "52:00" in text
    assert "ATR M1 1,000858" in text and "limite ASK 8069,598284" in text
    assert "stop ASK 8072,600858" in text and "Entrée BID 8067,499914" in text


def test_nasdaq_ien_unknown_native_currency_cannot_be_priced_from_the_name():
    terms = ContractTerms(
        IEN, ProductType.CASH_OR_DFB, currency="USD", conversion_currency="EUR",
        qualification_issue="CFD_CURRENCY_UNVERIFIED",
        missing_field="instrument.currencies[].isDefault",
    )
    assert contract_gaps(terms)[0] == terms.missing_field
    text = qualification_text(terms, False)
    assert "isDefault" in text and "change non certifiable" in text and "commission" in text
    assert "0,00" not in text
