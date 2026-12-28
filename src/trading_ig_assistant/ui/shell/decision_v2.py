"""Composition du bureau V2 et séparation entre fil graphique et décisions."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from decimal import ROUND_CEILING, Decimal

from PyQt5 import QtCore as C
from PyQt5 import QtWidgets as W

from trading_ig_assistant.ui.pages.indicators_v2 import IndicatorsV2
from trading_ig_assistant.ui.pages.readiness_v2 import PARIS, PREF, Preparation, money
from trading_ig_assistant.ui.pages.risk_v2 import RiskSettings
from trading_ig_assistant.ui.pages.session_v2 import PlanPanel, fmt
from trading_ig_assistant.ui.pages.strategy_health import StrategyHealthPage
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.funding import REFERENCES, matches
from trading_ig_assistant.v2.runtime import FIELDS, OPTIONAL, Session

LOGGER = logging.getLogger(__name__)


class DecisionBinding(C.QObject):
    def __init__(self, window, path, journal):
        from trading_ig_assistant.v2.native import ManualGuard

        super().__init__(window)
        self.window = window
        self.workspace = w = window.daily
        self.plans = window._market_plans
        self.plans.seance.v2_monitoring = True
        self.service = s = Session(
            path, window._trading_runtime, window._config, window._trading_controller.demo_guard
        )
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="decision-v2")
        self.future = None
        self._stop_receipt = None
        self.closed = False
        self.commands = []
        self.scope = ""
        self.scope_id = None
        self.settings = {}
        self.cards = {}
        self.assigned = {}
        self._selected = ""
        self._review = set()
        self._last_config = None
        self.session = None
        self._bindings = None
        self._connection_interrupted = False
        self.plans.v2_result.connect(self._analysis)
        self.plans.openai_activity_received.connect(self._usage, C.Qt.QueuedConnection)
        self._timer = C.QTimer(self, interval=350)
        self._timer.timeout.connect(self.poll)
        s.manual = ManualGuard(s.risk, s.manual_facts, s.clock)
        s.journal = journal
        if window._manual_demo_controller:
            window._manual_demo_controller.v2_guard = s.manual
        window._trading_controller.session_decisions = True
        w.v2_binding = self
        w.proposals.hide()
        if w.chart_page:
            w.chart_page.decision_v2 = True
            w.chart_page.overlay_title.hide()
            w.chart_page.signal_overlay_combo.hide()
        w.pause_button.hide()
        w._account_label.hide()
        w.plans._summary.hide()
        w.details.setTabVisible(w.details.indexOf(w.analysis), False)
        self.panel = PlanPanel(w)
        w.details.addTab(self.panel, "Plan et ticket")
        w.details.setCurrentWidget(self.panel)
        self.panel.command.connect(self.queue)
        self.panel.create.clicked.connect(self._manual)
        for box in self.panel.checks:
            box.toggled.connect(self._layers)
        self.indicators = IndicatorsV2(self.plans)
        self.indicators.selected.connect(self.select)
        stream = getattr(window, "_market_stream_controller", None)
        if hasattr(stream, "indicative_minute"):
            stream.indicative_minute.connect(self.indicators.add_indicative)
        self.indicators.table.cellDoubleClicked.connect(self._jump)
        self.health = StrategyHealthPage(s.health)
        self.history = W.QPlainTextEdit()
        self.history.setReadOnly(True)
        self.tabs = W.QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(True)
        self.preparation = Preparation()
        self.preparation.configure.connect(self._risks_for)
        self.preparation.prospective.clicked.connect(self._prospective)
        self.preparation_page = W.QSplitter(C.Qt.Horizontal)
        overview = W.QScrollArea()
        overview.setFrameShape(W.QFrame.NoFrame)
        overview.setWidgetResizable(True)
        overview.setWidget(self.preparation)
        self.preparation_page.addWidget(overview)
        self.preparation.table.currentCellChanged.connect(self._select_preparation)
        self.pages = [
            w.split,
            self.indicators,
            self.health,
            self._parameters(),
            self.history,
            self.preparation_page,
        ]
        for name, page in zip(
            ("Marchés", "Indicateurs", "Santé", "Risque", "Journal", "Préparation"),
            self.pages,
            strict=True,
        ):
            self.tabs.addTab(name)
            if page != w.split:
                w.body.addWidget(page)
        self.health.summaryChanged.connect(
            lambda txt: self.tabs.setTabText(
                2,
                "Santé · "
                + ("Peu de données" if txt.startswith("Échantillon") else txt.split(" · ")[0]),
            )
        )
        self.tabs.currentChanged.connect(self._tab)
        w._header_layout.insertWidget(0, self.tabs, 1)
        self.mode = W.QComboBox()
        for m in Mode:
            self.mode.addItem(m.value, m)
        self.mode.setMinimumWidth(140)
        w._header_layout.addWidget(self.mode)
        self.apply = W.QPushButton("Appliquer")
        self.apply.clicked.connect(self._activate)
        w._header_layout.addWidget(self.apply)
        self.stop = W.QPushButton("Suspendre les entrées")
        self.stop.clicked.connect(lambda: self.queue(("pause_entries",)))
        self.stop.setToolTip(
            "Suspend aussi la reprise aux prochaines connexions. "
            "Maintient la gestion protectrice déjà autorisée."
        )
        self.revoke = W.QPushButton("Tout révoquer")
        self.revoke.setToolTip(
            "Arrête les commandes automatiques et suspend la reprise aux prochaines connexions. "
            "Les protections chez IG restent en place."
        )
        self.revoke.clicked.connect(lambda: self.queue(("pause_all",)))
        w._header_layout.addWidget(self.revoke)
        w._header_layout.addWidget(self.stop)
        self.status = W.QLabel()
        self.status.setTextFormat(C.Qt.PlainText)
        self.status.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        self.status.setWordWrap(False)
        self.status.setFixedHeight(2 * self.status.fontMetrics().lineSpacing() + 6)
        line = W.QHBoxLayout()
        line.addWidget(self.status, 1)
        self.check_status = W.QPushButton("Vérifier la préparation")
        self.check_status.clicked.connect(lambda: self.tabs.setCurrentIndex(5))
        line.addWidget(self.check_status)
        w.layout().insertLayout(1, line)
        self.times = W.QLabel()
        self.times.setWordWrap(True)
        self.times.setTextFormat(C.Qt.PlainText)
        self.preparation.layout().addWidget(self.times)
        w.followed_table.doubleClicked.connect(lambda _: self._tab(0))
        w.contract_focused.connect(lambda _: self._show())
        window.account_header.authority_v2 = "Observation"
        self._clear()
        self._timer.start()

    def _parameters(self):
        page = W.QSplitter(C.Qt.Horizontal)
        self.risk_settings = RiskSettings()
        self.risk_settings.changed.connect(lambda: self.queue(("pause_all",)))
        right = W.QWidget()
        form = W.QFormLayout(right)
        form.setRowWrapPolicy(W.QFormLayout.WrapLongRows)
        form.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
        self.instrument = W.QComboBox()
        self.instrument.currentIndexChanged.connect(self._load)
        bar = W.QHBoxLayout()
        bar.addWidget(self.instrument, 1)
        self.close_editor = W.QPushButton("Réduire")
        self.close_editor.setToolTip("Masquer ce formulaire dans Préparation")
        self.close_editor.clicked.connect(lambda: self.contract_editor.hide())
        self.close_editor.hide()
        bar.addWidget(self.close_editor)
        form.addRow("Contrat exact", bar)
        note = W.QLabel(
            "Capitaux du compte corrigés des flux. Confirmez les frais en EUR, y compris "
            "les zéros. Les frais expirent à minuit à Paris. Après modification, "
            "vérifiez le mode de séance et le droit d’ouverture."
        )
        note.setWordWrap(True)
        form.addRow(note)
        self.capital_info = W.QLabel()
        self.capital_info.setWordWrap(True)
        self.capital_info.setTextFormat(C.Qt.PlainText)
        form.addRow(self.capital_info)
        self.assumptions_info = W.QLabel()
        self.assumptions_info.setWordWrap(True)
        self.assumptions_info.setTextFormat(C.Qt.PlainText)
        form.addRow(self.assumptions_info)
        self._input_key = None
        self._shown_minimum = None
        self._capital_key = None
        self.inputs = {}
        self.capital_source = W.QLineEdit()
        self.capital_source.setMaxLength(120)
        self.capital_source.setPlaceholderText("Relevé et date, sans identifiant de compte")
        self.capital_source.textChanged.connect(self._input_status)
        self.minimum_only = W.QCheckBox("Minimum exact uniquement")
        self.minimum_only.toggled.connect(self._input_status)
        self.hypothetical = W.QCheckBox("Sans preuve · simulation hypothétique uniquement")
        self.hypothetical.toggled.connect(self._input_status)
        self.save_capital = W.QPushButton("Confirmer les capitaux du compte")
        self.save_capital.clicked.connect(self._save_capital)
        self.size_step_source = W.QLineEdit()
        self.size_step_source.setMaxLength(120)
        self.size_step_source.setPlaceholderText(
            "Référence de la fiche du contrat, sans identifiant de compte"
        )
        self.size_step_source.textChanged.connect(self._input_status)
        self.size_step_until = W.QLineEdit()
        self.size_step_until.setPlaceholderText("AAAA-MM-JJ inclus · par défaut ce jour")
        self.distance_until = W.QLineEdit()
        self.distance_until.setPlaceholderText("AAAA-MM-JJ inclus · par défaut ce jour")
        for key, label in FIELDS.items():
            box = W.QLineEdit()
            self.inputs[key] = box
            box.textChanged.connect(self._input_status)
            form.addRow(label, box)
            if key == "peak":
                form.addRow("Source des capitaux", self.capital_source)
                form.addRow(self.save_capital)
            if key == "size_step":
                form.addRow(self.minimum_only)
                form.addRow(self.hypothetical)
                form.addRow("Fiche du pas ou du minimum admis", self.size_step_source)
                form.addRow("Taille vérifiée jusqu’au", self.size_step_until)
            if key == "min_limit":
                form.addRow("Distances vérifiées jusqu’au", self.distance_until)
        btn = self.verify_inputs = W.QPushButton("Enregistrer les hypothèses vérifiées")
        btn.setEnabled(False)
        btn.clicked.connect(self._save)
        form.addRow(btn)
        flow = W.QPushButton("Rapprocher un versement ou retrait")
        flow.clicked.connect(self._flow)
        form.addRow(flow)
        for widget in (self.risk_settings, right):
            area = W.QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(widget)
            page.addWidget(area)
            if widget is right:
                self.contract_editor = area
        page.setSizes([470, 470])
        return page

    def _manual(self):
        choice = self.workspace.selection
        if not choice or not self.scope:
            self.status.setText("Sélectionnez un contrat du compte DÉMO connecté.")
            return
        scope, epic = self.scope, choice.epic
        dlg = W.QDialog(self.workspace)
        dlg.setWindowTitle("Surveillance locale · " + epic)
        form = W.QFormLayout(dlg)
        form.addRow(
            W.QLabel(
                "Cours BID · Contrôle du ticket sur le prix exécutable.\n"
                "Aucun ordre différé ne sera créé chez IG."
            )
        )
        side = W.QComboBox()
        side.addItems(["Achat", "Vente"])
        form.addRow("Sens", side)
        kind = W.QComboBox()
        kind.addItems(
            [
                "Cassure sur clôtures M5",
                "Cassure puis retest et confirmation M5",
                "Franchissement sur cotation",
            ]
        )
        form.addRow("Condition", kind)
        inputs = {}
        for key, label in (
            ("threshold", "Seuil strict BID"),
            ("width", "Retest ± points"),
            ("invalid", "Invalidation opposée en clôture M5"),
            ("entry", "ASK maximal à l’achat / BID minimal à la vente"),
            ("stop", "Stop"),
            ("target", "Limite"),
        ):
            inputs[key] = W.QLineEdit()
            form.addRow(label, inputs[key])
        count = W.QSpinBox()
        count.setRange(1, 12)
        form.addRow("Clôtures consécutives", count)
        duration = W.QSpinBox()
        duration.setRange(30, 240)
        duration.setValue(120)
        form.addRow("Durée en minutes", duration)
        inputs["width"].setEnabled(False)
        kind.currentIndexChanged.connect(lambda i: inputs["width"].setEnabled(i == 1))
        kind.currentIndexChanged.connect(lambda i: count.setEnabled(i != 2))
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if not dlg.exec() or self.scope != scope:
            return
        try:
            values = {
                k: Decimal(b.text().strip().replace(",", "."))
                for k, b in inputs.items()
                if b.isEnabled()
            }
        except ArithmeticError:
            W.QMessageBox.warning(self.workspace, "Plan", "Saisissez des prix valides.")
            return
        values.update(
            minutes=duration.value(),
            count=count.value(),
            scenario=("breakout", "retest", "touch")[kind.currentIndex()],
            side=("BUY", "SELL")[side.currentIndex()],
        )
        self.queue(("manual_plan", scope, epic, values))

    def _flow(self):
        amount, ok = W.QInputDialog.getText(
            self.workspace, "Flux de capital", "Montant signé en EUR du mouvement confirmé par IG"
        )
        if not ok:
            return
        try:
            n = Decimal(amount.replace(",", "."))
            if not n.is_finite() or not n:
                raise ValueError
        except (ValueError, ArithmeticError):
            return
        ident, ok = W.QInputDialog.getText(
            self.workspace,
            "Rapprochement",
            "Identifiant local unique du mouvement, sans donnée de compte",
        )
        if ok and ident.strip():
            from trading_ig_assistant.v2.ledger import digest

            self.queue(("flow", digest(ident.strip()), n))

    def _risks_for(self, epic):
        self.instrument.setCurrentText(epic)
        if self.tabs.currentIndex() != 5:
            self.tabs.setCurrentIndex(5)
        self.preparation_page.addWidget(self.contract_editor)
        self.close_editor.show()
        self.contract_editor.show()
        self.preparation_page.setSizes([600, 440])
        self.contract_editor.verticalScrollBar().setValue(0)

    def _select_preparation(self, row, *_):
        if (
            0 <= row < len(self.preparation.lines)
            and self.contract_editor.parent() == self.preparation_page
            and not self.contract_editor.isHidden()
        ):
            self.instrument.setCurrentText(self.preparation.lines[row][0])

    def _prospective(self):
        scope = self.scope
        if not scope:
            return
        answer = W.QMessageBox.question(
            self.workspace,
            "Évaluation prospective",
            "Commencer aujourd’hui une simulation locale sur la valorisation DÉMO rapprochée ? "
            "Cette référence datée ne permet aucune ouverture chez IG. "
            "Le mode reste en Observation jusqu’à votre choix.",
            W.QMessageBox.Yes | W.QMessageBox.No,
            W.QMessageBox.No,
        )
        if answer == W.QMessageBox.Yes and self.scope == scope:
            self.queue(("prospective", scope))

    def _save_capital(self):
        try:
            values = {
                k: Decimal(self.inputs[k].text().strip().replace(",", ".")) for k in REFERENCES
            }
        except ArithmeticError:
            W.QMessageBox.warning(self.workspace, "Risque", "Vérifiez les capitaux saisis.")
            return
        values["capital_source"] = self.capital_source.text().strip()
        self.queue(("references", values, self.settings.get("@guidance", {}).get("day")))

    def _input_status(self, *_):
        known = self.settings.get("", {})
        capital = all(self.inputs[k].text().strip() for k in REFERENCES)
        source = getattr(self, "capital_source", None)
        need_source = (
            source is not None
            and len(source.text().strip()) < 5
            and any(k not in known or self.inputs[k].isModified() for k in REFERENCES)
        )
        self.save_capital.setEnabled(bool(self.scope and capital and not need_source))
        epic = self.instrument.currentText()
        info = self.settings.get("@guidance", {})
        if not epic or epic not in info:
            self.verify_inputs.setEnabled(False)
            self.assumptions_info.setText("En attente des caractéristiques du contrat exact.")
            return
        expiry, hints, _ = info[epic]
        fixed = getattr(self, "minimum_only", None)
        single = bool(fixed and fixed.isChecked())
        local = bool(info.get("prospective") and not capital)
        renewed = single and info.get("fixed", {}).get(epic)
        simulated = bool(single and self.hypothetical.isChecked())
        if fixed is not None:
            self.hypothetical.setEnabled(single)
            self.inputs["size_step"].setEnabled(bool(expiry and not single))
            self.size_step_source.setEnabled("size_step" not in hints and not simulated)
            self.size_step_until.setEnabled(self.size_step_source.isEnabled())
        missing = [
            k
            for k, b in self.inputs.items()
            if not b.text().strip()
            and (k not in OPTIONAL or k == "size_step" and k not in hints)
            and not (k == "size_step" and single or k in REFERENCES and local)
        ]
        if need_source and not local:
            missing.append("source des capitaux")
        if (
            "size_step" not in hints
            and not simulated
            and not (renewed and renewed["documented"])
            and len(self.size_step_source.text().strip()) < 5
        ):
            missing.append("size_step_source")
        self.verify_inputs.setEnabled(not missing)
        todo = [FIELDS.get(k, "fiche de taille" if k == "size_step_source" else k) for k in missing]
        self.assumptions_info.setToolTip("\n".join(todo))
        label = " · ".join(
            filter(
                None,
                (
                    "Échéance " + expiry if expiry != "-" else "",
                    "Vérifiez les suggestions. Survolez chaque champ pour sa source.",
                    "Minimum fixe · joindre la preuve distincte de son admission."
                    if single and not simulated
                    else (
                        "Pas de quantité à justifier par la référence datée de la fiche du "
                        "contrat exact. La quantité minimale ne suffit pas."
                    )
                    if "size_step" not in hints and not simulated
                    else "",
                    "Simulation uniquement · aucun droit d’ouverture IG"
                    if local or simulated
                    else "",
                    "Source en vigueur · "
                    + renewed["source"]
                    + " · fin UTC "
                    + renewed["valid_until"]
                    if renewed
                    else "",
                    (
                        f"{len(missing)} à compléter · "
                        + ", ".join(todo[:3])
                        + ("… (survol pour le détail)" if len(todo) > 3 else "")
                    )
                    if missing
                    else "Champs requis renseignés",
                ),
            )
        )
        if self.assumptions_info.text() != label:
            self.assumptions_info.setText(label)

    def _load(self, *_, refresh=False):
        epic = self.instrument.currentText()
        if (
            hasattr(self, "preparation_page")
            and hasattr(self, "contract_editor")
            and self.contract_editor.parent() == self.preparation_page
            and not refresh
        ):
            for i, line in enumerate(self.preparation.lines):
                if line[0] == epic:
                    self.preparation.table.setCurrentCell(i, 0)
                    break
        info = self.settings.get("@guidance", {})
        day = info.get("day")
        expiry, hints, sources = info.get(epic, (None, {}, {}))
        key = day, epic, expiry
        if epic in info.get("identity", {}):
            key = (*key, info["identity"][epic])
        minimum = info.get("minimum", {}).get(epic)
        preserve = refresh and self._input_key == key and self._shown_minimum == minimum
        self._shown_minimum = minimum
        self._input_key = key
        capital_key = self.scope, day
        preserve_capital = bool(day and self._capital_key == capital_key)
        self._capital_key = capital_key
        saved = self.settings.get(epic, {})
        if not matches(saved, day, expiry):
            saved = {}
        common = self.settings.get("", {})
        partial = info.get("partial_references", {})
        refs = dict(info.get("references", {}))
        if "day_start" in partial:
            refs.setdefault("day_start", partial["day_start"])
        message = info.get("note", "")
        floor = info.get("peak_floor")
        if floor is not None and "peak" not in common:
            peak_label = money(floor.quantize(Decimal("0.01"), rounding=ROUND_CEILING))
            notice = (
                f"Plus haut au moins égal à {peak_label}. Vérifiez le sommet corrigé des flux "
                "sur vos relevés avant de le saisir."
            )
            message = " · ".join(filter(None, (message, notice)))
        self.capital_info.setText(message)
        doc = bool(expiry and "size_step" not in hints)
        if hasattr(self, "minimum_only"):
            if not preserve:
                self.distance_until.clear()
            if not preserve_capital:
                with C.QSignalBlocker(self.capital_source):
                    self.capital_source.clear()
            proof = info.get("fixed", {}).get(epic)
            allowed = bool(doc and minimum and minimum > 0)
            self.minimum_only.setEnabled(allowed)
            self.minimum_only.setText(
                f"Minimum fixe de {minimum} uniquement".replace(".", ",")
                if allowed
                else "Minimum fixe indisponible"
            )
            if not preserve or not allowed:
                with C.QSignalBlocker(self.minimum_only), C.QSignalBlocker(self.hypothetical):
                    self.minimum_only.setChecked(bool(allowed and proof))
                    self.hypothetical.setChecked(
                        bool(allowed and proof and not proof["documented"])
                    )
        for edit in (self.size_step_source, self.size_step_until):
            if not preserve or not doc:
                with C.QSignalBlocker(edit):
                    edit.clear()
            edit.setEnabled(doc)
        for name, box in self.inputs.items():
            reference = name in REFERENCES
            cfg = common if reference else saved
            if name in ("min_stop", "min_limit") and hints.get(name, 0) > cfg.get(name, 0):
                cfg = {}
            hint = refs if reference else hints
            source = "Référence de capital à confirmer" if reference else sources.get(name, "")
            keep = preserve_capital if reference else preserve
            if name == "size_step":
                # Seul le service valide la source, le contrat et l'échéance du pas.
                cfg = {}
                keep = keep and not box.isReadOnly() and name not in hints
            if keep and (box.isModified() or box.hasFocus()):
                if box.isModified():
                    box.setToolTip("Saisie en cours · vérification requise")
                continue
            value = cfg.get(name, hint.get(name))
            box.setEnabled(bool(day if reference else expiry))
            box.setReadOnly(name == "size_step" and name in hints)
            if box.isReadOnly():
                value = hints[name]
            elif name in cfg:
                proof = cfg.get("evidence", {}).get(name, {})
                source = " · ".join(
                    filter(
                        None,
                        (
                            proof.get("source", "Confirmé"),
                            str(proof.get("verified_at", "")),
                            "Fin " + str(proof["valid_until"]) if proof.get("valid_until") else "",
                        ),
                    )
                )
            elif name in hint:
                if name == "day_start" and name in partial:
                    source = "Solde et historique du jour · semaine à vérifier"
                source = "Suggestion · " + source
            else:
                source = (
                    "Facultatif"
                    if name in OPTIONAL and name != "size_step"
                    else "Valeur vérifiée à renseigner"
                )
            text = "" if value is None else format(value, "f").replace(".", ",")
            with C.QSignalBlocker(box):
                if box.text() != text or not keep:
                    box.setText(text)
            box.setToolTip(source)
            box.setPlaceholderText(source if value is None else "")
        self._input_status()

    def _save(self):
        info = self.settings.get("@guidance", {})
        single = self.minimum_only.isChecked()
        local = bool(
            info.get("prospective") and not all(self.inputs[k].text().strip() for k in REFERENCES)
        )
        try:
            values = {
                k: Decimal(b.text().strip().replace(",", "."))
                for k, b in self.inputs.items()
                if b.text().strip()
                and not (k == "size_step" and single or k in REFERENCES and local)
            }
        except ArithmeticError:
            W.QMessageBox.warning(self.workspace, "Risque", "Vérifiez les décimales saisies.")
            return
        if not local:
            values["capital_source"] = self.capital_source.text().strip()
        if self.distance_until.text().strip():
            values["distance_until"] = self.distance_until.text().strip()
        if single:
            values.update(
                minimum_only=True,
                minimum_confirmed=self._shown_minimum,
                hypothetical=self.hypothetical.isChecked(),
            )
        if self.size_step_source.isEnabled():
            values["size_step_source"] = self.size_step_source.text().strip()
            if self.size_step_until.text().strip():
                values["size_step_until"] = self.size_step_until.text().strip()
        self.queue(("configure", self.instrument.currentText(), values, self._input_key))

    def _tab(self, index):
        w = self.workspace
        if index == 3 and self.contract_editor.parent() != self.pages[3]:
            self.pages[3].addWidget(self.contract_editor)
            self.close_editor.hide()
            self.contract_editor.show()
            self.pages[3].setSizes([470, 470])
        w.body.setCurrentWidget(self.pages[index])
        w.followed_table.setVisible(index == 0)
        w._followed_empty.setVisible(index == 0 and not w._followed_model.rows)
        for i in range(w._market_tools.count()):
            widget = w._market_tools.itemAt(i).widget()
            if widget:
                widget.setVisible(index == 0 and widget != w.proposals)
        w.layout().invalidate()
        w.layout().activate()
        if index == 2:
            self.health.refresh()
        if index == 0:
            w._render_market()
            self._show()

    def select(self, market, epic):
        if not epic:
            return
        self._selected = epic

    def _layers(self, *_):
        chart = self.workspace.chart_page
        if chart:
            chart.session_layers = tuple(box.isChecked() for box in self.panel.checks)
            chart._apply_selected_signal_overlay()

    def _jump(self, *_):
        if self._selected in self.plans.followed:
            self.workspace.select(self.workspace._contract(self._selected))
            self.tabs.setCurrentIndex(0)
            self.workspace.details.setCurrentWidget(self.panel)

    def _activate(self):
        mode = Mode(self.mode.currentText())
        if not self.scope:
            return
        scope, identity = self.scope, self._identity()
        connection = self.service.connection
        recover = mode == Mode.AUTO and self.preparation.recover.isChecked()
        if mode in (Mode.AUTO, Mode.MANUAL):
            data = self.settings.get("@readiness")
            if not data:
                self.status.setText("Vérification en cours · attendre le bilan de préparation")
                return
            if mode == Mode.AUTO and not data.can_activate:
                if self.settings.get("@protectable") and W.QMessageBox.question(
                    self.workspace, "Positions DÉMO",
                    "Nouvelles ouvertures bloquées. Reprendre uniquement la gestion protectrice "
                    "des positions automatiques déjà rapprochées pour ce compte ?",
                    W.QMessageBox.Yes | W.QMessageBox.No, W.QMessageBox.No,
                ) == W.QMessageBox.Yes:
                    if scope == self.scope and identity == self._identity():
                        self.queue(("protection_only", scope, connection))
                    return
                self.queue(("mode_blocked", mode, scope, " · ".join(data.auto_blockers)))
                self.tabs.setCurrentIndex(5)
                return
            blockers = [s for s in data.causes if not s.startswith("Aucune autorisation")]
            if (
                data.preference == "read_only"
                or mode == Mode.AUTO
                and data.preference != "automatic"
            ):
                blockers.append("Paramètres → vérifier l’autorisation du compte")
            if not any(item.qualified for item in data.contracts):
                blockers.extend(
                    item.epic + " · " + " · ".join(item.missing)
                    for item in data.contracts
                    if item.missing
                )
            warning = (
                ("\n\nContrôles en attente · voir Préparation puis Risque\n" + "\n".join(blockers))
                if blockers
                else ""
            )
            message = (
                f"Compte IG DÉMO · {self.scope[-6:]} · {mode.value}\n"
                "Autoriser les ouvertures de cette session sur les contrats vérifiés ? "
                "Les limites financières et les suspensions restent actives."
                "\nL’autorisation ne crée pas de plan et ne lève aucun blocage." + warning
            )
            if mode == Mode.AUTO and self.settings.get("@restart_enrolled"):
                message += "\nReprise au démarrage sur ce compte uniquement si tout est vérifié."
            if mode == Mode.AUTO:
                message += (
                    "\nReprise autorisée sur incident temporaire, seulement pendant cette "
                    "connexion DÉMO et après rapprochement complet."
                    if recover else "\nRéarmement manuel après interruption."
                )
            if (
                W.QMessageBox.question(
                    self.workspace,
                    "Autorité de séance",
                    message,
                    W.QMessageBox.Yes | W.QMessageBox.No,
                    W.QMessageBox.No,
                )
                != W.QMessageBox.Yes
            ):
                if scope == self.scope and identity == self._identity():
                    self.queue(("mode_cancelled", mode, scope))
                return
        if scope == self.scope and identity == self._identity():
            self.queue(("mode", mode, scope, recover, connection))
            self.preparation.recover.setChecked(False)

    @C.pyqtSlot(object)
    def _usage(self, row):
        from trading_ig_assistant.services.openai_activity import OpenAIRequestActivity
        from trading_ig_assistant.v2.ledger import digest

        # No prompt, response body, account field or provider identifier is copied.
        if (
            isinstance(row, OpenAIRequestActivity)
            and row.status == "started"
            and self._identity()
            and self._identity()[1] == "demo"
        ):
            self.queue(("usage", digest(row.request_id), row.kind, row.started_at_utc))

    def _analysis(self, result):
        self.queue(("analysis", result))

    def queue(self, cmd):
        if cmd[0] in ("pause_all", "pause_entries", "mode", "configure", "references", "flow"):
            self.service.valid = False
        if self.service.desk and cmd[0] in ("pause", "cancel", "analysis", "edit"):
            self.service.desk.epoch += 1
        if cmd[0] in ("pause_all", "pause_entries"):
            if self.scope and self.settings.get("@restart_enrolled") and not self.closed:
                # The UI command batch can be dropped on a disconnect. Keep this
                # scoped stop on the same serial worker, ahead of any reconnect.
                self._stop_receipt = self.worker.submit(
                    self.service.log.append,
                    self.scope,
                    self.service.clock(),
                    "suspension de reprise",
                    reason="Reprise suspendue par l’utilisateur",
                )
            self.commands = [c for c in self.commands if c[0] not in ("mode", "confirm", "resume")]
            self.commands.insert(0, cmd)
        else:
            self.commands.append(cmd)

    def _clear(self):
        self.cards = {}
        self.plans.v2_book.update_active(())
        self.times.clear()
        self._active_mode = None
        self._selected = ""
        self._review.clear()
        self.indicators.set_cards({})
        self.indicators.reset_indicative()
        self.health.set_scope(None)
        if self.workspace.chart_page:
            self.workspace.chart_page.set_session_levels({})
        self.settings = {}
        self.instrument.clear()
        self.capital_info.clear()
        self._capital_key = None
        self.verify_inputs.setEnabled(False)
        self.scope = ""
        self.scope_id = None
        self.mode.setCurrentIndex(0)
        self.apply.setEnabled(False)
        self.status.setText(
            "Observation · Aucune ouverture V2 autorisée · compte DÉMO à rapprocher"
        )
        self.window.account_header.authority_v2 = "Observation"
        self.window.account_header._render_modes()
        self.history.clear()
        self.preparation.clear()
        self.save_capital.setEnabled(False)
        for edit in [
            *self.inputs.values(),
            self.size_step_source,
            self.size_step_until,
            self.capital_source,
            self.distance_until,
        ]:
            with C.QSignalBlocker(edit):
                edit.clear()
        self.minimum_only.setChecked(False)
        self.minimum_only.setEnabled(False)
        self._shown_minimum = None
        self.hypothetical.setChecked(False)
        self.panel.render(None)
        self.risk_settings.bind(None, None)

    def _identity(self):
        p = self.plans
        return p._session if p._stream_live else None

    def poll(self):
        if self.closed:
            return
        identity = self._identity()
        service = self.service
        p = self.plans
        cfg = identity, tuple(p.followed), service.config.trading_preferences
        if self._last_config != cfg:
            if self._last_config:
                service.valid = False
                self._bindings = None
                if self._last_config[0] and self._last_config[0] != identity:
                    # A stream may already be live again when the last worker completes.
                    self._connection_interrupted = True
                self.commands = [
                    c
                    for c in self.commands
                    if c[0] == "analysis" and identity == self._last_config[0]
                ]
                # A new identity gets its own fresh desk and reconciliation in Session.change.
                # A pause belonging to the former scope cannot apply to the incoming account.
                if identity and identity == self._last_config[0]:
                    self.commands.insert(
                        0, ("pause_all", "Favoris ou préférences modifiés · réarmement requis")
                    )
                self._clear()
            self._last_config = cfg
        if self._stop_receipt and self._stop_receipt.done():
            if self._stop_receipt.exception():
                self.status.setText("Suspension de reprise non enregistrée · vérifier le journal")
                LOGGER.error("Échec du journal de suspension de reprise DÉMO")
            self._stop_receipt = None
        if self.future:
            if not self.future.done():
                return
            future, self.future = self.future, None
            try:
                result = future.result()
                if result and self._bindings == cfg:
                    self.render(result)
            except Exception as exc:
                service.valid = False
                self.commands.insert(0, ("pause_all",))
                self.window.account_header.authority_v2 = "Observation"
                self.window.account_header._render_modes()
                self.status.setText("Entrées suspendues · incident V2 · " + type(exc).__name__)
                LOGGER.error("Cycle de séance interrompu (%s)", type(exc).__name__)
        if identity and identity[1] != "demo":
            self.status.setText("LIVE · Autorité V2 désactivée · gestion du compte séparée")
        if not identity and not service.identity:
            return
        feed = p.seance
        if identity and feed._scope != identity:
            return
        targets = {e: (m.value, x) for e, (m, x) in feed._targets.items() if m and e in p.followed}
        self._bindings = cfg
        batch, self.commands = self.commands, []
        self.future = self.worker.submit(
            service.update,
            identity,
            service.runtime.active_ig_connection,
            tuple(p.followed),
            targets,
            dict(feed._loaded),
            batch,
            reconcile=self._connection_interrupted,
        )
        self._connection_interrupted = False

    def _show(self):
        w = self.workspace
        epic = w.selection.epic if w.selection else ""
        card = self.cards.get(epic)
        data = self.plans.seance._loaded.get(epic)
        points = tuple(b.close for b in data.bars if b.minutes == 5)[-65:] if data else ()
        target = self.plans.seance._targets.get(epic)
        contract = (
            (target[0].value, epic, target[1]) if self.scope and target and target[0] else None
        )
        self.panel.render(
            card, points, self.service.clock(), book=self.plans.v2_book, contract=contract
        )
        self.panel.create.setEnabled(bool(epic and self.scope and self._active_mode != Mode.AUTO))
        self.panel.create.setToolTip("Plans locaux en observation, simulation ou mode manuel")
        if card:
            w.summary.setText(f"{epic} · {card.state} · {card.reason}")
        else:
            w.summary.setText(epic + " · " + self.plans.seance.issues.get(epic, "Plan à établir"))

    def render(self, result):
        scope, hs, mode, a, b, reason, cards, settings, notice, rows = result
        durations = settings.pop("@durations", {})
        changed = scope != self.scope
        self.scope = scope
        if self.scope_id != hs:
            self.health.set_scope(hs)
            self.scope_id = hs
        self.apply.setEnabled(True)
        if changed or self.settings != settings:
            self.settings = settings
            if changed:
                with C.QSignalBlocker(self.instrument):
                    self.instrument.clear()
                    self.instrument.addItems(list(self.plans.followed))
            self._load(refresh=not changed)
        refresh = self.cards.keys() != cards.keys() or any(
            (v.state, v.reason, v.plan.revision)
            != (self.cards[k].state, self.cards[k].reason, self.cards[k].plan.revision)
            for k, v in cards.items()
        )
        self.cards = cards
        self.plans.v2_book.update_active(cards.values())
        if refresh and self.tabs.currentIndex() == 0:
            self.workspace._render_market()
        transition = settings["@readiness"].transition
        if self._active_mode != mode or transition != getattr(self, "_last_transition", None):
            self.mode.setCurrentText(mode.value)
            self._active_mode = mode
            self._last_transition = transition
            self.preparation.recover.setChecked(False)
        self.indicators.set_cards(cards)
        if self.workspace.chart_page:
            self.workspace.chart_page.set_session_levels(
                {epic: card.plan for epic, card in cards.items() if not card.ended}
            )
        self.risk_settings.bind(self.service.risk, a)
        label = mode.value if self.service.valid else "Observation"
        if settings.get("@protect") and self.service.valid:
            label = "Protection uniquement"
        head = self.window.account_header
        head.authority_v2 = label
        head._render_modes()
        self.workspace.pause_button.hide()
        self.workspace._account_label.hide()
        data = settings["@readiness"]
        self.preparation.render(data, label, b, self.plans, cards, self.service.clock())
        summary = (
            f"Préférence {PREF.get(data.preference, 'inconnue')} · "
            f"Budget {data.status.lower()} · IG {money(data.usable)}"
        )
        if data.causes:
            summary += " · " + data.causes[0] + " → Préparation"
        elif not b.reasons:
            summary += f" · {fmt(b.remaining)} EUR avant ticket"
        if notice.startswith("Anciennes conditions") and not any(
            c.state == "Suspendu" for c in cards.values()
        ):
            notice = ""
        preview = self.service.manual.last
        if preview and not preview.ok and mode == Mode.MANUAL:
            notice = "Ticket manuel · " + " · ".join(preview.reasons)
        indicators = self.indicators
        msg = "  |  ".join(
            filter(
                None,
                [
                    label,
                    reason,
                    summary,
                    notice,
                    indicators.world.text(),
                    indicators.coverage.text(),
                    indicators.distribution.text(),
                    indicators.event.text(),
                ],
            )
        )
        allowed = data.authorized and self.service.valid
        self.apply.setText(
            "Réarmer…" if settings.get("@incident") and mode == Mode.OBSERVE else "Appliquer"
        )
        due = self.plans.next_automatic
        next_ai = due.astimezone(PARIS).strftime("%d/%m %H:%M Paris") if due else "non programmé"
        self.times.setText(
            "Durées observées · "
            + " · ".join(f"{k} {v}" for k, v in durations.items())
            + " · Hors interruptions de plus de 5 s"
        )
        alert = settings.get("@incident") or notice
        alert = f" · {alert}" if alert else ""
        if mode == Mode.AUTO and settings.get("@restart_enrolled"):
            label += " · reprise au démarrage"
        if mode == Mode.AUTO and settings.get("@recovery"):
            label += " · reprise de séance"
        pause = getattr(self.plans, "provider_status", "")
        active = sum(not c.ended and c.state != "Suspendu" for c in cards.values())
        line = (
            f"Séance {label} · {data.summary} · Mobilisable {money(data.usable)}"
            f" · {active} plan(s) actif(s)"
        )
        detail = (
            f"Ouverture {'autorisée sous contrôles' if allowed else 'bloquée'}"
            f" · Préférence {PREF.get(data.preference, 'inconnue')} · Budget {data.status.lower()}"
            f" · IA {pause or next_ai}{alert}"
        )
        width = max(1, self.status.contentsRect().width())
        shorten = self.status.fontMetrics().elidedText
        self.status.setText(
            shorten(line, C.Qt.ElideRight, width) + "\n" + shorten(detail, C.Qt.ElideRight, width)
        )
        self.status.setToolTip(
            "\n".join((line, detail, msg, indicators.world.toolTip(), indicators.economy.text()))
        )
        self.status.setStyleSheet("color: #72dfc4" if allowed and not pause else "color: #ffb585")
        if self.tabs.currentIndex() == 4:
            text = "\n\n".join(
                f"{r['stamp']}   {r['epic']}   {r['stage']}   {r.get('idea', '')[:10]} / "
                f"{r['revision'][:10]} / {r.get('attempt', '')[:10]}\n"
                + str(r["payload"].get("reason") or r["payload"].get("progress", ""))
                for r in rows
            )
            if text != self.history.toPlainText():
                self.history.setPlainText(text)
        if self.tabs.currentIndex() == 0:
            self._show()
        for epic, card in cards.items():
            if (
                card.ended
                and "invalid" in card.reason.lower()
                and card.plan.revision not in self._review
            ):
                self._review.add(card.plan.revision)
                self.plans.request_v2_review(epic, "invalidation")
        for key in self.service.pending_review.copy():
            if key not in self._review:
                self._review.add(key)
                d = self.service.desk
                if d and key in d.pending:
                    self.plans.request_v2_review(d.pending[key]["definition"]["epic"], "position")

    def close(self):
        self.service.valid = False
        self._timer.stop()
        if self._stop_receipt and not self._stop_receipt.done():
            return False
        self.worker.shutdown(wait=False, cancel_futures=True)
        self.closed = True
        return not self.future or self.future.done()
