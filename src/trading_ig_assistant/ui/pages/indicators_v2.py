"""Lecture des indicateurs V2. Aucun transport, aucune émission d'ordre."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from html import escape

import pyqtgraph as pg
from PyQt5 import QtCore, QtGui, QtWidgets

from trading_ig_assistant.domain.market_navigation import resolve_ig_display_reference
from trading_ig_assistant.ui.pages.session_detail import _MARKET, at, price
from trading_ig_assistant.v2.analysis_book import AnalysisBook
from trading_ig_assistant.v2.analysis_packet import PARIS
from trading_ig_assistant.v2.trigger import condition_text

_BIAS = {"LONG": "↑ Haussier", "SHORT": "↓ Baissier", "NEUTRAL": "→ Neutre"}
_ACTION = {"WATCH": "Surveiller", "WAIT": "Attendre", "REQUEST_LEVEL": "Niveau demandé"}
_FIELDS = {
    "bias": "Biais",
    "trend": "Structure",
    "macro": "Macroéconomie",
    "risk": "Risque",
    "geopolitics": "Géopolitique",
    "counter": "Scénario contraire",
    "scenario": "Scénario",
    "change": "Évolution",
    "catalyst": "Catalyseur",
    "action": "Recommandation",
    "calculation": "Calcul demandé",
    "confidence": "Confiance",
    "divergence": "H4 / H1",
    "event": "Échéance",
    "publication": "Publication et réexamen",
    "specific": "Contrat",
    "suspend": "Suspension",
    "cost": "Coût",
    "eligibility": "Admissibilité",
    "climate": "Climat mondial",
    "rates": "Taux",
    "dollar": "Dollar",
    "oil": "Pétrole",
    "volatility": "Volatilité",
    "evolution": "Évolution",
}


def _short(text, limit=38):
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _value(o):
    values = {
        "bias": _BIAS,
        "action": _ACTION,
        "suspend": {"BUY": "Achat", "SELL": "Vente", "BOTH": "Achat et vente"},
    }
    return values.get(o.field, {}).get(o.value, o.value)


def _label(role):
    label = QtWidgets.QLabel()
    label.setProperty("role", role)
    label.setWordWrap(True)
    label.setTextFormat(QtCore.Qt.PlainText)
    label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
    return label


def _remaining(end, now):
    seconds = int((end - now).total_seconds())
    return f"{seconds // 60} min {seconds % 60:02d} s" if seconds > 0 else "Expiré"


def _set_html(browser, body):
    if browser.property("currentBody") == body:
        return
    offset = browser.verticalScrollBar().value()
    browser.setHtml(body)
    browser.setProperty("currentBody", body)
    browser.verticalScrollBar().setValue(offset)


class IndicatorsV2(QtWidgets.QWidget):
    selected = QtCore.pyqtSignal(str, str)

    def __init__(self, controller=None, parent=None, *, now=None):
        super().__init__(parent)
        self.controller = controller
        self._book = AnalysisBook()
        self._favorites = None
        self._cards = {}
        self._now = now or (lambda: controller.as_of_utc if controller else datetime.now(UTC))
        self._current = ""
        self._chart_key = None
        self._indicative = {}
        self.setObjectName("v2Indicators")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        ribbon = QtWidgets.QHBoxLayout()
        layout.addLayout(ribbon)
        self.world, self.economy, self.event = self._card(ribbon, 3)
        self.coverage, self.distribution, self.evolution = self._card(ribbon, 2)
        splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        layout.addWidget(splitter, 1)
        self.table = QtWidgets.QTableWidget(0, 7)
        self.table.setObjectName("v2MarketIndicators")
        self.table.setHorizontalHeaderLabels(
            [
                "Marché",
                "IG · vente / achat",
                "Technique IG",
                "Biais GPT",
                "Contexte GPT",
                "Plan proposé",
                "Validité · Paris",
            ]
        )
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(72)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(126)
        header.setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.setHorizontalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.currentCellChanged.connect(self._select)
        self.table.cellDoubleClicked.connect(self._select)
        self.table.setMinimumHeight(124)
        splitter.addWidget(self.table)
        self.tabs = QtWidgets.QTabWidget()
        splitter.addWidget(self.tabs)
        self.detail = self._text_tab("Lecture et ticket")
        self._chart_tab()
        self.proofs = self._text_tab("Faits et preuves")
        self.history = self._text_tab("Évolution et rejets")
        splitter.setSizes([385, 335])
        self.status = _label("secondary")
        layout.addWidget(self.status)
        if controller:
            controller.v2_result.connect(self.ingest)
        self.timer = QtCore.QTimer(self, interval=1000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    @staticmethod
    def _card(ribbon, weight):
        panel = QtWidgets.QFrame()
        panel.setProperty("role", "panel")
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setSpacing(3)
        labels = [_label(role) for role in ("metricValue", "accountIdentity", "secondary")]
        for label in labels:
            layout.addWidget(label)
        ribbon.addWidget(panel, weight)
        return labels

    def _text_tab(self, label):
        view = QtWidgets.QTextBrowser()
        view.setOpenExternalLinks(True)
        self.tabs.addTab(view, label)
        return view

    def _chart_tab(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        self.frame = QtWidgets.QComboBox()
        self.frame.addItems(["M15", "M5", "H1", "H4", "M1 indicatif"])
        self.frame.currentTextChanged.connect(self.refresh)
        self.chart = pg.PlotWidget(axisItems={"bottom": pg.DateAxisItem(orientation="bottom")})
        self.chart.setBackground("#0C1627")
        self.chart.showGrid(x=True, y=True, alpha=0.15)
        self.chart.setMenuEnabled(False)
        layout.addWidget(self.frame)
        layout.addWidget(self.chart)
        self.tabs.addTab(page, "Graphique du dossier")

    @property
    def book(self):
        return self.controller.v2_book if self.controller else self._book

    def ingest(self, result):
        if not self.controller:
            self._book.apply(result)
        self.refresh()

    def set_favorites(self, items):
        self._favorites = {key: tuple(dict.fromkeys(epics)) for key, epics in items.items()}
        self.refresh()

    def set_cards(self, cards):
        """Les cartes proviennent du même contrôleur de décision que le ticket."""
        self._cards = dict(cards)

    def reset_indicative(self):
        self._indicative.clear()
        if self.frame.currentText() == "M1 indicatif":
            self.chart.clear()
            self.chart.setTitle("En attente de minutes indicatives")
            self._chart_key = None

    def add_indicative(self, bar):
        """Cours descriptifs de la connexion en cours, jamais transmis au moteur."""
        c = self.controller
        identity = getattr(c, "_session", None)
        if not identity or identity[1:] != ("demo", bar.account_ref) or not c._stream_live:
            return
        if bar.epic not in c.followed or not any(
            row.epic == bar.epic
            and row.exact_identity
            and row.expiry == bar.expiry
            and row.currency == bar.currency
            for row in c.catalogue
        ):
            return
        key = bar.epic, bar.expiry
        series = self._indicative.get(key, [])
        if series and series[-1].series != bar.series:
            series = []
        if not series or series[-1].bid.timestamp < bar.bid.timestamp:
            self._indicative[key] = [*series[-179:], bar]
            if self.isVisible():
                self.refresh()

    def _markets(self):
        result = defaultdict(list)
        if self._favorites is not None:
            return self._favorites
        if self.controller:
            for epic in self.controller.followed:
                ref = resolve_ig_display_reference(
                    epic,
                    self.controller.config.product_market_bindings,
                )
                result[ref.market.value if ref else epic].append(epic)
        else:
            for r in self.book.history:
                for row in r.packet["dossier"]["markets"]:
                    epic = row["session"]["epic"]
                    if epic not in result[row["market"]]:
                        result[row["market"]].append(epic)
        return result

    def _select(self, row, *_):
        markets = self._markets()
        if row < 0 or row >= len(markets):
            return
        self._current = tuple(markets)[row]
        self.refresh()
        epics = markets[self._current]
        self.selected.emit(self._current, epics[0] if epics else "")

    def _ribbon(self, markets, now):
        def active(field):
            item = self.book.get("GLOBAL", field)
            return item if item and item.valid(now) else None

        climate, change = active("climate"), active("evolution")
        title = _short(climate.value, 52) if climate else "Inconnu"
        self.world.setText("Climat mondial GPT   ·   " + title)
        self.world.setToolTip(climate.reason if climate else "Aucune synthèse globale sourcée")
        factors = []
        for field in ("rates", "dollar", "oil", "volatility", "geopolitics"):
            item = active(field)
            factors.append(_FIELDS[field] + " " + (_short(item.value, 15) if item else "—"))
        self.economy.setText("   ·   ".join(factors))
        self.event.setText(self._calendar(markets, now))
        counts = self.book.coverage(markets, now)
        previous = self.book.coverage(markets, now, previous=True)
        valid = len(markets) - counts["UNKNOWN"]
        self.coverage.setText(f"{valid}/{len(markets)} avis valides   ·   Séance")
        pieces = []
        for bias, label in _BIAS.items():
            delta = counts[bias] - previous[bias]
            suffix = f" ({delta:+})" if delta and previous["UNKNOWN"] < len(markets) else ""
            pieces.append(f"{label} {counts[bias]}{suffix}")
        self.distribution.setText("   ·   ".join((*pieces, f"Indisp. {counts['UNKNOWN']}")))
        self.evolution.setText(
            _short(change.value if change else climate.reason, 106)
            if change or climate
            else "Évolution mondiale inconnue"
        )

    def _calendar(self, markets, now):
        agenda = {}
        remaining = set(markets)
        for result in reversed(self.book.history):
            if not remaining:
                break
            dossier = result.packet["dossier"]
            for source in dossier["sources"]:
                stamp = source.get("scheduled_at_utc")
                if not stamp or not source.get("material"):
                    continue
                key = source["source_id"]
                due = datetime.fromisoformat(stamp)
                if due <= now:
                    continue
                affected = {
                    _MARKET.get(r["market"], r["market"])
                    for r in dossier["markets"]
                    if r["market"] in remaining and any(e["source_id"] == key for e in r["events"])
                }
                if affected:
                    agenda.setdefault((due, source["title"]), set()).update(affected)
            remaining.difference_update(r["market"] for r in dossier["markets"])
        if not agenda:
            return "Aucune annonce majeure datée dans le dossier"
        due, title = min(agenda)
        return (
            f"{at(due)} Paris · {_short(title, 50)} · dans {_remaining(due, now)} · "
            + ", ".join(sorted(agenda[due, title]))
        )

    def _quote(self, epic, now, row):
        if self.controller:
            q = self.controller.quotes.get(epic)
            if q:
                freshness = "Fraîche" if q.is_fresh_at(now) else "Périmée"
                change = f"{price(row.percent_change)} %" if row else "—"
                return (
                    f"{price(q.bid)} / {price(q.ask)}\nÉcart {price(q.spread)} · {change}"
                    f"\n{freshness} · {q.observed_at_utc.astimezone(PARIS):%H:%M:%S}"
                )
        return "— / —\nCotation absente"

    def refresh(self):
        now = self._now()
        markets = self._markets()
        self._ribbon(markets, now)
        c = self.controller
        products = {p.epic: p for p in c.catalogue if p.epic in c.followed} if c else {}
        self.status.setText(
            c.analysis_status if c else "Dossier local · aucune actualisation réseau"
        )
        if self._current not in markets:
            self._current = next(iter(markets), "")
        with QtCore.QSignalBlocker(self.table):
            self.table.setRowCount(len(markets))
            for i, (market, epics) in enumerate(markets.items()):
                analysis, h, plan = self._source(market)
                cells = self._cells(market, epics, analysis, h, plan, products, now)
                for j, text in enumerate(cells):
                    item = self.table.item(i, j)
                    if not item:
                        item = QtWidgets.QTableWidgetItem()
                        self.table.setItem(i, j, item)
                    if item.text() != text:
                        item.setText(text)
                        item.setToolTip(text)
                        if j in (3, 5, 6):
                            color = (
                                "#F2BE5E"
                                if any(
                                    k in text
                                    for k in ("Expiré", "Suspendu", "Rejet", "partiel", "Délai IA")
                                )
                                else "#47D5AA"
                                if "↑" in text
                                else "#FF868F"
                                if "↓" in text
                                else "#9FC6F8"
                            )
                            item.setForeground(QtGui.QColor(color))
                if market == self._current:
                    if self.table.currentRow() != i:
                        self.table.selectRow(i)
                    self._details(market, epics, h, plan, analysis, products, now)
        if not markets:
            _set_html(self.detail, "Ajoutez des favoris pour comparer leurs avis de séance.")
            for browser in (self.proofs, self.history):
                _set_html(browser, "")
            self.chart.clear()
            self._chart_key = None

    def _source(self, market):
        basis = self.book.get(market, "action") or self.book.get(market, "bias")
        for result in reversed(self.book.history):
            if basis and result.dossier_id != basis.dossier_id:
                continue
            row = next(
                (r for r in result.packet["dossier"]["markets"] if r["market"] == market), None
            )
            if row:
                plan = next((p for p in result.plans if p.market == market), None)
                return result, row["session"], plan
        return None, None, None

    def _metrics(self, epic, row, h):
        if self.controller and row and epic in self.controller.v2_technical:
            expiry, live = self.controller.v2_technical[epic]
            if row.expiry == expiry:
                return live
        if h and h.get("epic") == epic and (not row or h.get("expiry") == row.expiry):
            return h.get("indicators")
        return None

    @staticmethod
    def _trend(m):
        if m.get("trend"):
            return m["trend"]
        if m.get("observed_trend"):
            return m["observed_trend"] + "*"
        if m.get("observed_count"):
            return f"{m['observed_count']}/21*"
        return f"{m.get('bars', 0)}/21"

    def _cells(self, key, epics, result, h, plan, products, now):
        def active(field):
            o = self.book.get(key, field)
            return o if o and o.valid(now) else None

        epic = epics[0] if epics else ""
        row = products.get(epic)
        name = _MARKET.get(key, key) + f"\n{len(epics)} contrat" + ("s" if len(epics) > 1 else "")
        status = row.status if row and row.status else "Statut inconnu"
        name += "\n" + {
            "TRADEABLE": "Négociable",
            "CLOSED": "Fermé",
            "OFFLINE": "Hors ligne IG",
            "UNIVERSE": "Cours indicatif",
        }.get(status, status)
        tech = "Structure absente"
        metrics = self._metrics(epic, row, h)
        if metrics:
            tech = "\n".join(
                "   ".join(k + " " + self._trend(metrics[k]) for k in frames)
                for frames in (("H4", "H1"), ("M15", "M5"))
            )
            atr = metrics["M5"].get("atr14")
            tech += "\nATR M5 " + (price(float(atr)) if atr else "—")
            if "*" in tech:
                tech += " · * partiel"
        previous = self.book.get(key, "bias", previous=True)
        bias = self.book.get(key, "bias")
        title = "Indisponible"
        quality = "En attente"
        if bias:
            title = _BIAS[bias.value] if bias.valid(now) else "Expiré"
            title += "\n" + ("Avant " + _BIAS[previous.value] if previous else "Première analyse")
            quality = f"{at(bias.received_at)}\n{_remaining(bias.expires_at, now)}\n{bias.quality}"
        if key in self.book.last_errors:
            _, errors = self.book.last_errors[key]
            error = "Délai IA dépassé" if any("TIMEOUT" in e for e in errors) else "Rejet partiel"
            quality = error + "\n" + "\n".join(quality.splitlines()[:2])
        context = "\n".join(
            _short(o.value, 22)
            for field in ("macro", "geopolitics", "risk")
            if (o := active(field))
        ) or ("Technique seule" if h else "Absent")
        pause = active("suspend")
        action = active("action")
        status = (
            "Suspendu · " + _value(pause)
            if pause
            else (_ACTION.get(action.value, "Attente") if action else "Aucun avis actif")
        )
        if plan and action and not pause and now < min(plan.expires_at, plan.advice_until):
            kind = "Achat" if plan.direction == "BUY" else "Vente"
            status = f"{kind} conditionnel\n{_short(condition_text(plan.steps[0]), 34)}"
        elif action and action.value == "WATCH" and not pause:
            if result and (reason := result.plan_rejection(key)):
                status = "Plan écarté\n" + _short(reason, 34)
            else:
                status = "Plan expiré" if plan else "Aucun nouveau plan actif"
        card = self._cards.get(plan.epic if plan else epic)
        if card and (not plan or plan.revision == card.plan.revision):
            status += "\n" + card.state
        elif result and action and result.response.get("priority_market") == key:
            status += "\nPriorité GPT"
        return name, self._quote(epic, now, row), tech, title, context, status, quality

    def _details(self, market, epics, h, plan, result, products, now):
        parts = [f"<h3>{escape(_MARKET.get(market, market))} · Séance</h3>"]
        if result:
            if reason := result.plan_rejection(market):
                parts.append(f"<p><b>Plan écarté</b> · {escape(reason)}</p>")
            parts.append(escape(result.response.get("summary", "")))
        if review := self.book.level_status(market, now):
            parts.append(f"<p><b>Réexamen local sans ordre</b> · {escape(review)}</p>")
        if plan:
            direction = "Achat" if plan.direction == "BUY" else "Vente"
            expired = " · expiré" if now >= min(plan.expires_at, plan.advice_until) else ""
            parts.append(
                f"<p><b>{direction}{expired} · {escape(plan.epic)} · "
                f"révision {plan.revision}</b> · échéance {at(plan.expires_at)}"
                f" · réexamen {at(plan.review_at)} · {plan.horizon_minutes} min<br>"
                f"{escape(' → '.join(map(condition_text, plan.steps)))}<br>"
                f"Borne {plan.entry} · stop {plan.stop} · limite {plan.target}"
                f" · invalidé si {escape(condition_text(plan.invalidation))}<br>"
                f"{escape(plan.rationale)}</p>"
            )
        else:
            parts.append("<p>Aucun nouveau ticket issu de cet avis.</p>")
        for epic in epics:
            if card := self._cards.get(epic):
                from trading_ig_assistant.ui.pages.session_v2 import ticket_text

                ticket = ticket_text(card.ticket, card.plan.direction)
                parts.append(
                    f"<p><b>Décision locale · {escape(epic)} · {escape(card.state)}</b>"
                    f" · révision {escape(card.plan.revision)}<br>"
                    f"{escape(card.reason)} · {escape(card.progress)}<br>"
                    + escape(ticket).replace("\n", "<br>")
                    + "</p>"
                )
            product = products.get(epic)
            feed = getattr(self.controller, "seance", None)
            loaded = getattr(feed, "_loaded", {}).get(epic)
            if loaded and product and loaded.expiry == product.expiry and loaded.issues:
                parts.append("<p>" + escape(" · ".join(loaded.issues)) + "</p>")
            metrics = self._metrics(epic, product, h)
            if metrics:
                counts = []
                for frame in ("H1", "H4"):
                    m = metrics[frame]
                    info = f"{frame} {m.get('bars', 0)}/21 consécutives"
                    if m.get("observed_count"):
                        info += f" · {m['observed_count']} observées"
                        info += f" · {m.get('breaks', 0)} interruptions"
                    counts.append(info)
                parts.append("<p>" + "<br>".join(counts) + "</p>")
                if any(m.get("observed_count") for m in metrics.values()):
                    parts.append(
                        "<p>* Tendance partielle sur les clôtures disponibles. "
                        "Cette tendance ne confirme aucune entrée.</p>"
                    )
            if product and product.status in {"UNIVERSE", "OFFLINE"}:
                count = len(self._indicative.get((epic, product.expiry), ()))
                parts.append(
                    "<p>Cours indicatifs uniquement · contrat non négociable."
                    + (f" Graphique M1 indicatif · {count} minutes." if count else "")
                    + "</p>"
                )
            text = self._quote(epic, now, product).replace("\n", " · ")
            if product:
                text = (
                    f"{product.product_type} · {product.expiry or 'Échéance inconnue'}"
                    f" · {product.status or 'Statut inconnu'} · {text}"
                    f" · KO {price(product.ko_level)} · strike {price(product.strike)}"
                )
            parts.append(f"<b>{escape(epic)}</b> · {escape(text)}<br>")
        proofs, cited = [], defaultdict(set)
        for o in self.book.latest.values():
            if o.market not in (market, "GLOBAL"):
                continue
            cited[o.dossier_id].update(o.evidence)
            label = _FIELDS.get(o.field, o.field)
            value = _value(o)
            state = " · expiré" if not o.valid(now) else ""
            text = (
                f"<p><b>{escape(label)}{state}</b> · {escape(value)}"
                f" · {escape(o.reason)} · {at(o.received_at)}</p>"
            )
            if o.market == market:
                parts.append(text)
            proofs.append(
                text + f"{escape(o.epic or o.market)} · dossier {o.dossier_id} · "
                f"{at(o.as_of)} → {at(o.expires_at)} · "
                f"{escape(', '.join(o.evidence))}"
            )
        if h:
            proofs.insert(
                0,
                f"<b>{escape(h['epic'])} · {h['basis']}</b> · "
                f"{h['complete_h1_sessions']}/5 séances H1 complètes · "
                f"{h['unknown_M1_minutes']} min M1 inconnues · "
                f"{h['closed_minutes']} min fermées · "
                f"{'résolution réduite' if h['degraded'] else 'séries disponibles'}"
                f" · {escape(' · '.join(h['issues']))}<br>",
            )
            for k, values in h["indicators"].items():
                measures = " · ".join(
                    f"{key} {v if v is not None else '—'}" for key, v in values.items()
                )
                proofs.insert(
                    1,
                    f"<b>{k} · {h['sent'][k]}/{h['counts'][k]} envoyées</b> {escape(measures)}<br>",
                )
        for packet in reversed(self.book.history):
            ids = cited.pop(packet.dossier_id, ())
            if not ids and packet is not result:
                continue
            links = dict(packet.links)
            for s in packet.packet["dossier"]["sources"] + packet.packet["sources"]:
                key = s["source_id"]
                if key not in ids and packet is not result:
                    continue
                date = s.get("published_at_utc") or s.get("scheduled_at_utc") or "non daté"
                url = links.get(key, "")
                title = escape(s["title"])
                if url.startswith("https://"):
                    title = f'<a href="{escape(url)}">{title}</a>'
                proofs.append(
                    f"<p>{packet.dossier_id} · {escape(key)} · {escape(date)} · {title}</p>"
                )
        history = []
        for r in reversed(self.book.history):
            items = [o for o in r.observations if o.market == market]
            reasons = [e for e in r.errors if e.startswith(market + " · ") or " · " not in e]
            if not items and not reasons:
                continue
            values = [
                f"{_FIELDS[o.field]} · {_value(o)} · {o.reason}"
                for o in items
                if o.field
                in {"action", "change", "bias", "suspend", "risk", "scenario", "publication"}
            ]
            for epic in epics:
                card = self._cards.get(epic)
                if card and any(o.revision == card.plan.revision for o in items):
                    values.append(
                        f"Décision locale sur cette révision · {card.state} · {card.reason}"
                    )
            history.append(
                f"<p><b>{at(r.received_at)} · {r.dossier_id}</b><br>"
                + "<br>".join(map(escape, (*reasons, *values)))
                + "</p>"
            )
        _set_html(self.detail, "".join(parts))
        _set_html(self.proofs, "".join(proofs) or "Aucune preuve reçue.")
        _set_html(self.history, "".join(history) or "Aucun avis reçu.")
        self._draw(result, h, plan)

    def _draw(self, result, h, plan):
        frame = self.frame.currentText()
        if frame == "M1 indicatif":
            epics = self._markets().get(self._current, ())
            row = next(
                (
                    p
                    for p in getattr(self.controller, "catalogue", ())
                    if p.epic in epics and (p.epic, p.expiry) in self._indicative
                ),
                None,
            )
            series = self._indicative.get((row.epic, row.expiry), ()) if row else ()
            key = (
                self._current,
                frame,
                series[-1].series if series else None,
                (series[-1].bid.timestamp if series else None),
            )
            if key == self._chart_key:
                return
            self._chart_key = key
            self.chart.clear()
            if not series:
                self.chart.setTitle("Aucune minute indicative pour cette échéance")
                return
            self.chart.setTitle(f"{escape(row.epic)} · {escape(row.expiry)} · BID indicatif")
            self.chart.plot(
                [b.bid.timestamp.timestamp() for b in series],
                [float(b.bid.close) for b in series],
                pen="#F2BE5E",
                symbol="o",
                symbolSize=4,
            )
            return
        key = self._current, frame, result.dossier_id if result else None
        if self._chart_key == key:
            return
        self._chart_key = key
        self.chart.clear()
        if not h:
            self.chart.setTitle("Aucune bougie transmise")
            return
        self.chart.setTitle(f"{escape(h['epic'])} · {h['basis']} · {at(result.as_of)} Paris")
        bars = h["bars"][frame]
        if not bars:
            return
        x = [
            datetime.strptime(k.split("@")[1], "%Y%m%dT%H%MZ").replace(tzinfo=UTC).timestamp()
            for k, _ in bars
        ]
        values = [list(map(float, s.split())) for _, s in bars]
        width = {"M5": 300, "M15": 900, "H1": 3600, "H4": 14400}[frame]
        for upward, color in ((True, "#47D5AA"), (False, "#FF868F")):
            group = [
                (t, o, hi, lo, c)
                for t, (o, hi, lo, c) in zip(x, values, strict=True)
                if (c >= o) == upward
            ]
            if not group:
                continue
            xs, starts, highs, lows, ends = zip(*group, strict=True)
            self.chart.plot(
                [t for t in xs for _ in range(2)],
                [v for pair in zip(highs, lows, strict=True) for v in pair],
                connect="pairs",
                pen=color,
            )
            self.chart.addItem(
                pg.BarGraphItem(
                    x=xs, y0=starts, y1=ends, width=width * 0.65, brush=color, pen=color
                )
            )
        if plan:
            for label, value, color in (
                ("Seuil", plan.steps[-1].threshold, "#80BAFF"),
                ("Stop", plan.stop, "#FF868F"),
                ("Limite", plan.target, "#47D5AA"),
            ):
                self.chart.addLine(
                    y=float(value),
                    pen=pg.mkPen(color, style=QtCore.Qt.DashLine),
                    label=f"{label} {value}",
                )
        self.chart.enableAutoRange()
