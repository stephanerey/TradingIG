"""Display only local TradingIG alerts, keyed by their session and exact plan revision."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.market_plans import MarketPlan, MarketPlanDecision
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager


def local_stamp(value: datetime) -> str:
    at = value.astimezone()
    offset = at.strftime("%z")
    return f"{at:%d/%m %H:%M:%S} UTC{offset[:3]}:{offset[3:]}"


def utc_stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


@dataclass(frozen=True)
class PlanAlert:
    market: str
    reference_epic: str
    source: str
    side: SignalSide
    plan_id: str
    revision: int
    at: datetime
    until: datetime
    expires: datetime
    state: str = "active"

    @property
    def key(self) -> tuple:
        return (self.market, self.reference_epic, self.plan_id, self.source, self.side,
                self.revision, self.until, self.expires)

    @property
    def scenario_key(self) -> tuple:
        return (self.plan_id, self.side.value, self.revision, self.until, self.expires, self.source)

    @classmethod
    def from_plan(cls, plan: MarketPlan) -> PlanAlert:
        return cls(
            plan.market.value, plan.reference_epic, plan.origin, plan.side, plan.plan_id,
            plan.revision, plan.evaluated_at_utc or plan.created_at_utc, plan.entry_until_utc,
            plan.expires_at_utc,
        )


def _retired_state(alert: PlanAlert, now: datetime, current: dict) -> str:
    if now >= alert.until:
        return "expired"
    plan = current.get(alert.key[:5])
    if plan is None or plan.reason == "STRUCTURE_REVISED":
        return "replaced"
    if plan.reason == "PLAN_EXPIRED":
        return "expired"
    if plan.decision in (MarketPlanDecision.DISCARDED, MarketPlanDecision.REJECT_AT_PRICE):
        return "invalid"
    return "replaced" if alert.revision != plan.revision else "ended"


class PlanAlertsPage(QtWidgets.QWidget):
    """Keep the session log and link each record to its current market analysis."""

    analysis_requested = QtCore.pyqtSignal(str)

    def __init__(self, language: LanguageManager) -> None:
        super().__init__()
        self._language = language
        self._scope: object = None
        self._records: tuple[PlanAlert, ...] = ()
        self.setObjectName("planAlertsPage")
        layout = QtWidgets.QVBoxLayout(self)
        self.title = QtWidgets.QLabel()
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.table = QtWidgets.QTableWidget(0, 7)
        self.table.setObjectName("localAlerts")
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.cellActivated.connect(self._open_selected)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.table, 1)
        self.detail = QtWidgets.QLabel()
        self.detail.setTextFormat(QtCore.Qt.PlainText)
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        layout.addWidget(self.detail)
        self.open_button = QtWidgets.QPushButton()
        self.open_button.clicked.connect(self._open_selected)
        layout.addWidget(self.open_button, 0, QtCore.Qt.AlignRight)
        self.retranslate_ui()

    @property
    def active(self) -> tuple[PlanAlert, ...]:
        return tuple(a for a in self._records if a.state == "active")

    def reset(self) -> None:
        self._scope = None
        self._records = ()
        self._refresh()

    def update_alerts(
        self, scope: object, plans: tuple[MarketPlan, ...], now: datetime,
    ) -> None:
        if self._scope != scope:
            self.reset()
            self._scope = scope
        previous = {a.key: a for a in self.active}
        available = {}
        current = {}
        for plan in plans:
            alert = PlanAlert.from_plan(plan)
            current[alert.key[:5]] = plan
            if (plan.decision is MarketPlanDecision.ACTIVE and plan.trigger_confirmed
                    and plan.side is not SignalSide.FLAT and alert.at <= now < alert.until):
                # The engine updates evaluation time on every quote. Keep the alert time.
                available[alert.key] = previous.get(alert.key, alert)
        retired = tuple(
            replace(alert, state=_retired_state(alert, now, current))
            for key, alert in previous.items() if key not in available
        )
        history = tuple(a for a in self._records if a.state != "active")
        records = (
            *sorted(available.values(), key=lambda a: (a.at, a.market, a.plan_id), reverse=True),
            *retired,
            *history,
        )
        if records != self._records:
            self._records = records
            self._refresh()

    def _text(self, french: str, english: str) -> str:
        return french if self._language.locale == "fr_FR" else english

    def _label(self, alert: PlanAlert) -> str:
        return {
            "active": self._text("Active", "Active"),
            "expired": self._text("Expirée", "Expired"),
            "replaced": self._text("Remplacée", "Replaced"),
            "invalid": self._text("Invalidée", "Invalidated"),
            "ended": self._text("Terminée", "Ended"),
        }[alert.state]

    def _side(self, alert: PlanAlert) -> str:
        if alert.side is SignalSide.BUY:
            return self._text("Achat", "Buy")
        return self._text("Vente", "Sell")

    def _source(self, alert: PlanAlert) -> str:
        return self._text("IA", "AI") if alert.source == "ai" else self._text(
            "Technique", "Technical"
        )

    def describe(self, alert: PlanAlert) -> str:
        name = self._language.text(f"watch.market.{alert.market.lower()}")
        return (
            f"{name} · {self._side(alert)} · {self._source(alert)} v{alert.revision}"
            f" · {local_stamp(alert.at)}"
        )

    def retranslate_ui(self) -> None:
        self.table.setHorizontalHeaderLabels([
            self._text("Valeur", "Market"), "Source", self._text("Sens", "Side"),
            self._text("État", "State"), self._text("Heure", "Time"),
            self._text("Fin d’entrée", "Entry expiry"), self._text("Référence", "Reference"),
        ])
        self.open_button.setText(self._text("Voir l’analyse actuelle", "Open current analysis"))
        self._refresh()

    def _refresh(self) -> None:
        active = len(self.active)
        self.title.setText(self._text(
            f"Alertes TradingIG · {active} active(s) sur {len(self._records)}"
            " · Session en cours uniquement · Aucune alerte créée chez IG",
            f"TradingIG alerts · {active} active of {len(self._records)}"
            " · Current session only · No alerts created at IG",
        ))
        selection = self._selected()
        with QtCore.QSignalBlocker(self.table):
            self.table.clearSelection()
            self.table.setRowCount(len(self._records))
            for index, record in enumerate(self._records):
                values = [
                    self._language.text(f"watch.market.{record.market.lower()}"),
                    f"{self._source(record)} v{record.revision}", self._side(record),
                    self._label(record), local_stamp(record.at), local_stamp(record.until),
                    record.reference_epic,
                ]
                for column, value in enumerate(values):
                    cell = QtWidgets.QTableWidgetItem(value)
                    if column == 0:
                        cell.setData(QtCore.Qt.UserRole, record)
                    if column in (4, 5):
                        cell.setToolTip(utc_stamp(record.at if column == 4 else record.until))
                    self.table.setItem(index, column, cell)
                if selection and selection.key == record.key and selection.at == record.at:
                    self.table.setCurrentCell(index, 0)
        self._selection_changed()

    def _selected(self) -> PlanAlert | None:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            return self.table.item(rows[0].row(), 0).data(QtCore.Qt.UserRole)
        return None

    def _selection_changed(self) -> None:
        alert = self._selected()
        self.open_button.setEnabled(alert is not None)
        if alert is not None:
            self.detail.setText(
                f"{self._label(alert)} · {alert.plan_id} v{alert.revision} · "
                f"{utc_stamp(alert.at)} → {utc_stamp(alert.until)}"
            )
        else:
            self.detail.clear()

    def _open_selected(self) -> None:
        alert = self._selected()
        if alert and alert in self._records:
            self.analysis_requested.emit(alert.market)

