"""Candlestick chart foundation using pyqtgraph."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from math import isclose

import pyqtgraph as pg
from PyQt5 import QtCore, QtGui, QtWidgets

from trading_ig_assistant.domain.market_data import (
    Candle,
    ChartCandleUpdate,
    ChartPriceBasis,
    PriceSeries,
    Quote,
)
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.services.candle_aggregation_service import (
    chart_update_ohlc,
    live_price_for_quote,
    price_ohlc_from_payload,
)


@dataclass(frozen=True)
class OhlcBar:
    timestamp_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None
    display_x: float | None = None
    previous_close: float | None = None


@dataclass(frozen=True)
class ChartOverlayLevel:
    label: str
    value: float
    color: str
    label_position: float = 0.92


@dataclass(frozen=True)
class ChartOverlaySeries:
    """A timestamped analysis curve whose points come from attested market data."""

    label: str
    points: tuple[tuple[int, float], ...]
    color: str
    width: float = 1.8


@dataclass(frozen=True)
class ChartIndicatorPanel:
    """One bounded oscillator panel synchronized with the price time axis."""

    label: str
    series: tuple[ChartOverlaySeries, ...]
    minimum: float
    maximum: float
    reference_levels: tuple[tuple[float, str, str], ...] = ()


class TimeAxisMode(StrEnum):
    COMPRESSED = "compressed"
    REAL = "real"


@dataclass(frozen=True)
class ChartViewport:
    """Time anchor for a manually panned or zoomed workspace chart."""

    mode: TimeAxisMode
    timestamp: int
    center_offset: float
    span: float


class ChartDataModel:
    def __init__(
        self,
        bars: list[OhlcBar] | None = None,
        *,
        is_placeholder: bool = False,
    ) -> None:
        self._bars = bars or []
        self._is_placeholder = is_placeholder

    @property
    def bars(self) -> list[OhlcBar]:
        return list(self._bars)

    @property
    def is_placeholder(self) -> bool:
        return self._is_placeholder

    def set_bars(self, bars: list[OhlcBar], *, placeholder: bool | None = None) -> None:
        self._bars = list(bars)
        if placeholder is not None:
            self._is_placeholder = placeholder

    @classmethod
    def sample(cls, anchor_price: float | None = None) -> ChartDataModel:
        return cls(_build_placeholder_bars(anchor_price or 100.0, count=60), is_placeholder=True)

    @classmethod
    def from_price_series(
        cls,
        series: PriceSeries,
        *,
        price_basis: ChartPriceBasis = ChartPriceBasis.MID,
        anchor_price: float | None = None,  # kept for API compatibility
    ) -> ChartDataModel:
        del anchor_price
        bars = _bars_from_price_series(series, price_basis=price_basis)
        return cls(bars, is_placeholder=False)

    def resampled(self, interval_seconds: int) -> list[OhlcBar]:
        if interval_seconds <= 1:
            return self.bars
        return _resample_bars(self.bars, interval_seconds)


class ChartAxisItem(pg.AxisItem):
    def __init__(
        self,
        *,
        timestamp_lookup: Callable[[float], int | None],
        mode_getter: Callable[[], TimeAxisMode],
        interval_getter: Callable[[], int],
        orientation: str = "bottom",
    ) -> None:
        super().__init__(orientation=orientation)
        self._timestamp_lookup = timestamp_lookup
        self._mode_getter = mode_getter
        self._interval_getter = interval_getter

    def tickStrings(self, values, scale, spacing):  # noqa: N802
        del scale, spacing
        labels: list[str] = []
        previous_label: str | None = None
        interval_seconds = self._interval_getter()
        for value in values:
            timestamp_ms = self._timestamp_lookup(float(value))
            if timestamp_ms is None:
                labels.append("")
                continue
            timestamp = datetime.fromtimestamp(timestamp_ms / 1000.0, UTC).astimezone()
            label = _format_axis_timestamp(timestamp, interval_seconds)
            labels.append("" if label == previous_label else label)
            previous_label = label
        return labels


class CandlestickItem(pg.GraphicsObject):
    def __init__(self, bars: list[OhlcBar], bar_width: float) -> None:
        super().__init__()
        self._picture = QtGui.QPicture()
        self._generate_picture(bars, bar_width)

    def _generate_picture(self, bars: list[OhlcBar], bar_width: float) -> None:
        painter = QtGui.QPainter(self._picture)
        candle_width = max(bar_width, 0.72)
        previous_bar: OhlcBar | None = None
        for bar in bars:
            x_value = _bar_x_value(bar)
            if previous_bar is not None and not isclose(
                previous_bar.close,
                bar.open,
                rel_tol=0.0,
                abs_tol=1e-9,
            ):
                gap_x = (_bar_x_value(previous_bar) + x_value) / 2
                painter.setPen(
                    pg.mkPen("#d7a93b", width=1, style=QtCore.Qt.DashLine)
                )
                painter.drawLine(
                    QtCore.QPointF(gap_x, previous_bar.close),
                    QtCore.QPointF(gap_x, bar.open),
                )
            color = QtGui.QColor("#0f7b45" if bar.close >= bar.open else "#a61b1b")
            painter.setPen(pg.mkPen(color))
            painter.setBrush(pg.mkBrush(color))
            painter.drawLine(
                QtCore.QPointF(x_value, bar.low),
                QtCore.QPointF(x_value, bar.high),
            )
            top = max(bar.open, bar.close)
            bottom = min(bar.open, bar.close)
            painter.drawRect(
                QtCore.QRectF(
                    x_value - candle_width / 2,
                    bottom,
                    candle_width,
                    max(top - bottom, 0.01),
                )
            )
            previous_bar = bar
        painter.end()

    def paint(self, painter: QtGui.QPainter, *_args: object) -> None:
        painter.drawPicture(0, 0, self._picture)

    def boundingRect(self) -> QtCore.QRectF:
        return QtCore.QRectF(self._picture.boundingRect())


class ChartPlotWidget(pg.PlotWidget):
    zoom_requested = QtCore.pyqtSignal(float, float)
    pan_requested = QtCore.pyqtSignal(float)

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self._dragging = False
        self._last_drag_x: float | None = None

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return
        scene_pos = self.mapToScene(event.pos())
        view_point = self.plotItem.vb.mapSceneToView(scene_pos)
        self.zoom_requested.emit(0.85 if delta > 0 else 1.15, float(view_point.x()))
        event.accept()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:  # noqa: N802
        if event.button() == QtCore.Qt.LeftButton:
            scene_pos = self.mapToScene(event.pos())
            if self.plotItem.vb.sceneBoundingRect().contains(scene_pos):
                view_point = self.plotItem.vb.mapSceneToView(scene_pos)
                self._dragging = True
                self._last_drag_x = float(view_point.x())
                self.setCursor(QtCore.Qt.ClosedHandCursor)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:  # noqa: N802
        if self._dragging and self._last_drag_x is not None:
            scene_pos = self.mapToScene(event.pos())
            view_point = self.plotItem.vb.mapSceneToView(scene_pos)
            current_x = float(view_point.x())
            delta_x = current_x - self._last_drag_x
            if abs(delta_x) > 0:
                self.pan_requested.emit(delta_x)
            self._last_drag_x = current_x
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:  # noqa: N802
        if event.button() == QtCore.Qt.LeftButton and self._dragging:
            self._dragging = False
            self._last_drag_x = None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ChartCombo(QtWidgets.QComboBox):
    """Keep the arrow visible on Windows when dark QSS replaces the native button."""

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        if self.property("chartMenu") and self.testAttribute(QtCore.Qt.WA_StyleSheet):
            painter = QtGui.QPainter(self)
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            painter.setPen(QtGui.QPen(self.palette().color(QtGui.QPalette.Text), 1.6))
            x, y = self.width() - 12, self.height() // 2
            painter.drawPolyline(QtGui.QPolygon([
                QtCore.QPoint(x - 4, y - 2), QtCore.QPoint(x, y + 2),
                QtCore.QPoint(x + 4, y - 2),
            ]))
            painter.end()


class ChartView(QtWidgets.QWidget):
    resolution_changed = QtCore.pyqtSignal(int)
    history_range_changed = QtCore.pyqtSignal(str)
    price_basis_changed = QtCore.pyqtSignal(object)

    def __init__(
        self,
        model: ChartDataModel | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model or ChartDataModel()
        self._source_model = ChartDataModel(list(self._model.bars), is_placeholder=False)
        self._last_price_series: PriceSeries | None = None
        self._live_price_line: pg.InfiniteLine | None = None
        self._live_price_label: QtWidgets.QLabel | None = None
        self._hover_vline: pg.InfiniteLine | None = None
        self._hover_hline: pg.InfiniteLine | None = None
        self._hover_label: pg.TextItem | None = None
        self._hover_state_bar_timestamp_ms: int | None = None
        self._hover_state_x_value: float | None = None
        self._hover_state_y_value: float | None = None
        self._last_quote: Quote | None = None
        self._option_change_unverified = False
        self._selected_anchor_price: float | None = None
        self._display_bars: list[OhlcBar] = []
        self._compressed_timestamps: list[int] = []
        self._compressed_index_by_timestamp: dict[int, int] = {}
        self._view_center_x: float | None = None
        self._view_span_x: float | None = None
        self._manual_zoom = False
        self._current_interval_seconds = 300
        self._current_range_key = "1M"
        self._current_price_basis = ChartPriceBasis.MID
        self._time_axis_mode = TimeAxisMode.COMPRESSED
        self._workspace_locale = None
        self._stream_status = "DISCONNECTED"
        self._data_environment = "INCONNU"
        self._data_source_epic = ""
        self._last_data_timestamp_ms: int | None = None
        self._analysis_levels: tuple[ChartOverlayLevel, ...] = ()
        self._analysis_series: tuple[ChartOverlaySeries, ...] = ()
        self._analysis_curve_items: tuple[pg.PlotDataItem, ...] = ()
        self._analysis_source_label = ""
        self._indicator_panel: ChartIndicatorPanel | None = None
        self._indicator_curve_items: tuple[pg.PlotDataItem, ...] = ()

        layout = QtWidgets.QVBoxLayout(self)
        header = QtWidgets.QGridLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setHorizontalSpacing(8)
        header.setVerticalSpacing(6)

        self.product_label = QtWidgets.QLabel("No product selected")
        self.product_label.setStyleSheet("font-weight: 700; font-size: 14px;")
        self.product_label.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        self.data_context_label = QtWidgets.QLabel()
        self.data_context_label.setWordWrap(True)
        self.data_context_label.setMinimumWidth(0)
        self.data_context_label.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        self.data_context_label.setStyleSheet(
            "color: #D7A93B; font-size: 11px; font-weight: 600;"
        )
        self.stream_status_label = _chip_label("Stream", "DISCONNECTED")
        self.bid_label = _chip_label("Vente", "-")
        self.offer_label = _chip_label("Achat", "-")
        self.change_label = _chip_label("Variation", "-")
        self.percent_change_label = _chip_label("% Variation", "-")

        self.resolution_combo = ChartCombo()
        for label, interval_seconds in CHART_RESOLUTIONS:
            self.resolution_combo.addItem(label, interval_seconds)
        default_resolution_index = self.resolution_combo.findData(300)
        if default_resolution_index >= 0:
            self.resolution_combo.setCurrentIndex(default_resolution_index)
        self.resolution_combo.currentIndexChanged.connect(self._on_resolution_changed)
        self.resolution_combo.setMinimumWidth(70)

        self.range_combo = ChartCombo()
        for label in HISTORY_RANGE_KEYS:
            self.range_combo.addItem(label, label)
        default_range_index = self.range_combo.findData("1M")
        if default_range_index >= 0:
            self.range_combo.setCurrentIndex(default_range_index)
        self.range_combo.currentIndexChanged.connect(self._on_range_changed)
        self.range_combo.setMinimumWidth(60)

        self.price_basis_combo = ChartCombo()
        self.price_basis_combo.addItem("Bid", ChartPriceBasis.BID)
        self.price_basis_combo.addItem("Mid", ChartPriceBasis.MID)
        self.price_basis_combo.addItem("Ask", ChartPriceBasis.ASK)
        default_basis_index = self.price_basis_combo.findData(ChartPriceBasis.MID)
        if default_basis_index >= 0:
            self.price_basis_combo.setCurrentIndex(default_basis_index)
        self.price_basis_combo.currentIndexChanged.connect(self._on_price_basis_changed)
        self.price_basis_combo.setMinimumWidth(70)

        self.axis_mode_combo = ChartCombo()
        self.axis_mode_combo.addItem("Compressed", TimeAxisMode.COMPRESSED)
        self.axis_mode_combo.addItem("Real", TimeAxisMode.REAL)
        self.axis_mode_combo.currentIndexChanged.connect(self._on_axis_mode_changed)
        self.axis_mode_combo.setMinimumWidth(90)

        for combo in (
            self.resolution_combo,
            self.range_combo,
            self.price_basis_combo,
            self.axis_mode_combo,
        ):
            combo.setSizePolicy(
                QtWidgets.QSizePolicy.Expanding,
                QtWidgets.QSizePolicy.Fixed,
            )

        self._current_interval_seconds = int(self.resolution_combo.currentData() or 300)
        self._current_range_key = str(self.range_combo.currentData() or "1M")
        self._current_price_basis = self.price_basis_combo.currentData() or ChartPriceBasis.MID
        self._time_axis_mode = self.axis_mode_combo.currentData() or TimeAxisMode.COMPRESSED

        header.addWidget(self.product_label, 0, 0, 1, 5)
        header.addWidget(self.data_context_label, 1, 0, 1, 5)
        header.addWidget(self.stream_status_label, 2, 0)
        header.addWidget(self.resolution_combo, 2, 1)
        header.addWidget(self.range_combo, 2, 2)
        header.addWidget(self.price_basis_combo, 2, 3)
        header.addWidget(self.axis_mode_combo, 2, 4)
        header.addWidget(self.bid_label, 3, 0)
        header.addWidget(self.offer_label, 3, 1)
        header.addWidget(self.change_label, 3, 2)
        header.addWidget(self.percent_change_label, 3, 3, 1, 2)
        for column in range(5):
            header.setColumnStretch(column, 1)

        axis_item = ChartAxisItem(
            timestamp_lookup=self._timestamp_ms_for_x,
            mode_getter=self.current_time_axis_mode,
            interval_getter=self.current_interval_seconds,
        )
        self._plot = ChartPlotWidget(axisItems={"bottom": axis_item})
        self._plot.setBackground("#0C1627")
        self._plot.showGrid(x=True, y=True, alpha=0.25)
        self._plot.setLabel("left", "Price")
        self._plot.setLabel("bottom", "Time")
        self._plot.setMinimumHeight(420)
        self._plot.setMouseEnabled(x=False, y=False)
        self._plot.hideButtons()
        self._plot.setMenuEnabled(False)
        self._plot.getAxis("left").setWidth(112)
        for axis_name in ("left", "bottom"):
            axis = self._plot.getAxis(axis_name)
            axis.setPen(pg.mkPen("#526784"))
            axis.setTextPen(pg.mkPen("#D7E5F8"))
        self._plot.zoom_requested.connect(self._on_zoom_requested)
        self._plot.pan_requested.connect(self._on_pan_requested)
        self._plot.scene().sigMouseMoved.connect(self._on_mouse_moved)

        self._indicator_panels: tuple[ChartIndicatorPanel, ...] = ()
        self._rendered_panels: tuple | None = None
        self._indicator_plot, self._indicator_legend = self._new_indicator_plot()
        self._indicator_widgets = [(self._indicator_plot, self._indicator_legend)]
        self._plots = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self._plots.setObjectName("chartSplitter")
        self._plots.setHandleWidth(5)
        self._plots.addWidget(self._plot)
        self._plots.setCollapsible(0, False)
        self._plots.setStretchFactor(0, 1)
        self._plots.addWidget(self._indicator_plot)
        layout.addLayout(header)
        layout.addWidget(self._plots, stretch=1)
        self._refresh_data_context_label()

    def _new_indicator_plot(self):
        indicator_axis = ChartAxisItem(
            timestamp_lookup=self._timestamp_ms_for_x,
            mode_getter=self.current_time_axis_mode,
            interval_getter=self.current_interval_seconds,
        )
        plot = pg.PlotWidget(axisItems={"bottom": indicator_axis})
        plot.setBackground("#0C1627")
        plot.showGrid(x=True, y=True, alpha=0.2)
        plot.setLabel("bottom", "Time")
        plot.setMinimumHeight(120)
        plot.setMaximumHeight(180)
        plot.setMouseEnabled(x=False, y=False)
        plot.hideButtons()
        plot.setMenuEnabled(False)
        plot.getAxis("left").setWidth(112)
        legend = plot.addLegend(offset=(10, 10))
        legend.setBrush(pg.mkBrush("#101E33E6"))
        legend.setPen(pg.mkPen("#526784"))
        legend.hide()
        for axis_name in ("left", "bottom"):
            axis = plot.getAxis(axis_name)
            axis.setPen(pg.mkPen("#526784"))
            axis.setTextPen(pg.mkPen("#D7E5F8"))
        plot.hide()

        return plot, legend

    def _compact_indicator_plot(self, plot):
        plot.setMinimumHeight(61)
        plot.setMaximumHeight(16777215)
        plot.hideAxis("bottom")
        plot.getAxis("left").setWidth(85)

    def current_interval_seconds(self) -> int:
        return self._current_interval_seconds

    def current_range_key(self) -> str:
        return self._current_range_key

    def current_price_basis(self) -> ChartPriceBasis:
        return self._current_price_basis

    def current_time_axis_mode(self) -> TimeAxisMode:
        return self._time_axis_mode

    def display_bar_count(self) -> int:
        return len(self._display_bars)

    def viewport_anchor(self) -> ChartViewport | None:
        if not self._manual_zoom or self._view_span_x is None or self._view_center_x is None:
            return None
        stamp = self._timestamp_ms_for_x(self._view_center_x)
        if stamp is None:
            return None
        x = (
            self._compressed_index_by_timestamp[stamp]
            if self._time_axis_mode == TimeAxisMode.COMPRESSED
            else stamp / 1000
        )
        return ChartViewport(
            self._time_axis_mode, stamp, self._view_center_x - x, self._view_span_x
        )

    def restore_viewport(self, viewport: ChartViewport | None) -> None:
        if viewport is None or viewport.mode != self._time_axis_mode or not self._display_bars:
            return
        x = (
            self._compressed_index_by_timestamp.get(viewport.timestamp)
            if viewport.mode == TimeAxisMode.COMPRESSED
            else viewport.timestamp / 1000
        )
        if x is None:
            return
        if (
            self._manual_zoom
            and self._view_center_x == x + viewport.center_offset
            and self._view_span_x == viewport.span
        ):
            return
        self._view_center_x = x + viewport.center_offset
        self._view_span_x = viewport.span
        self._manual_zoom = True
        self._apply_view_range()

    def set_bars(self, bars: list[OhlcBar]) -> None:
        self._source_model.set_bars(bars, placeholder=False)
        self._manual_zoom = False
        self._render_display_bars(self._source_model.bars)

    def set_candles(
        self,
        candles: tuple[Candle, ...] | list[Candle],
        *,
        preserve_view: bool = False,
    ) -> None:
        bars = _bars_from_candles(candles)
        self._source_model.set_bars(bars, placeholder=False)
        if not preserve_view:
            self._manual_zoom = False
        self._render_display_bars(self._source_model.bars)

    def set_chart_updates(
        self,
        updates: tuple[ChartCandleUpdate, ...] | list[ChartCandleUpdate],
        *,
        preserve_view: bool = False,
    ) -> None:
        """Replace the chart from streamed updates with a single bounded render."""
        bars_by_timestamp: dict[int, OhlcBar] = {}
        for update in updates:
            if update.timestamp_ms is not None:
                self._last_data_timestamp_ms = max(
                    self._last_data_timestamp_ms or update.timestamp_ms,
                    update.timestamp_ms,
                )
            bar = _bar_from_chart_update(
                update,
                interval_seconds=1,
                price_basis=self._current_price_basis,
            )
            if bar is not None:
                bars_by_timestamp[bar.timestamp_ms] = bar
        # Merge all constituent minutes instead of overwriting M5 with the last M1.
        bars = _resample_bars(
            [bars_by_timestamp[key] for key in sorted(bars_by_timestamp)],
            self._current_interval_seconds,
        )
        if not preserve_view:
            self.set_bars(bars)
        elif bars != self._source_model.bars:
            anchor = self.viewport_anchor()
            self._source_model.set_bars(bars, placeholder=False)
            self._render_display_bars(bars)
            self.restore_viewport(anchor)
        self._refresh_data_context_label()

    def set_data_context(self, environment: str, source_epic: str) -> None:
        """Expose the exact broker environment and chart source beside the plot."""

        self._data_environment = environment.strip().upper() or "INCONNU"
        self._data_source_epic = source_epic.strip()
        self._last_data_timestamp_ms = None
        self._refresh_data_context_label()

    def set_analysis_levels(
        self,
        levels: tuple[ChartOverlayLevel, ...],
        *,
        source_label: str = "",
    ) -> None:
        """Render only explicitly projected strategy levels, never synthetic defaults."""

        self.set_analysis_overlays(
            levels, self._analysis_series, self._indicator_panel,
            extra_panels=self._indicator_panels[1:],
            source_label=source_label,
        )

    def set_analysis_series(
        self,
        series: tuple[ChartOverlaySeries, ...],
        *,
        source_label: str = "",
    ) -> None:
        """Render timestamped curves without manufacturing unavailable history."""

        self.set_analysis_overlays(
            self._analysis_levels,
            series,
            self._indicator_panel,
            extra_panels=self._indicator_panels[1:],
            source_label=source_label.strip() or self._analysis_source_label,
        )

    def set_indicator_panel(self, panel: ChartIndicatorPanel | None) -> None:
        """Show a bounded indicator below price, using only timestamped series."""

        self.set_analysis_overlays(
            self._analysis_levels,
            self._analysis_series,
            panel,
            source_label=self._analysis_source_label,
        )

    def set_analysis_overlays(
        self,
        levels: tuple[ChartOverlayLevel, ...],
        series: tuple[ChartOverlaySeries, ...],
        panel: ChartIndicatorPanel | None,
        *,
        extra_panels: tuple[ChartIndicatorPanel, ...] = (),
        source_label: str = "",
    ) -> None:
        """Apply one analysis snapshot in a single render when its geometry changes."""

        source_label = source_label.strip()
        panels = (panel, *extra_panels) if panel is not None else ()
        geometry_changed = (
            levels != self._analysis_levels
            or series != self._analysis_series
            or panels != self._indicator_panels
        )
        if geometry_changed:
            self._analysis_levels = levels
            self._analysis_series = series
            self._indicator_panel = panel
            self._indicator_panels = panels
            bars = self._source_model.bars
            if bars:
                self._render_display_bars(bars)
            else:
                self._render_indicator_panel()
        if geometry_changed or source_label != self._analysis_source_label:
            self._analysis_source_label = source_label
            self._refresh_data_context_label()

    def set_workspace_locale(self, locale: str) -> None:
        if self._workspace_locale is None:
            header = self.layout().itemAt(0).layout()
            prices = QtWidgets.QHBoxLayout()
            prices.setSpacing(4)
            for label, weight in ((self.bid_label, 3), (self.offer_label, 3),
                                  (self.change_label, 2), (self.percent_change_label, 2)):
                header.removeWidget(label)
                prices.addWidget(label, weight)
            header.addLayout(prices, 3, 0, 1, 5)
            header.setHorizontalSpacing(4)
            self.axis_mode_combo.setMinimumWidth(94)
            self._plot.getAxis("left").setWidth(85)
            self._compact_indicator_plot(self._indicator_plot)
            for box in (self.axis_mode_combo, self.price_basis_combo,
                        self.resolution_combo, self.range_combo):
                box.setProperty("chartMenu", True)
        self._workspace_locale = locale
        self.set_stream_status(self._stream_status)
        fr = locale == "fr_FR"
        self._plot.setLabel("left", "Cours" if fr else "Price")
        self._plot.setLabel("bottom", "Heure" if fr else "Time")
        # All lower plots use the horizontal scale shown once under the price.
        self._indicator_plot.hideAxis("bottom")
        self.axis_mode_combo.setItemText(0, "Compact" if fr else "Compressed")
        self.axis_mode_combo.setItemText(1, "Réel" if fr else "Real")
        self._refresh_data_context_label()
        self.set_live_quote(self._last_quote)

    def set_selected_product(self, product: object) -> None:
        self._option_change_unverified = (
            getattr(product, "product_type", None) is ProductType.OPTION
        )
        tooltip = (
            "Variation indisponible : la signification des données IG pour cette option "
            "n'est pas vérifiée."
            if self._option_change_unverified
            else ""
        )
        self.change_label.setToolTip(tooltip)
        self.percent_change_label.setToolTip(tooltip)
        name = getattr(product, "name", "Unknown product")
        epic = getattr(product, "epic", "")
        product_type = getattr(getattr(product, "product_type", None), "value", "")
        direction = getattr(getattr(product, "direction", None), "value", "")
        label_parts = [name]
        if epic:
            if epic != name:
                label_parts.append(f"({epic})")
            if not self._data_source_epic:
                self._data_source_epic = str(epic)
        if (product_type or direction) and not self._workspace_locale:
            label_parts.append(f"{product_type} {direction}".strip())
        self.product_label.setText(" ".join(part for part in label_parts if part))
        self._selected_anchor_price = _product_anchor_price(product)
        self._refresh_snapshot_labels(product)
        if self._source_model.bars:
            self._render_display_bars(self._source_model.bars)
        else:
            self._plot.clear()
            self._live_price_line = None
            self._detach_live_price_label()
            self._hover_vline = None
            self._hover_hline = None
            self._hover_label = None

    def clear_selected_product(self, label: str = "No product selected") -> None:
        self._option_change_unverified = False
        self._hide_hover_state()
        self._selected_anchor_price = None
        self._data_source_epic = ""
        self._last_data_timestamp_ms = None
        self.product_label.setText(label)
        self.set_live_quote(None)
        self.set_analysis_overlays((), (), None)
        self.set_bars([])
        self._refresh_data_context_label()

    def set_stream_status(self, status: str) -> None:
        self._stream_status = status
        if self._workspace_locale:
            labels = {"LIVE": "En direct", "DISCONNECTED": "Hors ligne"}
            value = (labels.get(status.upper(), status)
                     if self._workspace_locale == "fr_FR" else status)
            self.stream_status_label.setText(value)
            self.stream_status_label.setToolTip(status)
        else:
            self.stream_status_label.setText(f"Stream: {status}")

    def set_live_quote(self, quote: Quote | None) -> None:
        self._last_quote = quote
        if quote is None:
            self.bid_label.setText("Sell · —" if self._workspace_locale == "en_US" else "Vente: -")
            self.offer_label.setText("Buy · —" if self._workspace_locale == "en_US" else "Achat: -")
            self.change_label.setText("Variation: -")
            self.percent_change_label.setText("% Variation: -")
            return
        if quote.timestamp_ms is not None:
            self._last_data_timestamp_ms = quote.timestamp_ms
            self._refresh_data_context_label()
        self.bid_label.setText(f"Vente: {_format_number(quote.bid)}")
        self.offer_label.setText(f"Achat: {_format_number(quote.offer)}")
        change = "-" if self._option_change_unverified else _format_signed_number(quote.net_change)
        percent_change = (
            "-" if self._option_change_unverified else _format_signed_number(quote.percent_change)
        )
        self.change_label.setText(f"Variation: {change}")
        self.percent_change_label.setText(f"% Variation: {percent_change}")
        if self._workspace_locale:
            fr = self._workspace_locale == "fr_FR"
            def local(value):
                text = str(value) if value is not None else "—"
                if isinstance(value, (int, float)) and round(value, 2) == value:
                    text = f"{value:.2f}"
                return text.replace(".", ",") if fr else text

            self.bid_label.setText(("Vente" if fr else "Sell") + " · " + local(quote.bid))
            self.offer_label.setText(("Achat" if fr else "Buy") + " · " + local(quote.offer))
            self.change_label.setText(("Var. · " if fr else "Chg. · ") + local(change))
            self.percent_change_label.setText(local(percent_change) + " %")
            for label in (self.bid_label, self.offer_label):
                label.setToolTip(label.text())
        live_value = live_price_for_quote(quote, self._current_price_basis)
        if live_value is not None:
            if self._live_price_line is not None:
                self._live_price_line.setValue(live_value)
            if self._live_price_label is not None:
                self._live_price_label.setText(_format_number(live_value))
                self._position_live_price_label(live_value)

    def set_price_series(self, series: PriceSeries, anchor_price: float | None = None) -> None:
        self._last_price_series = series
        self._selected_anchor_price = anchor_price
        self._source_model = ChartDataModel.from_price_series(
            series,
            price_basis=self._current_price_basis,
            anchor_price=anchor_price,
        )
        self._manual_zoom = False
        self._render_display_bars(self._source_model.bars)

    def apply_chart_update(self, chart_update: ChartCandleUpdate) -> None:
        bar = _bar_from_chart_update(
            chart_update,
            interval_seconds=self._current_interval_seconds,
            price_basis=self._current_price_basis,
        )
        if bar is None:
            return
        if chart_update.timestamp_ms is not None:
            # A locally aggregated M1 candle is stamped at the start of its minute.  Do not
            # let that bucket timestamp briefly replace a newer direct quote timestamp (and
            # visually flash ``:00`` between two ticks).
            self._last_data_timestamp_ms = max(
                self._last_data_timestamp_ms or chart_update.timestamp_ms,
                chart_update.timestamp_ms,
            )
            self._refresh_data_context_label()
        if not self._source_model.bars:
            self._source_model = ChartDataModel([bar], is_placeholder=False)
        else:
            bars = list(self._source_model.bars)
            timestamps = [existing_bar.timestamp_ms for existing_bar in bars]
            index = bisect_left(timestamps, bar.timestamp_ms)
            if index < len(bars) and bars[index].timestamp_ms == bar.timestamp_ms:
                bars[index] = bar
            else:
                bars.insert(index, bar)
            self._source_model.set_bars(bars, placeholder=False)
        self._render_display_bars(self._source_model.bars)

    def _refresh_snapshot_labels(self, product: object) -> None:
        self.bid_label.setText(f"Vente: {_format_number(getattr(product, 'bid', None))}")
        self.offer_label.setText(f"Achat: {_format_number(getattr(product, 'offer', None))}")
        change = (
            "-"
            if self._option_change_unverified
            else _format_signed_number(getattr(product, "net_change", None))
        )
        percent_change = (
            "-"
            if self._option_change_unverified
            else _format_signed_number(getattr(product, "percent_change", None))
        )
        self.change_label.setText(f"Variation: {change}")
        self.percent_change_label.setText(f"% Variation: {percent_change}")

    def _on_resolution_changed(self, _index: int) -> None:
        self._current_interval_seconds = int(self.resolution_combo.currentData() or 300)
        self._refresh_data_context_label()
        self._apply_resolution()
        self.resolution_changed.emit(self._current_interval_seconds)

    def _on_range_changed(self, _index: int) -> None:
        self._current_range_key = str(self.range_combo.currentData() or "1M")
        self.history_range_changed.emit(self._current_range_key)

    def _on_price_basis_changed(self, _index: int) -> None:
        price_basis = self.price_basis_combo.currentData() or ChartPriceBasis.MID
        if price_basis == self._current_price_basis:
            return
        self._current_price_basis = price_basis
        self._refresh_data_context_label()
        if self._last_price_series is not None:
            self._source_model = ChartDataModel.from_price_series(
                self._last_price_series,
                price_basis=self._current_price_basis,
                anchor_price=self._selected_anchor_price,
            )
        self._render_display_bars(self._source_model.bars)
        if self._last_quote is not None:
            self.set_live_quote(self._last_quote)
        self.price_basis_changed.emit(self._current_price_basis)

    def _refresh_data_context_label(self) -> None:
        environment = self._data_environment
        epic = self._data_source_epic or "EPIC non défini"
        basis = self._current_price_basis.value.upper()
        interval = _format_interval(self._current_interval_seconds)
        timestamp = "aucun tick"
        if self._last_data_timestamp_ms is not None:
            observed = datetime.fromtimestamp(
                self._last_data_timestamp_ms / 1000.0,
                tz=UTC,
            ).astimezone()
            timestamp = observed.strftime("%H:%M:%S %Z")
        comparison = (
            "Comparer uniquement à la plateforme IG DEMO"
            if environment == "DEMO"
            else "Comparer uniquement au même compte/environnement IG"
        )
        analysis = (
            f" · niveaux attestés {self._analysis_source_label}"
            if self._analysis_levels and self._analysis_source_label
            else " · indicateurs du graphique" if self._analysis_series or self._indicator_panel
            else " · aucune superposition d’analyse"
        )
        if self._workspace_locale:
            if self._last_data_timestamp_ms is not None:
                timestamp = observed.strftime("%H:%M:%S UTC%z")
            elif self._workspace_locale == "en_US":
                timestamp = "No ticks"
            self.data_context_label.setText(
                f"IG {environment} · {epic} · {basis} / {interval} · {timestamp}"
            )
            self.data_context_label.setToolTip(
                f"{analysis} · {comparison}" if self._workspace_locale == "fr_FR"
                else f"{self._analysis_source_label} · Compare only with the same IG account"
            )
            return
        self.data_context_label.setText(
            f"Source IG {environment} · {epic} · {basis} / {interval} · "
            f"dernier UTM {timestamp}{analysis} — {comparison}"
        )

    def _on_axis_mode_changed(self, _index: int) -> None:
        mode = self.axis_mode_combo.currentData() or TimeAxisMode.COMPRESSED
        # A compact candle index and an epoch timestamp are different x coordinates.
        if mode != self._time_axis_mode:
            self._manual_zoom = False
            self._hide_hover_state()
        self._time_axis_mode = mode
        self._render_display_bars(self._source_model.bars)

    def _apply_resolution(self) -> None:
        if not self._source_model.bars:
            return
        self._render_display_bars(self._source_model.bars)
        if self._last_quote is not None:
            self.set_live_quote(self._last_quote)

    def _on_zoom_requested(self, factor: float, anchor_x: float | None = None) -> None:
        if not self._display_bars:
            return
        if self._view_center_x is None or self._view_span_x is None:
            first_x = _bar_x_value(self._display_bars[0])
            last_x = _bar_x_value(self._display_bars[-1])
            self._view_center_x = (first_x + last_x) / 2
            self._view_span_x = max(last_x - first_x, _minimum_x_span(self._time_axis_mode))
        old_span = self._view_span_x
        old_min = self._view_center_x - old_span / 2
        old_max = self._view_center_x + old_span / 2
        self._manual_zoom = True
        new_span = max(old_span * factor, _minimum_x_span(self._time_axis_mode))
        if anchor_x is None or old_max <= old_min:
            self._view_span_x = new_span
        else:
            anchor_ratio = (anchor_x - old_min) / (old_max - old_min)
            anchor_ratio = max(0.0, min(anchor_ratio, 1.0))
            new_min = anchor_x - anchor_ratio * new_span
            new_max = new_min + new_span
            self._view_center_x = (new_min + new_max) / 2
            self._view_span_x = new_span
        self._apply_view_range()

    def _on_pan_requested(self, delta_x: float) -> None:
        if not self._display_bars:
            return
        if self._view_center_x is None or self._view_span_x is None:
            first_x = _bar_x_value(self._display_bars[0])
            last_x = _bar_x_value(self._display_bars[-1])
            self._view_center_x = (first_x + last_x) / 2
            self._view_span_x = max(last_x - first_x, _minimum_x_span(self._time_axis_mode))
        self._manual_zoom = True
        self._view_center_x -= delta_x
        self._apply_view_range()

    def _add_level(
        self,
        label: str | None,
        value: float,
        color: str,
        *,
        dashed: bool = True,
        label_position: float = 0.92,
    ) -> pg.InfiniteLine:
        label_options = (
            {
                "label": label,
                "labelOpts": {"position": label_position, "color": color},
            }
            if label is not None
            else {}
        )
        line = pg.InfiniteLine(
            pos=value,
            angle=0,
            pen=pg.mkPen(
                color,
                width=1.5,
                style=QtCore.Qt.DashLine if dashed else QtCore.Qt.SolidLine,
            ),
            **label_options,
        )
        self._plot.addItem(line)
        return line

    def _render_display_bars(self, bars: list[OhlcBar]) -> None:
        self._model.set_bars(list(bars), placeholder=False)
        self._display_bars = _map_bars_for_display(bars, self._time_axis_mode)
        self._compressed_timestamps = [bar.timestamp_ms for bar in self._display_bars]
        self._compressed_index_by_timestamp = {
            bar.timestamp_ms: index for index, bar in enumerate(self._display_bars)
        }
        self._plot.clear()
        self._analysis_curve_items = ()
        self._render_indicator_panel()
        self._live_price_line = None
        self._detach_live_price_label()
        self._hover_vline = None
        self._hover_hline = None
        self._hover_label = None
        if not self._display_bars:
            return

        self._plot.addItem(CandlestickItem(self._display_bars, self._bar_width_units()))
        curve_items: list[pg.PlotDataItem] = []
        for series in self._analysis_series:
            mapped_points = _map_overlay_series_points(
                series,
                self._display_bars,
                self._time_axis_mode,
            )
            if not mapped_points:
                continue
            item = pg.PlotDataItem(
                [point[0] for point in mapped_points],
                [point[1] for point in mapped_points],
                pen=pg.mkPen(series.color, width=series.width),
                connect="finite",
                name=series.label,
            )
            item.setZValue(100)
            self._plot.addItem(item)
            curve_items.append(item)
        self._analysis_curve_items = tuple(curve_items)
        last_close = self._display_bars[-1].close
        self._add_level(None, last_close, "#254f8f")
        for level in self._analysis_levels:
            self._add_level(
                level.label,
                level.value,
                level.color,
                label_position=level.label_position,
            )
        self._live_price_line = self._add_level(None, last_close, "#0b6bcb", dashed=False)
        self._live_price_label = _build_live_price_label(
            _format_number(last_close),
            "#0b6bcb",
            self._plot,
        )
        self._hover_vline = pg.InfiniteLine(
            angle=90,
            movable=False,
            pen=pg.mkPen("#3b4a5a", width=1),
        )
        self._hover_hline = pg.InfiniteLine(
            angle=0,
            movable=False,
            pen=pg.mkPen("#3b4a5a", width=1),
        )
        self._hover_label = _build_hover_label()
        self._plot.addItem(self._hover_vline)
        self._plot.addItem(self._hover_hline)
        self._plot.addItem(self._hover_label)
        if self._view_center_x is None or self._view_span_x is None or not self._manual_zoom:
            first_x = _bar_x_value(self._display_bars[0])
            last_x = _bar_x_value(self._display_bars[-1])
            span = max(last_x - first_x, _minimum_x_span(self._time_axis_mode))
            padding = span * 0.06
            self._view_center_x = (first_x + last_x) / 2
            self._view_span_x = max(span + padding * 2, _minimum_x_span(self._time_axis_mode))
        self._apply_view_range()
        self._position_live_price_label()
        self._restore_hover_state()
        if self._workspace_locale and self._last_quote is not None:
            self.set_live_quote(self._last_quote)

    def _render_indicator_panel(self) -> None:
        # A tick in the open candle does not change oscillators or their time map.
        signature = (
            self._indicator_panels, self._time_axis_mode, self._current_interval_seconds,
            self._compressed_timestamps,
        )
        if signature == self._rendered_panels:
            return
        self._rendered_panels = signature
        while len(self._indicator_widgets) < len(self._indicator_panels):
            plot, legend = self._new_indicator_plot()
            self._compact_indicator_plot(plot)
            self._indicator_widgets.append((plot, legend))
            self._plots.addWidget(plot)
        curve_items = []
        for i, (plot, legend) in enumerate(self._indicator_widgets):
            plot.clear()
            legend.hide()
            if i >= len(self._indicator_panels) or not self._display_bars:
                plot.hide()
                continue
            curve_items.extend(self._draw_oscillator(plot, legend, self._indicator_panels[i]))
        self._indicator_curve_items = tuple(curve_items)

    def _draw_oscillator(self, plot, legend, panel: ChartIndicatorPanel):
        curve_items: list[pg.PlotDataItem] = []
        for series in panel.series:
            mapped_points = _map_overlay_series_points(
                series,
                self._display_bars,
                self._time_axis_mode,
            )
            if not mapped_points:
                continue
            item = pg.PlotDataItem(
                [point[0] for point in mapped_points],
                [point[1] for point in mapped_points],
                pen=pg.mkPen(series.color, width=series.width),
                connect="finite",
                name=series.label,
            )
            plot.addItem(item)
            curve_items.append(item)
        if not curve_items:
            plot.hide()
            return ()
        for value, label, color in panel.reference_levels:
            plot.addItem(
                pg.InfiniteLine(
                    pos=value,
                    angle=0,
                    pen=pg.mkPen(color, width=1, style=QtCore.Qt.DashLine),
                    label=None if self._workspace_locale else label,
                    labelOpts={"position": 0.96, "color": color},
                )
            )
        if len(curve_items) > 1 and not self._workspace_locale:
            legend.show()
        plot.setToolTip(panel.label + " · " + " / ".join(s.label for s in panel.series))
        plot.setLabel("left", panel.label.split()[0] if self._workspace_locale else panel.label)
        plot.setYRange(panel.minimum, panel.maximum, padding=0)
        plot.show()
        return tuple(curve_items)

    def _apply_view_range(self) -> None:
        if not self._display_bars:
            return
        if self._view_center_x is None or self._view_span_x is None:
            first_x = _bar_x_value(self._display_bars[0])
            last_x = _bar_x_value(self._display_bars[-1])
            self._view_center_x = (first_x + last_x) / 2
            self._view_span_x = max(last_x - first_x, _minimum_x_span(self._time_axis_mode))
        half_span = self._view_span_x / 2
        left_padding, right_padding = _x_padding(
            self._time_axis_mode,
            self._current_interval_seconds,
        )
        self._plot.setXRange(
            self._view_center_x - half_span - left_padding,
            self._view_center_x + half_span + right_padding,
        )
        for plot, _legend in self._indicator_widgets:
            if not plot.isHidden():
                plot.setXRange(*self._plot.viewRange()[0], padding=0)
        lows = [bar.low for bar in self._display_bars]
        highs = [bar.high for bar in self._display_bars]
        lows.extend(level.value for level in self._analysis_levels)
        highs.extend(level.value for level in self._analysis_levels)
        series_values = [
            value
            for series in self._analysis_series
            for _timestamp_ms, value in series.points
        ]
        lows.extend(series_values)
        highs.extend(series_values)
        low = min(lows)
        high = max(highs)
        y_padding = max((high - low) * 0.12, 1.0)
        self._plot.setYRange(low - y_padding, high + y_padding)
        self._position_live_price_label()
        self._position_hover_label()

    def _position_live_price_label(self, live_value: float | None = None) -> None:
        if self._live_price_label is None or not self._display_bars:
            return
        if live_value is None:
            live_value = self._display_bars[-1].close
        view_box = self._plot.plotItem.vb
        left_x = view_box.viewRange()[0][0]
        scene_point = view_box.mapViewToScene(QtCore.QPointF(left_x, live_value))
        widget_point = self._plot.mapFromScene(scene_point.toPoint())
        self._live_price_label.adjustSize()
        axis_width = int(self._plot.getAxis("left").width())
        x_pos = max(axis_width - self._live_price_label.width() - 12, 6)
        y_pos = int(widget_point.y() - (self._live_price_label.height() / 2))
        y_pos = max(0, min(y_pos, self._plot.height() - self._live_price_label.height() - 2))
        self._live_price_label.move(x_pos, y_pos)
        self._live_price_label.raise_()
        self._live_price_label.show()

    def _position_hover_label(self) -> None:
        if self._hover_label is None or self._hover_label.isVisible() is False:
            return
        if not self._display_bars:
            return
        if self._view_center_x is None or self._view_span_x is None:
            return
        self._position_hover_label_at(self._hover_state_x_value, self._hover_state_y_value)

    def _on_mouse_moved(self, scene_pos: QtCore.QPointF) -> None:
        if not self._display_bars:
            return
        if not self._plot.sceneBoundingRect().contains(scene_pos):
            self._hide_hover_state()
            return
        mouse_point = self._plot.plotItem.vb.mapSceneToView(scene_pos)
        x_value = float(mouse_point.x())
        y_value = float(mouse_point.y())
        bar = self._nearest_bar(x_value)
        if bar is None:
            self._hide_hover_state()
            return
        self._hover_state_bar_timestamp_ms = bar.timestamp_ms
        self._hover_state_x_value = x_value
        self._hover_state_y_value = y_value
        if self._hover_vline is not None:
            self._hover_vline.setPos(_bar_x_value(bar))
            self._hover_vline.show()
        if self._hover_hline is not None:
            self._hover_hline.setPos(y_value)
            self._hover_hline.show()
        self._show_hover_label(bar, x_value, y_value)

    def _nearest_bar(self, x_value: float) -> OhlcBar | None:
        if not self._display_bars:
            return None
        if self._time_axis_mode == TimeAxisMode.COMPRESSED:
            index = max(0, min(int(round(x_value)), len(self._display_bars) - 1))
            return self._display_bars[index]
        x_values = [_bar_x_value(bar) for bar in self._display_bars]
        index = bisect_left(x_values, x_value)
        if index <= 0:
            return self._display_bars[0]
        if index >= len(self._display_bars):
            return self._display_bars[-1]
        previous_bar = self._display_bars[index - 1]
        next_bar = self._display_bars[index]
        if abs(_bar_x_value(previous_bar) - x_value) <= abs(_bar_x_value(next_bar) - x_value):
            return previous_bar
        return next_bar

    def _hide_hover_state(self) -> None:
        if self._hover_vline is not None:
            self._hover_vline.hide()
        if self._hover_hline is not None:
            self._hover_hline.hide()
        if self._hover_label is not None:
            self._hover_label.hide()
        self._hover_state_bar_timestamp_ms = None
        self._hover_state_x_value = None
        self._hover_state_y_value = None

    def _show_hover_label(self, bar: OhlcBar, x_value: float, y_value: float) -> None:
        if self._hover_label is None:
            return
        self._hover_label.setHtml(_hover_label_html(bar))
        self._hover_label.setVisible(True)
        self._position_hover_label_at(x_value, y_value)

    def _restore_hover_state(self) -> None:
        if (
            self._hover_label is None
            or self._hover_state_bar_timestamp_ms is None
            or self._hover_state_x_value is None
            or self._hover_state_y_value is None
        ):
            return
        bar = self._bar_by_timestamp_ms(self._hover_state_bar_timestamp_ms)
        if bar is None:
            return
        if self._hover_vline is not None:
            self._hover_vline.setPos(_bar_x_value(bar))
            self._hover_vline.show()
        if self._hover_hline is not None:
            self._hover_hline.setPos(self._hover_state_y_value)
            self._hover_hline.show()
        self._show_hover_label(bar, self._hover_state_x_value, self._hover_state_y_value)

    def _position_hover_label_at(
        self,
        x_value: float | None,
        y_value: float | None,
    ) -> None:
        if self._hover_label is None:
            return
        if (
            x_value is None
            or y_value is None
            or self._view_center_x is None
            or self._view_span_x is None
            or not self._display_bars
        ):
            return
        x_min = self._view_center_x - self._view_span_x / 2
        x_max = self._view_center_x + self._view_span_x / 2
        y_min = min(bar.low for bar in self._display_bars)
        y_max = max(bar.high for bar in self._display_bars)
        x_offset = max(self._bar_width_units() * 1.8, 1.0)
        y_offset = max((y_max - y_min) * 0.05, 2.0)
        tooltip_x = x_value + x_offset
        if tooltip_x > x_max - x_offset:
            tooltip_x = x_value - (x_offset * 2.4)
        if tooltip_x < x_min + 0.4:
            tooltip_x = x_min + 0.4
        tooltip_y = y_value + y_offset
        if tooltip_y > y_max - y_offset:
            tooltip_y = y_value - (y_offset * 4.0)
        if tooltip_y < y_min + y_offset:
            tooltip_y = y_min + y_offset
        self._hover_label.setPos(tooltip_x, tooltip_y)

    def _timestamp_ms_for_x(self, x_value: float) -> int | None:
        if not self._display_bars:
            return None
        if self._time_axis_mode == TimeAxisMode.COMPRESSED:
            index = max(0, min(int(round(x_value)), len(self._compressed_timestamps) - 1))
            return self._compressed_timestamps[index]
        return int(x_value * 1000.0)

    def _bar_by_timestamp_ms(self, timestamp_ms: int) -> OhlcBar | None:
        if self._time_axis_mode == TimeAxisMode.COMPRESSED:
            index = self._compressed_index_by_timestamp.get(timestamp_ms)
            if index is not None and 0 <= index < len(self._display_bars):
                return self._display_bars[index]
        for bar in self._display_bars:
            if bar.timestamp_ms == timestamp_ms:
                return bar
        return None

    def _bar_width_units(self) -> float:
        if self._time_axis_mode == TimeAxisMode.COMPRESSED:
            return 0.94
        return max(self._current_interval_seconds * 0.8, 36.0)

    def _detach_live_price_label(self) -> None:
        if self._live_price_label is None:
            return
        self._live_price_label.hide()
        self._live_price_label.deleteLater()
        self._live_price_label = None

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_live_price_label()
        self._position_hover_label()


def _format_number(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.1f}"


def _format_signed_number(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:+g}"


def _chip_label(label: str, value: str) -> QtWidgets.QLabel:
    chip = QtWidgets.QLabel(f"{label}: {value}")
    if label == "Stream":
        chip.setAlignment(QtCore.Qt.AlignCenter)
    chip.setMinimumWidth(0)
    chip.setSizePolicy(
        QtWidgets.QSizePolicy.Ignored,
        QtWidgets.QSizePolicy.Preferred,
    )
    chip.setStyleSheet(
        "QLabel {"
        "color: #D7E5F8;"
        "background: #13233A;"
        "border: 1px solid #29415F;"
        "border-radius: 9px;"
        "padding: 4px 9px;"
        "font-weight: 600;"
        "}"
    )
    return chip


def _product_anchor_price(product: object) -> float | None:
    for field_name in ("offer", "bid", "strike", "ko_level"):
        value = getattr(product, field_name, None)
        if isinstance(value, (int, float)) and value > 0:
            return float(value)
    return None


def _build_placeholder_bars(anchor_price: float, *, count: int = 60) -> list[OhlcBar]:
    step = max(abs(anchor_price) * 0.00015, 0.5)
    now = int(datetime.now(tz=UTC).timestamp())
    patterns = [
        (-2.8, -1.1, -3.8, 0.6),
        (-1.2, -2.0, -2.8, 1.0),
        (-2.1, 1.0, -3.2, 2.0),
        (0.8, -0.4, -0.8, 2.0),
        (-0.2, 2.1, -1.0, 3.0),
    ]
    bars: list[OhlcBar] = []
    for index in range(count):
        open_delta, close_delta, low_delta, high_delta = patterns[index % len(patterns)]
        drift = (index // len(patterns)) * 0.25 * step
        open_price = anchor_price + open_delta * step + drift
        close_price = anchor_price + close_delta * step + drift
        low_price = min(open_price, close_price) + low_delta * step
        high_price = max(open_price, close_price) + high_delta * step
        bars.append(
            OhlcBar(
                timestamp_ms=(now - (count - index) * 60) * 1000,
                open=open_price,
                high=max(high_price, open_price, close_price),
                low=min(low_price, open_price, close_price),
                close=close_price,
            )
        )
    return bars


def _bar_from_chart_update(
    chart_update: ChartCandleUpdate,
    *,
    interval_seconds: int,
    price_basis: ChartPriceBasis,
) -> OhlcBar | None:
    ohlc = chart_update_ohlc(chart_update, price_basis=price_basis)
    if ohlc is None:
        return None
    open_price, high_price, low_price, close_price = ohlc
    timestamp_ms = chart_update.timestamp_ms
    if timestamp_ms is None:
        timestamp_ms = int(datetime.now(tz=UTC).timestamp() * 1000)
    timestamp_ms = _bucket_timestamp_ms(timestamp_ms, interval_seconds)
    return OhlcBar(
        timestamp_ms=timestamp_ms,
        open=open_price,
        high=max(high_price, open_price, close_price),
        low=min(low_price, open_price, close_price),
        close=close_price,
        volume=chart_update.volume,
    )


def _build_live_price_label(
    text: str,
    color: str,
    parent: QtWidgets.QWidget,
) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text, parent)
    font = QtGui.QFont("Consolas", 9)
    font.setStyleHint(QtGui.QFont.Monospace)
    label.setFont(font)
    label.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
    label.setStyleSheet(
        "QLabel {"
        f"color: {color};"
        "background: #0C1627;"
        f"border: 1px solid {color};"
        "padding: 1px 4px;"
        "border-radius: 2px;"
        "}"
    )
    label.adjustSize()
    label.hide()
    return label


def _build_hover_label() -> pg.TextItem:
    label = pg.TextItem(
        text="",
        anchor=(0, 0),
        fill=QtGui.QColor("#0C1627"),
        border=pg.mkPen("#526784", width=1),
    )
    label.setZValue(10_000)
    label.hide()
    return label


def _hover_label_html(bar: OhlcBar) -> str:
    timestamp = datetime.fromtimestamp(bar.timestamp_ms / 1000.0, UTC).astimezone()
    gap_html = ""
    if bar.previous_close is not None and not isclose(
        bar.previous_close,
        bar.open,
        rel_tol=0.0,
        abs_tol=1e-9,
    ):
        gap_html = (
            "<br><span style='color:#d7a93b'>"
            f"Gap vs clôture précédente: {bar.open - bar.previous_close:+g}</span>"
        )
    return (
        "<div style='font-size: 10pt; line-height: 1.2; color: #D7E5F8;'>"
        f"<b>{timestamp:%Y-%m-%d %H:%M}</b><br>"
        f"O: {bar.open:g}<br>"
        f"H: {bar.high:g}<br>"
        f"L: {bar.low:g}<br>"
        f"C: {bar.close:g}{gap_html}"
        "</div>"
    )


def _bucket_timestamp_ms(timestamp_ms: int, interval_seconds: int) -> int:
    bucket = (timestamp_ms // 1000 // interval_seconds) * interval_seconds
    return bucket * 1000


def _bars_from_price_series(
    series: PriceSeries,
    *,
    price_basis: ChartPriceBasis = ChartPriceBasis.MID,
    anchor_price: float | None = None,  # compatibility
) -> list[OhlcBar]:
    del anchor_price
    bars: list[OhlcBar] = []
    for index, price in enumerate(series.prices):
        timestamp_ms = _parse_price_timestamp_ms(price)
        ohlc = price_ohlc_from_payload(price, price_basis=price_basis)
        if ohlc is None:
            continue
        open_price, high_price, low_price, close_price = ohlc
        bars.append(
            OhlcBar(
                timestamp_ms=timestamp_ms if timestamp_ms is not None else index * 60_000,
                open=float(open_price),
                high=float(high_price),
                low=float(low_price),
                close=float(close_price),
                volume=_first_float_value(price, ["volume", "volumeTraded", "LTV", "TTV"]),
            )
        )
    return bars


def _bars_from_candles(candles: tuple[Candle, ...] | list[Candle]) -> list[OhlcBar]:
    bars: list[OhlcBar] = []
    for candle in candles:
        timestamp_ms = int(candle.timestamp.timestamp() * 1000)
        bars.append(
            OhlcBar(
                timestamp_ms=timestamp_ms,
                open=float(candle.open),
                high=float(candle.high),
                low=float(candle.low),
                close=float(candle.close),
                volume=float(candle.volume) if candle.volume is not None else None,
            )
        )
    return bars


def _parse_price_timestamp_ms(price: dict[str, object]) -> int | None:
    utc_timestamp = price.get("snapshotTimeUTC")
    if utc_timestamp not in (None, ""):
        if isinstance(utc_timestamp, (int, float)):
            return int(float(utc_timestamp))
        parsed = _parse_datetime_string(str(utc_timestamp).strip(), assume_utc=True)
        if parsed is not None:
            return int(parsed.timestamp() * 1000)

    local_timestamp = price.get("snapshotTime")
    if local_timestamp not in (None, ""):
        if isinstance(local_timestamp, (int, float)):
            return int(float(local_timestamp))
        parsed = _parse_datetime_string(str(local_timestamp).strip(), assume_utc=False)
        if parsed is not None:
            return int(parsed.timestamp() * 1000)

    for key in ("snapshot_time", "timestamp", "UTM"):
        value = price.get(key)
        if value in (None, ""):
            continue
        if isinstance(value, (int, float)):
            return int(float(value))
        parsed = _parse_datetime_string(str(value).strip(), assume_utc=True)
        if parsed is not None:
            return int(parsed.timestamp() * 1000)
    return None


def _parse_datetime_string(text: str, *, assume_utc: bool) -> datetime | None:
    patterns = [
        "%Y/%m/%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
    ]
    for pattern in patterns:
        try:
            parsed = datetime.strptime(text, pattern)
            if assume_utc:
                return parsed.replace(tzinfo=UTC)
            local_timezone = datetime.now().astimezone().tzinfo or UTC
            return parsed.replace(tzinfo=local_timezone)
        except ValueError:
            continue
    return None


def _first_float_value(payload: dict[str, object], keys: list[str]) -> float | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, dict):
            for nested_key in ("value", "price", "bid", "offer", "mid", "close"):
                candidate = value.get(nested_key)
                if candidate is not None:
                    value = candidate
                    break
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def _resample_bars(bars: list[OhlcBar], interval_seconds: int) -> list[OhlcBar]:
    if interval_seconds <= 1:
        return list(bars)
    grouped: dict[int, list[OhlcBar]] = {}
    for bar in bars:
        bucket = (bar.timestamp_ms // 1000 // interval_seconds) * interval_seconds
        grouped.setdefault(bucket, []).append(bar)
    resampled: list[OhlcBar] = []
    for bucket in sorted(grouped):
        group = grouped[bucket]
        if not group:
            continue
        resampled.append(
            OhlcBar(
                timestamp_ms=bucket * 1000,
                open=group[0].open,
                high=max(bar.high for bar in group),
                low=min(bar.low for bar in group),
                close=group[-1].close,
                volume=sum(bar.volume or 0.0 for bar in group) or None,
            )
        )
    return resampled


def _map_bars_for_display(bars: list[OhlcBar], mode: TimeAxisMode) -> list[OhlcBar]:
    mapped: list[OhlcBar] = []
    previous_close: float | None = None
    for index, bar in enumerate(bars):
        display_x = bar.timestamp_ms / 1000.0 if mode == TimeAxisMode.REAL else float(index)
        mapped.append(replace(bar, display_x=display_x, previous_close=previous_close))
        previous_close = bar.close
    return mapped


def _map_overlay_series_points(
    series: ChartOverlaySeries,
    display_bars: list[OhlcBar],
    mode: TimeAxisMode,
) -> tuple[tuple[float, float], ...]:
    """Map attested timestamps onto the chart axis without positional guessing."""

    if mode == TimeAxisMode.REAL:
        return tuple(
            (timestamp_ms / 1000.0, value)
            for timestamp_ms, value in series.points
        )
    index_by_timestamp = {
        bar.timestamp_ms: float(index) for index, bar in enumerate(display_bars)
    }
    return tuple(
        (index_by_timestamp[timestamp_ms], value)
        for timestamp_ms, value in series.points
        if timestamp_ms in index_by_timestamp
    )


def _bar_x_value(bar: OhlcBar) -> float:
    return bar.display_x if bar.display_x is not None else (bar.timestamp_ms / 1000.0)


def _minimum_x_span(mode: TimeAxisMode) -> float:
    return 10.0 if mode == TimeAxisMode.COMPRESSED else 60.0


def _x_padding(mode: TimeAxisMode, interval_seconds: int) -> tuple[float, float]:
    if mode == TimeAxisMode.COMPRESSED:
        return (1.2, 0.8)
    return (max(interval_seconds * 1.5, 30.0), max(interval_seconds * 0.6, 15.0))


def _format_axis_timestamp(timestamp: datetime, interval_seconds: int) -> str:
    if interval_seconds >= 86_400:
        return timestamp.strftime("%d %b %Y")
    if interval_seconds >= 3_600:
        return timestamp.strftime("%d %b %H:%M")
    if timestamp.hour == 0 and timestamp.minute == 0:
        return timestamp.strftime("%d %b")
    return timestamp.strftime("%H:%M")


def _format_interval(interval_seconds: int) -> str:
    if interval_seconds % 86_400 == 0:
        return f"{interval_seconds // 86_400} j"
    if interval_seconds % 3_600 == 0:
        return f"{interval_seconds // 3_600} h"
    if interval_seconds % 60 == 0:
        return f"{interval_seconds // 60} min"
    return f"{interval_seconds} s"


CHART_RESOLUTIONS: list[tuple[str, int]] = [
    ("1 Min", 60),
    ("5 Min", 300),
    ("10 Min", 600),
    ("15 Min", 900),
    ("30 Min", 1800),
    ("1 Hour", 3600),
    ("2 Hours", 7200),
    ("4 Hours", 14_400),
    ("1 Day", 86_400),
]

HISTORY_RANGE_KEYS = ["1D", "5D", "1M", "3M", "6M", "1Y", "Max"]
