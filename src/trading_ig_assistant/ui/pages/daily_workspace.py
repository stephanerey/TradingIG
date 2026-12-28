"""Daily layout over the existing Scanner, chart, Plans and order controls."""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.ui.models.market_selection import MarketSelection, MarketSession
from trading_ig_assistant.ui.pages.trading_workspace import (
    FollowedMarketRow,
    TradingWorkspace,
    _label,
    _RowsModel,
    _TableRow,
)
from trading_ig_assistant.utils.redaction import mask_identifier

_COLUMNS = ("instrument", "bid", "ask", "change", "technical", "opinion", "situation")


class DailyWorkspace(TradingWorkspace):
    """The selection is independent of model indexes and never carries an order intent."""

    market_changed = QtCore.pyqtSignal(str)
    contract_focused = QtCore.pyqtSignal(str)
    manual_tool_changed = QtCore.pyqtSignal(bool)
    favourite_requested = QtCore.pyqtSignal(object)
    remove_requested = QtCore.pyqtSignal(str)
    mode_changed = QtCore.pyqtSignal(str)

    def __init__(self, language, config, manual=None):
        self._mounted = False
        self._demo_cards = {}
        self.selection: MarketSelection | None = None
        self.session = MarketSession()
        self.plans = self.chart_page = None
        self._bindings = config.product_market_bindings
        self._account_label_masked = self._order_ref = ""
        self._products: dict[str, ProductRowVM] = {}
        self._quote_source = None
        self._focused_contract = ""
        self._ticket_context = None
        self._scope_chosen = False
        self._pilot_quote = None, -1
        self._sort = None
        self._ordered_keys: list[str] = []
        self._choices: dict[str, MarketSelection] = {}
        self._updating = False
        self._switching = False
        super().__init__(language)
        self._price_render = QtCore.QTimer(self)
        self._price_render.setSingleShot(True)
        self._price_render.setInterval(50)
        self._price_render.timeout.connect(self._render_market)
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)
        layout = self.layout()
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(4)
        self._title.hide()
        self._account_label.setWordWrap(False)
        self._band.hide()
        self.pause_button.setToolTip(self._d("pause_effect"))
        self.pause_button.setAccessibleDescription(self._d("pause_effect"))
        self._followed_title.hide()
        self.list_scope = QtWidgets.QComboBox()
        self.list_filter = QtWidgets.QComboBox()
        for value in ("favourites", "universe"):
            self.list_scope.addItem("", value)
        for value in ("all", "watch", "opportunities"):
            self.list_filter.addItem("", value)
        self.list_scope.currentIndexChanged.connect(self._scope_changed)
        self.list_filter.currentIndexChanged.connect(self._filter_changed)
        self.favourite = QtWidgets.QPushButton()
        self.favourite.clicked.connect(self._toggle_favourite)
        self.proposals = QtWidgets.QPushButton()
        self.proposals.setCheckable(True)
        self.proposals.toggled.connect(self._toggle_scanner)
        for i, widget in enumerate((self.list_scope, self.list_filter, self.proposals)):
            self._market_tools.insertWidget(i, widget)
        self._market_tools.insertStretch(3, 1)
        self._market_tools.addWidget(self.favourite)
        self._followed_model = _RowsModel(language, tuple("daily." + key for key in _COLUMNS))
        table = self.followed_table
        table.clicked.disconnect(self._open_followed)
        table.setModel(self._followed_model)
        table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        table.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        table.verticalHeader().setDefaultSectionSize(max(26, table.fontMetrics().height() + 10))
        head = table.horizontalHeader()
        head.setSectionsClickable(True)
        head.setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
        head.setStretchLastSection(True)
        head.sectionClicked.connect(self._sort_by)
        for i, sample in enumerate(("US Tech 100 au comptant (1$)", "≈ 000000,00",
                                    "≈ 000000,00", "+100,00 %", "Signal technique",
                                    "Non disponible", "Situation")):
            table.setColumnWidth(i, table.fontMetrics().horizontalAdvance(sample) + 32)
        table.selectionModel().currentRowChanged.connect(self._open_followed)
        self.tabs.setTabVisible(1, False)
        self.tabs.tabBar().hide()
        self._opportunity_spacer.hide()
        self.proposal_panel.hide()
        self.proposal_panel.setMinimumHeight(0)
        self.body = QtWidgets.QStackedWidget()
        self.body.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)
        self.split = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.body.addWidget(self.split)
        self.body.addWidget(self.proposal_panel)
        layout.addWidget(self.body, 1)
        self.right = QtWidgets.QWidget()
        right = QtWidgets.QVBoxLayout(self.right)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(3)
        self.summary = _label()
        self.summary.setObjectName("selectedMarketSummary")
        self.summary.setProperty("role", "accountIdentity")
        self.summary.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        right.addWidget(self.summary)
        self.details = QtWidgets.QTabWidget()
        self.details.setUsesScrollButtons(True)
        right.addWidget(self.details, 1)
        self.analysis = QtWidgets.QWidget()
        self.analysis_layout = QtWidgets.QVBoxLayout(self.analysis)
        self.analysis_layout.setContentsMargins(5, 3, 5, 3)
        self.scanner_info = QtWidgets.QTextBrowser()
        self.scanner_info.setMaximumHeight(90)
        self.scanner_info.setMinimumHeight(42)
        self.scanner_info.setObjectName("selectedScannerReasons")
        self.scanner_info.hide()
        self.analysis_layout.addWidget(self.scanner_info)
        self.details.addTab(self.analysis, "")
        self.intraday = None
        self.ticket = None
        self._sizes = list(config.workspace.splitter_sizes)
        self._mounted = True
        self.retranslate_ui()

    def set_demo_cards(self, cards) -> None:
        if self._demo_cards != cards:
            self._demo_cards = cards
            if self.chart_page:
                self.chart_page.set_decision_signals({
                    epic: c.signal_id for epic, c in cards.items() if c.signal_id
                })
            self._render_market()

    def install_chart(self, chart) -> None:
        chart.integrate_chart()
        self.chart_page = chart
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setWidget(chart)
        self.split.addWidget(scroll)
        self.split.addWidget(self.right)
        self.split.setSizes(self._sizes if len(self._sizes) == 2 and min(self._sizes) > 0
                            else [600, 450])
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 1)
        self._sync_selection()

    def install_ticket(self, ticket) -> None:
        self.ticket = ticket
        self.details.addTab(ticket, self._d("ticket"))
        ticket.manual_tool_open.connect(self.manual_tool_changed)
        self._sync_selection()

    def install_intraday(self, panel) -> None:
        self.intraday = panel
        self.details.addTab(panel, self._d("intraday"))
        self.details.currentChanged.connect(self._sync_summary)

    def install_market_plans(self, panel, quote_source=None) -> None:
        self._quote_source = quote_source
        self.plans = panel
        toolbar = panel.integrate(self._language)
        self.layout().insertWidget(1, toolbar)
        self.analysis_layout.addWidget(panel, 1)
        panel.rows_changed.connect(self._plans_changed)
        self._plans_changed()

    def _plans_changed(self):
        if not self._scope_chosen and not self._followed and self.plans.rows:
            with QtCore.QSignalBlocker(self.list_scope):
                self.list_scope.setCurrentIndex(1)
        self._render_market()

    def _d(self, key):
        return self._language.text("daily." + key)

    def _toggle_scanner(self, active):
        self.body.setCurrentIndex(int(active))
        if not active:
            self._close_detail()

    def _render_status(self):
        super()._render_status()
        if hasattr(self, "v2_binding"):
            self.pause_button.hide()
            self._account_label.hide()
        if self._mounted:
            self.mode_changed.emit(self._d(self._mode))
            self._update_market_header()

    def _render_ledger(self):
        # The account views consume ledger_snapshot and ledger_changed directly.
        pass

    def _render_opportunities(self, *_):
        super()._render_opportunities()
        if self._mounted:
            self.proposals.setText(f"{self._d('proposals')} ({len(self._opportunities)})")
            self.proposals.setEnabled(bool(self._opportunities))
            if not self._opportunities:
                self.proposals.setChecked(False)
            self._opportunity_spacer.hide()
            self._render_market()

    def _change_text(self, product):
        if not product or product.product_type == "option":
            return "—"
        if product.percent_change is not None:
            value = format(product.percent_change, "+.2f")
            return (value.replace(".", ",") if self._language.locale == "fr_FR" else value) + " %"
        if product.net_change is not None:
            return self._number(product.net_change) + " pts"
        return "—"

    def _contract(self, epic):
        return MarketSelection.contract(
            self.session, epic, self._products.get(epic), self._bindings,
        )

    def _items(self):
        if self.list_scope.currentIndex() == 0:
            for item in self._followed:
                choice = self._contract(item.id)
                if item.market and not choice.market:
                    choice = replace(choice, market=item.market, reference=item.reference_epic)
                yield choice, item
        elif self.plans:
            for row in self.plans.rows:
                yield (
                    MarketSelection(self.session, row.market, row.reference_epic),
                    FollowedMarketRow("@" + row.market, row.name, technical=row.bias),
                )

    def _quote_detail(self, product):
        if not product:
            return ""
        fr = self._language.locale == "fr_FR"
        stamp = product.provenance.observed_at_utc
        when = (f"{stamp.astimezone():%d/%m %H:%M:%S %Z} · {stamp:%Y-%m-%d %H:%M:%S} UTC"
                if stamp else "")
        basis = ""
        if self._change_text(product) != "—":
            basis = ("Variation IG · base non fournie" if fr else
                     "IG change · reference not provided")
        expiry = product.expiry if product.expiry != "-" else ""
        return " · ".join(filter(None, (expiry, product.currency, when, basis)))

    def _render_market(self):
        if not self._mounted:
            return
        self._update_market_header()
        self._render_list()

    def _update_market_header(self):
        self._account_label.setText("   ·   ".join(filter(None, (
            self._status, self._tendency, self._coverage,
        ))))
        self._account_label.setToolTip("\n".join(filter(None, (
            self._status, self._tendency, self._coverage, self._upcoming,
        ))))

    def _render_list(self):
        if self._followed and not self._scope_chosen and self.list_scope.currentIndex():
            with QtCore.QSignalBlocker(self.list_scope):
                self.list_scope.setCurrentIndex(0)
            self.selection = None
        visible, choices = [], {}
        for choice, item in self._items():
            plan = self.plans.row_for(choice.market) if self.plans else None
            product = self._products.get(choice.epic or choice.reference)
            ready = next((p for p in self._opportunities
                          if p.ready and p.epic == choice.epic and choice.epic), None)
            plan = self._for_contract(plan, choice.epic)
            simulated = bool(plan and plan.simulated_epic and (
                not choice.epic or choice.epic == plan.simulated_epic
            ))
            opportunity = bool(ready or simulated)
            scanner = self._scanner_summaries.get(choice.epic or choice.reference)
            blocked = (choice.epic or choice.reference) in self._scanner_blocked
            watch = (scanner and not blocked) or bool(plan and (
                plan.alert_active or plan.decision_tone in ("waiting", "ready")
            ))
            v2 = getattr(self, "v2_binding", None)
            current = v2.cards.get(choice.epic) if v2 else None
            if v2:
                watch = bool(current and not current.ended)
                opportunity = bool(watch and current.ticket and current.ticket.ok)
            if self.list_filter.currentIndex() == 1 and not (watch or opportunity):
                continue
            if self.list_filter.currentIndex() == 2 and not opportunity:
                continue
            card = self._demo_cards.get(choice.epic)
            status = (card.summary if card else
                      self._situation(item, plan, ready, simulated, scanner))
            technical = item.technical
            if not card and (not choice.epic or technical in ("", "—")) and plan:
                if plan.bias != "—":
                    technical = f"M5 · {plan.bias}"
            if card and card.direction:
                technical = f"{card.direction} · {card.strength}"
            prices = ("—", "—")
            if product:
                marker = "≈ " if item.quote.startswith("≈") or not choice.epic else ""
                prices = tuple(marker + self._number(v) if v is not None else "—"
                               for v in (product.bid, product.offer))
            opinion = card.opinion if card else plan.opinion if plan else "—"
            tooltip = ""
            if v2:
                observation = v2.plans.v2_book.get(choice.market, "bias")
                opinion = "En attente"
                if observation:
                    opinion = (
                        {"LONG": "Haussier", "SHORT": "Baissier", "NEUTRAL": "Neutre"}.get(
                            observation.value, observation.value
                        ) if observation.valid(v2.service.clock()) else "Expiré"
                    )
                technical = "Voir indicateurs"
                status = v2.plans.seance.issues.get(choice.epic, "Aucun plan actif")
                if current:
                    from trading_ig_assistant.ui.pages.session_v2 import scenario_name

                    technical = scenario_name(current.plan.scenario)
                    status = f"{current.state} · {current.reason}"
                    tooltip = f"{current.plan.revision} · {current.progress}"
                card = None
                scanner = None
                blocked = False
            choices[choice.key] = choice
            visible.append(_TableRow(choice.key, (
                item.label, *prices, self._change_text(product),
                (technical.replace(".", ",") if self._language.locale == "fr_FR"
                 else technical) or "—",
                opinion, status,
            ), "\n".join(filter(None, (
                choice.epic or choice.reference, self._quote_detail(product),
                tooltip if v2 else card.detail if card else " · ".join(filter(None, (
                    item.detail, item.reason, self._d("score"),
                ))),
            ))), situation_tone=(
                card.tone if card else
                ("blocked" if blocked else "waiting") if scanner and status == scanner else ""
            )))
        if self._sort:
            if not self._ordered_keys:
                col, reverse = self._sort
                def sort_key(row):
                    value = row.values[col]
                    if col in (1, 2, 3):
                        number = value.removeprefix("≈ ").removesuffix(" %").removesuffix(" pts")
                        return (Decimal(number.replace(",", ".")) if number != "—"
                                else Decimal("-Inf"))
                    return value.casefold()
                visible.sort(key=sort_key, reverse=reverse)
            else:
                order = {k: i for i, k in enumerate(self._ordered_keys)}
                visible.sort(key=lambda row: order.get(row.key, len(order)))
            self._ordered_keys = [row.key for row in visible]
        self._choices = choices
        self._updating = True
        try:
            self._followed_model.set_rows(tuple(visible))
            self._resize_rows()
            binding = getattr(self, "v2_binding", None)
            self.followed_table.setVisible(
                bool(visible) and (not binding or not binding.tabs.currentIndex())
            )
            self._followed_empty.setVisible(
                not visible and (not binding or not binding.tabs.currentIndex())
            )
            self._followed_empty.setText(
                self._text("followed_empty")
                if not self._followed and not self.list_scope.currentIndex()
                else ("Aucune valeur pour ce filtre." if self._language.locale == "fr_FR"
                      else "No markets match this filter.")
            )
            if self.selection is None and visible:
                self.selection = choices[visible[0].key]
                self.market_changed.emit(self.selection.market)
            self._restore_selection()
        finally:
            self._updating = False
        self._sync_selection()

    def _for_contract(self, plan, epic):
        if not plan or not epic or plan.reference_epic == epic:
            return plan
        direction = dict(plan.contract_drafts).get(epic)
        fr = self._language.locale == "fr_FR"
        reference = "Référence" if fr else "Reference"
        reason = "Voir la fiche du contrat" if fr else "See contract details"
        decision, reason, bias = dict(plan.contract_states).get(
            epic, (f"{reference} {plan.reference_epic}", reason, "—"),
        )
        return replace(
            plan, simulated_epic=epic if direction else "", direction=direction or "",
            alert_active=False, decision_tone="waiting" if bias != "—" else "preparing", bias=bias,
            decision=self._language.text("status.paper") if direction else decision,
            motivation=direction or reason,
        )

    def _situation(self, item, plan, ready, simulated, scanner):
        if ready:
            return f"Scanner · {self._side(ready.side)} · {ready.status}"
        if simulated:
            return f"{self._language.text('status.paper')} · {plan.direction}"
        if scanner:
            return scanner
        if plan:
            return " · ".join(dict.fromkeys(filter(None, (plan.decision, plan.motivation))))
        return item.reason.split(" · ")[-1] or self._d("waiting")

    def _resize_rows(self):
        table = self.followed_table
        rows = len(self._followed_model.rows)
        height = table.horizontalHeader().sizeHint().height()
        compact = self.height() < 660
        count = min(rows, 3 if compact else max(5, min(8, self.height() // 155)))
        height += count * table.verticalHeader().defaultSectionSize() + 2 * table.frameWidth()
        if table.horizontalHeader().length() > table.width() - 3:
            height += table.horizontalScrollBar().sizeHint().height()
        if height != table.maximumHeight():
            table.setFixedHeight(height)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if self._mounted:
            self._resize_rows()

    def _sort_by(self, column):
        self._sort = column, bool(self._sort == (column, False))
        head = self.followed_table.horizontalHeader()
        head.setSortIndicator(column, QtCore.Qt.DescendingOrder if self._sort[1]
                              else QtCore.Qt.AscendingOrder)
        head.setSortIndicatorShown(True)
        self._ordered_keys = []
        self._render_market()

    def _scope_changed(self, *_):
        self._scope_chosen = True
        self._ordered_keys = []
        self._render_market()
        if self._choices and (not self.selection or self.selection.key not in self._choices):
            if not self.select(next(iter(self._choices.values()))):
                with QtCore.QSignalBlocker(self.list_scope):
                    self.list_scope.setCurrentIndex(1 - self.list_scope.currentIndex())
                self._render_market()

    def _filter_changed(self, *_):
        self._ordered_keys = []
        self._render_market()

    def _restore_selection(self):
        key = self.selection.key if self.selection else None
        table = self.followed_table
        index = next((i for i, r in enumerate(self._followed_model.rows) if r.key == key), None)
        with QtCore.QSignalBlocker(table.selectionModel()):
            if index is None:
                table.selectionModel().clear()
            elif table.currentIndex().row() != index or not table.selectionModel().hasSelection():
                table.selectRow(index)

    def _open_followed(self, index, *_):
        if not self._updating and index.isValid():
            choice = self._choices.get(index.data(QtCore.Qt.UserRole))
            if choice:
                self.select(choice)

    def select(self, choice: MarketSelection) -> bool:
        if self._switching or self.session != choice.session:
            return False
        self._scope_chosen = True
        if choice != self.selection:
            if not self.can_leave() or self.session != choice.session:
                self._restore_selection()
                return False
            self.selection = choice
            self.market_changed.emit(choice.market)
            if self.details.currentWidget() is not self.intraday:
                self._select_analysis()
            if self.chart_page:
                self.chart_page.tabs.setCurrentIndex(0)
        self.proposals.setChecked(False)
        self._restore_selection()
        self._sync_selection()
        return True

    def _select_analysis(self):
        binding = getattr(self, "v2_binding", None)
        self.details.setCurrentWidget(binding.panel if binding else self.analysis)

    def can_leave(self):
        ticket = self.ticket
        if ticket is not None:
            if ticket.dirty:
                if self._switching:
                    return False
                self._switching = True
                try:
                    decision = QtWidgets.QMessageBox.question(
                        self, self._d("ticket"), self._d("discard"),
                        QtWidgets.QMessageBox.Discard | QtWidgets.QMessageBox.Cancel,
                        QtWidgets.QMessageBox.Cancel,
                    )
                    if decision != QtWidgets.QMessageBox.Discard:
                        return False
                finally:
                    self._switching = False
            ticket.discard()
        return True

    def open_market(self, market):
        row = self.plans.row_for(market) if self.plans else None
        if not row:
            return False
        if not self.select(MarketSelection(self.session, row.market, row.reference_epic)):
            return False
        self._select_analysis()
        self.list_scope.setCurrentIndex(1)
        self.list_filter.setCurrentIndex(0)
        return True

    def open_product(self, row):
        if row != self._products.get(row.epic):
            return False
        if not self.select(self._contract(row.epic)):
            return False
        self.list_filter.setCurrentIndex(0)
        with QtCore.QSignalBlocker(self.list_scope):
            self.list_scope.setCurrentIndex(0)
        self._render_market()
        return True

    def _toggle_favourite(self):
        choice = self.selection
        if not choice or not choice.epic:
            self.add_market_requested.emit()
        elif any(r.id == choice.epic for r in self._followed):
            if self.can_leave() and self.session == choice.session:
                self.remove_requested.emit(choice.epic)
        elif choice.matches(self._products.get(choice.epic)):
            self.favourite_requested.emit(self._products[choice.epic])

    def set_session(self, header: AccountHeaderVM) -> None:
        if header.generation_id < self.session.generation:
            return
        env = (header.ig_environment or "").upper()
        connected = bool(header.ig_rest_status == "connected" and header.account_id)
        account = header.account_id if connected else ""
        new = MarketSession(header.generation_id, env, opaque_ig_account_ref(account), connected)
        if new == self.session:
            return
        self.session = new
        self.set_ledger(())
        self._account_label_masked = mask_identifier(account) if account else "—"
        self._order_ref = opaque_ig_account_ref(
            f"live:{account}" if env == "LIVE" else account
        ) if account else ""
        self._scope_chosen = False
        with QtCore.QSignalBlocker(self.list_scope), QtCore.QSignalBlocker(self.list_filter):
            self.list_scope.setCurrentIndex(0)
            self.list_filter.setCurrentIndex(0)
        self._price_render.stop()
        self._products.clear()
        self._demo_cards.clear()
        self._ordered_keys.clear()
        self._pilot_quote = None, -1
        self._followed = self._opportunities = self._scanner_readiness = ()
        self._scanner_references = ()
        self._scanner_summaries = {}
        self._scanner_blocked = frozenset()
        self.selection = None
        self._ticket_context = None
        if self.plans:
            self.plans.clear_observations()
        self._opportunity_model.clear_checked()
        self._render_opportunities()
        self._close_detail()
        if self.ticket:
            self.ticket.discard()
        if self.chart_page:
            self.chart_page.reset_market_session()
        self._select_analysis()
        self._focus_contract("")
        self.market_changed.emit("")
        self._render_market()

    def set_catalogue(self, snapshot: CatalogueVM):
        if snapshot.generation_id != self.session.generation:
            return
        selected = self.selection
        previous = self._products
        self._products = {row.epic: row for row in snapshot.rows}
        # Only the list paint can wait. Expose every PRICE to the active ticket
        # immediately and never postpone a contract, account or status change.
        if previous and len(previous) == len(self._products) and all(
            (old := previous.get(row.epic)) is row or (
                old is not None and row.provenance.source == "ig-lightstreamer"
                and old.status == row.status and old.expiry == row.expiry
                and old.product_type == row.product_type and old.currency == row.currency
                and old.exact_identity == row.exact_identity and old.cfd_terms == row.cfd_terms
                and old.provenance.availability == row.provenance.availability
            )
            for row in snapshot.rows
        ):
            self._sync_ticket()
            if not self._price_render.isActive():
                self._price_render.start()
            return
        self._price_render.stop()
        if (selected and selected.epic in self._products and not selected.expiry
                and not (self.ticket and self.ticket.dirty)):
            self.selection = replace(selected, expiry=self._products[selected.epic].expiry or "")
        self._render_market()

    def set_pilot_quote(self, quote, generation):
        if generation == self.session.generation:
            super().set_pilot_quote(quote, generation)
            self._sync_ticket()

    def _sync_ticket(self):
        if self.ticket is None:
            return
        choice = self.selection
        current = self.session
        row = self._products.get(choice.epic) if choice and choice.epic else None
        quote, generation = self._pilot_quote
        if choice and choice.epic and self.ticket.dirty and not choice.matches(row):
            self._ticket_context = None
            self.ticket.suspend_contract()
            return
        valid = choice and choice.session == current and choice.matches(row)
        contract = row if valid else None
        reference = self._products.get(choice.reference) if choice else None
        pilot = quote if current.connected and generation == current.generation else None
        observed = (self._quote_source(current, row.epic)
                    if self._quote_source and current.connected and valid else None)
        exact, fx = (
            self.ticket.current_quotes(contract, current.generation) if current.connected
            else (None, None)
        )
        context = current, choice, contract, reference, pilot, observed, exact, fx
        if context == self._ticket_context:
            return
        self._ticket_context = context
        self.ticket.set_contract(
            contract, generation=current.generation, environment=current.environment,
            account_ref=current.account_ref, account_label=self._account_label_masked,
            order_account_ref=self._order_ref, reference=reference,
            pilot_quote=pilot, contract_quote=observed, exact_quote=exact, fx_quote=fx,
        )

    def _focus_contract(self, epic: str) -> None:
        if epic != self._focused_contract:
            self._focused_contract = epic
            self.contract_focused.emit(epic)

    def _sync_selection(self):
        choice = self.selection
        epic = choice.epic if choice else ""
        self._focus_contract(epic if self.session.connected else "")
        market = choice.market if choice else ""
        row = self._products.get(epic)
        followed = next((r for r in self._followed if r.id == epic), None)
        if self.plans:
            self.plans.select_market(market, epic)
        plan = self.plans.row_for(market) if self.plans else None
        plan = self._for_contract(plan, epic)
        self.favourite.setText(self._d("choose" if not epic else "remove" if followed else "add"))
        self.favourite.setEnabled(not epic or bool(followed or choice.matches(row)))
        if self.chart_page:
            target = epic or (choice.reference if choice else "")
            selected = self._products.get(target)
            if choice and epic and not choice.matches(selected):
                selected = None
                if row is not None:
                    target = ""
            self.chart_page.tabs.setTabVisible(3, bool(followed and selected))
            self.chart_page.focus_contract(
                target, selected, tuple(self._products[r.id] for r in self._followed
                                        if r.id in self._products),
            )
        self._sync_ticket()
        name = (row.name if row and choice.matches(row) else epic) or (
            plan.name if plan else self._d("pick")
        )
        if row and choice.matches(row) and not followed:
            name += " · " + self._d("outside")
        reasons = []
        if choice:
            scanner = self._scanner_summaries.get(epic or choice.reference)
            if scanner:
                reasons.append(scanner)
            for ref in dict.fromkeys((epic, choice.reference)):
                if ref and ref in self._scanner_references:
                    line = self._scanner_readiness[self._scanner_references.index(ref)]
                    text = line if isinstance(line, str) else " · ".join(p.text for p in line)
                    reasons.append(f"Scanner · {ref}\n{text}")
        if choice:
            reasons.append(self._quote_detail(self._products.get(epic or choice.reference)))
        if followed:
            reasons.extend([followed.reason, followed.detail, followed.news,
                            followed.quote, self._d("score")])
        card = self._demo_cards.get(epic)
        self.scanner_info.setMaximumHeight(240 if card else 90)
        self.scanner_info.setMinimumHeight(108 if card else 42)
        if card:
            reasons = [card.detail, self._quote_detail(self._products.get(epic))]
        reason = "\n".join(filter(None, reasons))
        if self.scanner_info.toPlainText() != reason:
            bar = self.scanner_info.verticalScrollBar()
            same = self.scanner_info.property("market") == (epic or market)
            position = bar.value() if same else 0
            self.scanner_info.setProperty("market", epic or market)
            self.scanner_info.setPlainText(reason)
            bar.setValue(position)
        self.scanner_info.setVisible(bool(reason))
        action = card.summary if card else plan.decision if plan else self._d("waiting")
        summary = f"{name} · {action}"
        if self.list_filter.currentIndex() and choice and choice.key not in self._choices:
            summary += (" · Hors filtre" if self._language.locale == "fr_FR" else " · Filtered out")
        if plan and not card:
            summary += f" · {plan.motivation}"
        self._summary_name, self._summary_text = name, summary
        self._sync_summary()
        if hasattr(self, "v2_binding"):
            self.v2_binding._show()

    def _sync_summary(self):
        # Changing the observation tab never refreshes a ticket or requests a price.
        summary = self._summary_text
        if self.details.currentWidget() is self.intraday:
            summary = f"{self._summary_name} · {self._d('intraday')}"
        self.summary.setToolTip(summary)
        self.summary.setText(summary)

    def retranslate_ui(self, *_):
        super().retranslate_ui()
        if not self._mounted:
            return
        self.pause_button.setText(self._d("pause"))
        self.pause_button.setToolTip(self._d("pause_effect"))
        self.add_market_button.setText(self._d("search"))
        self.favourite.setToolTip(self._d("local"))
        for combo in (self.list_filter, self.list_scope):
            for i in range(combo.count()):
                combo.setItemText(i, self._d(combo.itemData(i)))
        self.list_scope.setToolTip(self._d("local"))
        self.details.setTabText(0, self._d("analysis"))
        if self.intraday is not None:
            self.details.setTabText(self.details.indexOf(self.intraday), self._d("intraday"))
        if self.ticket:
            self.details.setTabText(1, self._d("ticket"))
            self.ticket.retranslate_ui()
        self._sync_selection()

