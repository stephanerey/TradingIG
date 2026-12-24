"""Display-only studies for the current chart, separate from Scanner evidence."""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerSignalVM
from trading_ig_assistant.domain.analysis import DataState, IndicatorInput
from trading_ig_assistant.services.indicator_service import recent_levels
from trading_ig_assistant.ui.chart_view import ChartOverlayLevel

# The minimum counts follow indicator_service (Wilder RSI needs one extra close).
_STUDIES = {
    "ema9": ("EMA 9", 9),
    "ema21": ("EMA 21", 21),
    "levels": ("S/R 20", 20),
    "rsi": ("RSI 14", 15),
    "atr": ("ATR 14", 14),
    "macd": ("MACD 12/26/9", 34),
}
_LEVELS = ("entry", "invalidation", "target", "stop")
_DEFAULTS = ("ema9", "ema21", "rsi", *_LEVELS)


def signal_scope(signal: ScannerSignalVM) -> tuple[str, str]:
    def field(name):
        values = {s[len(name):] for s in signal.provenance if s.startswith(name)}
        return next(iter(values)).upper() if len(values) == 1 else "—"
    return field("timeframe:"), field("price_basis:")


def next_m1_close(signal: ScannerSignalVM) -> datetime | None:
    if signal_scope(signal)[0] == "M1" and signal.side in ("buy", "sell"):
        return signal.generated_at_utc + timedelta(minutes=1)
    return None


def signal_caption(signal: ScannerSignalVM, now: datetime, french: bool) -> str:
    strategy = {
        "trend_follow": "Tendance" if french else "Trend",
        "pullback": "Repli" if french else "Pullback",
        "breakout": "Cassure" if french else "Breakout",
    }.get(signal.strategy_id, signal.strategy_id)
    if signal.side == "sell":
        direction = "Vente" if french else "Sell"
    elif signal.side == "buy":
        direction = "Achat" if french else "Buy"
    else:
        direction = "Sans direction" if french else "No direction"
    unit, basis = signal_scope(signal)
    instant = signal.generated_at_utc.strftime("%H:%M UTC")
    if now >= signal.valid_until_utc:
        state = "Historique · expiré" if french else "History · expired"
    elif signal.data_state != DataState.READY or signal.generated_at_utc > now:
        state = "Incomplet" if french else "Incomplete"
    elif signal.side not in ("buy", "sell"):
        # READY means that the calculation succeeded, including a flat result.
        result = "Aucun signal" if french else "No signal"
        return f"{strategy} · {result} · {unit}/{basis} · {instant}"
    elif (next_close := next_m1_close(signal)) is not None and now >= next_close:
        state = "Nouvelle clôture attendue" if french else "Awaiting next close"
    else:
        state = "Détecté" if french else "Detected"
    return f"{strategy} · {direction} · {unit}/{basis} · {instant} · {state}"


def closed_count(count: int, french: bool) -> str:
    if french:
        return "1 bougie clôturée" if count == 1 else f"{count} bougies clôturées"
    return "1 closed bar" if count == 1 else f"{count} closed bars"


def scanner_history_caption(
    row: ScannerMarketRowVM, signal: ScannerSignalVM, french: bool,
) -> str:
    unit, basis = signal_scope(signal)
    label = f"Scanner {unit}/{basis} · {closed_count(row.observed_candles, french)}"
    sources = {
        source for tag in signal.provenance if tag.startswith("source:chart:")
        for source in tag.split(":")[2].split("+")
    }
    if "CACHE" in sources:
        label += " (historique inclus)" if french else " (includes history)"
    return label


def no_signal(row: ScannerMarketRowVM | None, french: bool) -> str:
    if row is None:
        return ("Signal indisponible pour ce contrat" if french
                else "Signal unavailable for this contract")
    if row.observed_candles < row.required_candles:
        label = "Historique en cours" if french else "Loading history"
        return f"{label} · {row.observed_candles}/{row.required_candles} M1"
    if "ANALYSIS_PENDING" in row.reason_codes:
        return "Calcul en cours" if french else "Calculating"
    if any(s.data_state != DataState.READY for s in row.strategy_signals):
        return "Données techniques incomplètes" if french else "Technical data incomplete"
    return ("Aucune direction sur les dernières bougies" if french
            else "No direction on recent candles")


def chart_levels(data: IndicatorInput, french: bool) -> tuple[ChartOverlayLevel, ...]:
    levels = recent_levels(data, 20)
    if levels.state != DataState.READY:
        return ()
    values = dict(levels.values)
    return (
        ChartOverlayLevel("Sup. 20", float(values["support"]), "#52cda3", .25),
        ChartOverlayLevel("Rés. 20" if french else "Res. 20", float(values["resistance"]),
                          "#fd9a86", .25),
    )


def signal_stop(signal: ScannerSignalVM | None) -> Decimal | None:
    # Never infer the broker stop from the technical invalidation.
    if signal is not None:
        value = dict(signal.features).get("stop")
        if isinstance(value, Decimal) and value.is_finite():
            return value
    return None


class ChartOptions(QtWidgets.QWidget):
    """Always retain the user's choice while a series warms up or a signal changes."""

    changed = QtCore.pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("chartStudies")
        self.checks: dict[str, QtWidgets.QCheckBox] = {}
        layout = QtWidgets.QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(3)
        self.groups = []
        for i, keys in enumerate((("ema9", "ema21", "levels"), ("rsi", "atr", "macd"), _LEVELS)):
            label = QtWidgets.QLabel()
            label.setProperty("role", "secondary")
            self.groups.append(label)
            layout.addWidget(label, i, 0)
            for column, key in enumerate(keys, start=1):
                box = QtWidgets.QCheckBox()
                box.setObjectName(f"study_{key}")
                box.setChecked(key in _DEFAULTS)
                box.toggled.connect(self.changed)
                self.checks[key] = box
                layout.addWidget(box, i, column)
        layout.setColumnStretch(5, 1)
        self.render(0, None, True)

    def preferences(self) -> tuple[str, ...]:
        return tuple(key for key, box in self.checks.items() if box.isChecked())

    def restore(self, keys: tuple[str, ...] | None) -> None:
        if keys is None:
            return
        for key, box in self.checks.items():
            with QtCore.QSignalBlocker(box):
                box.setChecked(key in keys)
        self.changed.emit()

    def render(self, count: int, signal: ScannerSignalVM | None, french: bool):
        captions = (("Sur le cours", "Sous le cours", "Niveaux du signal") if french
                    else ("On chart", "Below chart", "Signal levels"))
        for label, text in zip(self.groups, captions, strict=True):
            label.setText(text)
        for key, (name, needed) in _STUDIES.items():
            box = self.checks[key]
            if key == "levels":
                name = ("Support / résistance" if french else "Support / resistance") + " 20"
            box.setText(name if count >= needed else f"{name} ({count}/{needed})")
            box.setToolTip(
                f"{name} · {count} bougies clôturées, minimum {needed}" if french
                else f"{name} · {count} closed candles, minimum {needed}"
            )
        labels = (("Entrée", "Invalidation", "Objectif", "Stop") if french
                  else ("Entry", "Invalidation", "Target", "Stop"))
        usable = (
            signal and (signal.entry_low is not None or signal.entry_high is not None),
            signal and signal.invalidation is not None,
            signal and signal.target is not None,
            signal_stop(signal) is not None,
        )
        for key, text, enabled in zip(_LEVELS, labels, usable, strict=True):
            box = self.checks[key]
            box.setEnabled(bool(enabled))
            box.setText(text)
            box.setToolTip("" if enabled else (
                "Niveau absent ou incompatible avec ce graphique" if french
                else "Level unavailable or incompatible with this chart"
            ))
