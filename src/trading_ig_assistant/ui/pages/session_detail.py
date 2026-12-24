"""One exact favourite, one chart and one local preview in the existing analysis panel."""

from __future__ import annotations

from html import escape

from PyQt5 import QtCore, QtGui

from trading_ig_assistant.services.session_preparation import PARIS
from trading_ig_assistant.ui.pages.demo_review import Card

_LABEL = dict(
    watching="Surveillance",
    confirmed="Clôtures confirmées",
    alert="Alerte locale",
    suspended="Suspension",
    invalid="Invalidé",
    expired="Expiré",
    missed="Écarté",
    closed="Suivi terminé",
    retest="Retest attendu",
)
_KINDS = dict(
    previous_high="Haut veille",
    previous_low="Bas veille",
    week_high="Haut 5 séances",
    week_low="Bas 5 séances",
    pivot_high="Sommet",
    pivot_low="Creux",
    upper_rejection="Rejet haut",
    lower_rejection="Rejet bas",
    range_high="Consolidation haute",
    range_low="Consolidation basse",
    flip_support="Ancienne résistance",
    flip_resistance="Ancien support",
)
_BIAS = dict(NEUTRAL="Neutre", LONG="Haussier", SHORT="Baissier", UNKNOWN="Non déterminé")
_MARKET = dict(
    FRANCE_40="France 40",
    GERMANY_40="Allemagne 40",
    US_TECH_100="US Tech 100",
    US_CRUDE="Pétrole US",
    SPOT_GOLD="Or Spot",
)


def price(x):
    return "—" if x is None else f"{x:,.2f}".replace(",", " ").replace(".", ",")


def at(t):
    return t.astimezone(PARIS).strftime("%d/%m %H:%M") if t else "—"


def rank(view):
    w, r = view.watch, view.data.review
    valid = (
        r
        and view.data.at < r.advice.review
        and (not r.advice.until or r.advice.until > view.data.at)
    )
    return (
        0
        if w and w.state == "alert"
        else 1
        if w and not w.terminal and valid and r.priority
        else 2
        if w and w.state == "confirmed"
        else 3
        if w and not w.terminal and w.count
        else 4
        if w and not w.terminal
        else 5
    )


def condition(view):
    w = view.watch
    if not w:
        return view.data.issue or view.preparation.reason
    t = w.thesis
    if w.terminal or w.state in ("alert", "confirmed", "retest"):
        return w.reason
    if view.data.issue:
        return view.data.issue
    return (
        ("Retour · " if w.refused else "")
        + f"{'Achat' if t.side == 'BUY' else 'Vente'} si M{t.minutes} {t.basis} "
        f"{t.operator} {price(t.trigger)} · {w.count}/{w.required}"
    )


def priority(views):
    best = min(views.values(), key=rank, default=None)
    if best and rank(best) == 4:
        count = sum(rank(v) == 4 for v in views.values())
        return (
            f"Séance · {count} scénario(s) sous surveillance · "
            "aucune première clôture de confirmation"
        )
    if not best or rank(best) >= 4:
        return "Séance · aucune priorité confirmée · attente d’une structure ou d’un avis documenté"
    return (
        f"{'Priorité GPT' if rank(best) == 1 else 'À surveiller'} · "
        f"{_MARKET.get(best.data.market, best.data.market)} · {condition(best)}"
    )


def session_card(view, previous=None):
    data, w, r = view.data, view.watch, view.data.review
    opinion = _BIAS.get(r.advice.bias, "—") if r else "Sans avis"
    if r and (r.advice.review <= data.at or r.advice.until and r.advice.until <= data.at):
        opinion = "Expiré"
    tone = (
        "blocked"
        if w and w.terminal or data.interrupted
        else "ready"
        if w and w.state == "alert"
        else "waiting"
    )
    status = (
        "★ GPT · "
        if rank(view) == 1
        else "● "
        if rank(view) <= 3
        else "Attente · "
        if w and not w.terminal
        else ""
    )
    status += condition(view)
    detail = [f"PLAN DE SÉANCE    ·    {data.history.epic}    ·    {data.history.expiry}", status]
    if w:
        t = w.thesis
        detail += [
            f"{_LABEL[w.state]} · {t.origin} · du {at(t.created)} au {at(t.expires)} Paris",
            w.reason if not w.terminal else "Nouvelle analyse nécessaire",
        ]
    detail += [
        data.issue or data.refusal or (r.advice.conclusion if r else "Sans avis GPT exploitable"),
        f"{sum(bool(s.start) and not s.current for s in data.history.sessions)}/5"
        " dates avant ce jour"
        + f" · {'couverture partielle' if data.history.partial else 'couverture complète'}"
        + f" · {len(data.history.levels)} zones BID",
        (
            f"{r.advice.event} · {at(r.advice.event_utc)} Paris"
            if r and r.advice.event
            else data.calendar.split(" · https://")[0]
        ),
        "Simulation locale · aucun ordre différé enregistré par ce suivi",
    ]
    return Card(
        previous.signal_id if previous else "",
        previous.direction if previous else "",
        opinion,
        status,
        tone,
        "\n".join(detail),
        previous.strength if previous else "",
    )


def _plot(view, width):
    """Paint only actual M5 closes. Horizontal distances reflect elapsed UTC time."""
    w, history = view.watch, view.data.history
    bars = [b for b in history.bars if b.minutes == 5][-48:]
    if not w or len(bars) < 2:
        return
    t = w.thesis
    image = QtGui.QImage(width, 152, QtGui.QImage.Format_ARGB32_Premultiplied)
    image.fill(QtGui.QColor("#0b1626"))
    p = QtGui.QPainter(image)
    try:
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setFont(QtGui.QFont("Segoe UI", 8))
        right = width - 105
        values = [b.close for b in bars] + [t.stop, t.target, t.low, t.high]
        floor, roof = min(values), max(values)

        def y(v):
            return 22 + int(102 * (roof - v) / (roof - floor))

        def x(b):
            return 9 + int((right - 14) * (b.end - bars[0].end) / (bars[-1].end - bars[0].end))

        p.fillRect(8, y(t.high), right - 7, max(2, y(t.low) - y(t.high)), QtGui.QColor("#413a29"))
        last_label = 0
        lines = [
            ("Seuil", t.trigger, "#ffcb62"),
            ("Stop", t.stop, "#ff8188"),
            ("Limite", t.target, "#66dda9"),
        ]
        for label, value, color in sorted(lines, key=lambda row: y(row[1])):
            p.setPen(QtGui.QPen(QtGui.QColor(color), 1, QtCore.Qt.DashLine))
            p.drawLine(8, y(value), right, y(value))
            last_label = max(last_label + 14, y(value) + 4)
            p.drawText(right + 4, last_label, f"{label}  {price(value)}")
        p.setPen(QtGui.QPen(QtGui.QColor("#466b94"), 1))
        for bar in bars:
            p.drawLine(x(bar), max(20, y(bar.high)), x(bar), min(127, y(bar.low)))
        p.setPen(QtGui.QPen(QtGui.QColor("#79baff"), 1.7))
        for a, b in zip(bars, bars[1:], strict=False):
            if a.end == b.start:
                p.drawLine(x(a), y(a.close), x(b), y(b.close))
            else:
                p.drawPoint(x(a), y(a.close))
                p.drawPoint(x(b), y(b.close))
        p.setPen(QtGui.QColor("#aec4e4"))
        p.drawText(8, 13, "M5  ·  clôtures BID  ·  Paris")
        p.drawText(8, 145, at(bars[0].end))
        p.drawText(right - 66, 145, at(bars[-1].end))
    finally:
        p.end()
    return image


def _group(title, *lines):
    lines = "<br>".join(escape(str(s)) for s in lines if s)
    return f'<p><b style="color:#96caff">{escape(title)}</b><br>{lines}</p>' if lines else ""


def _line(items):
    return "  ·  ".join(f"{key} {price(x)}" for key, x in items)


def content(v):
    d, w, tkt = v.data, v.watch, v.preview
    h, q, r, sent = d.history, d.quote, d.review, d.sent
    parts = ['<div style="font-size:12px;color:#ebf3ff">']
    if w and tkt:
        t = w.thesis
        buy = t.side == "BUY"
        side = "Achat" if buy else "Vente"
        title = (
            ("Simulation locale" if tkt.priced else "Alerte technique")
            if tkt.confirmed
            else ("Ticket écarté" if w.terminal else "Ticket prévisionnel")
        )
        parts += [
            _group(
                f"{title}   ·   {side}   ·   {_LABEL[w.state]}",
                f"Zone {price(t.low)} – {price(t.high)}   ·   "
                f"{t.basis} {t.operator} {price(t.trigger)}",
                f"{w.count}/{w.required} clôtures M{t.minutes}"
                + (" puis retest" if t.retest else "")
                + f"   ·   {'ASK maximal' if buy else 'BID minimal'} {price(t.cap)}",
                _line(
                    (
                        ("Vente", q.bid if q else None),
                        ("Achat", q.ask if q else None),
                        ("Spread du ticket", tkt.spread),
                    )
                ),
                f"Entrée {'observée' if tkt.confirmed else 'limite admissible'} {price(tkt.entry)}"
                + f"   ·   Invalidation M{t.minutes} {'<' if buy else '>'} {price(t.invalidation)}",
                f"Stop {price(t.stop)} ({price(tkt.stop_points)} pts)   ·   "
                f"Limite {price(t.target)} ({price(tkt.target_points)} pts)",
                _line(
                    (
                        ("Frais €", tkt.fees_eur),
                        ("Glissement €", tkt.slippage_eur),
                        ("Couverture €", tkt.margin_eur),
                    )
                ),
            ),
            '<table width="100%" bgcolor="#0b1626" cellpadding="5" cellspacing="0"><tr>'
            + "".join(
                f'<td width="33%"><span style="color:#9cb4cd">{label}</span><br>'
                f'<b style="color:{color};font-size:14px">{price(value)}</b></td>'
                for label, value, color in (
                    ("Quantité", tkt.quantity, "#ebf3ff"),
                    ("Perte €", tkt.loss_eur, "#ff9196"),
                    ("Gain €", tkt.gain_eur, "#66dda9"),
                )
            )
            + "</tr></table><p>"
            + escape(tkt.reason)
            + "</p>",
            '<p style="margin:0"><img src="session:plot"></p>'
            if sum(b.minutes == 5 for b in h.bars) >= 2
            else "",
            _group(
                "Prochaine décision",
                condition(v),
                w.context.reason,
                w.context.source,
                "Contexte jusqu’au " + at(w.context.until) if w.context.until else "",
                f"Réexamen {at(t.review)} · validité {at(t.expires)}",
                f"Entrée {t.entry_minutes} min après confirmation · "
                f"détention {str(t.hold_minutes) + ' min' if t.hold_minutes else 'non précisée'}",
                "Confirmation " + at(w.confirmed) + " · jusqu’au " + at(w.entry_until)
                if w.confirmed
                else "",
                "Alerte " + at(w.alerted) if w.alerted else "",
                f"Sortie {at(w.exit_at)} · {price(w.exit_price)}" if w.exit_at else "",
                "Interruption le " + at(w.interrupted) if w.interrupted else "",
                t.rationale,
                "ATR 14 M5 actuel " + price(v.preparation.atr),
            ),
            _group("À raccorder pour le calcul financier", *tkt.missing),
        ]
    else:
        parts.append(_group("Abstention", d.issue, v.preparation.reason))
    if d.is_barrier:
        parts.append(
            _group(
                "Knock-out IG",
                price(d.ko_level)
                if d.ko_level is not None
                else "Niveau non vérifié · voir le contrat Barrière IG",
            )
        )
    parts.append(_group("Calendrier du marché · Paris", d.calendar))
    if r:
        a = r.advice
        parts.append(
            _group(
                "Lecture GPT · " + at(r.received) + (" · à réexaminer" if d.at >= a.review else ""),
                a.conclusion,
                r.text,
                v.message,
                "Biais actuel · " + _BIAS.get(a.bias, a.bias),
                a.reason,
                "Argument contraire · " + a.counter_case,
                a.hypothesis,
                a.missing,
                a.fact,
                ("Publication " + at(a.published_utc) + " · réception " + at(a.received_utc))
                if a.published_utc
                else "",
                a.reaction,
                f"{a.event} · {at(a.event_utc)} Paris" if a.event else "",
                "Avant · " + a.before,
                "Après · " + a.after,
                "Réexamen · " + at(a.review),
                "Niveaux · " + ", ".join(a.level_ids) if a.level_ids else "",
                "Bougies · " + ", ".join(a.bar_ids) if a.bar_ids else "",
                a.calculation,
                *r.sources,
            )
        )
    else:
        parts.append(_group("Avis GPT", d.refusal or "Aucun avis actuel sur ce contrat"))
    parts.append(
        _group(
            "Dossier transmis à GPT",
            f"{sent.sessions} résumés · {sent.request_bytes} octets au total · "
            + ("résolution réduite" if sent.degraded else "résolution conservée")
            if sent
            else "Aucune synthèse de séance transmise pour ce contrat",
            " · ".join(f"{k} {n}" for k, n in sent.sent.items()) if sent else "",
        )
    )
    parts.append(
        _group(
            "Couverture IG · BID · heure de Paris",
            f"{h.epic} · {h.expiry} · {'partielle' if h.partial else 'complète'}",
            f"{sum(g.kind == 'unknown' for g in h.gaps)} interruptions sans calendrier attesté",
            *(
                (
                    f"{at(s.start)} – {at(s.end)} · "
                    if s.start
                    else f"{s.day:%d/%m} · séance sans cours · "
                )
                + " / ".join(f"{k} {n}" for k, n in s.counts.items())
                + f" · {s.missing_minutes} min non expliquées · {s.closed_minutes} min fermées"
                for s in h.sessions
            ),
            *h.issues,
        )
    )
    for z in sorted(h.levels, key=lambda x: not w or x.id != w.thesis.zone_id):
        parts.append(
            _group(
                f"{_KINDS.get(z.kind, z.kind)}  ·  {price(z.low)} – {price(z.high)}",
                f"{z.id} · {('H1' if z.minutes == 60 else 'M' + str(z.minutes))}"
                f" · connu le {at(z.observed_utc)}",
                ", ".join(z.origin),
                *(
                    f"{at(test.ready)} · {price(test.close)} · "
                    + {"held": "tenu", "failed": "franchi", "inside": "dans la zone"}.get(
                        test.outcome, test.outcome
                    )
                    for test in z.tests
                ),
            )
        )
    return "".join(parts) + "</div>"


def render(browser, view):
    # Preserve the scroll anchor and avoid replacing the document on unchanged ticks.
    epic = view.data.history.epic
    cached = getattr(browser, "_session_render", None)
    if (
        cached
        and cached[0] is view
        and cached[1] == browser.viewport().width()
        and (browser.property("planHtml") == cached[2])
    ):
        return
    html = content(view)
    browser._session_render = (view, browser.viewport().width(), html)
    width = max(270, browser.viewport().width() - 24)
    if browser.property("planHtml") == html and browser.property("plotWidth") == width:
        return
    bar = browser.verticalScrollBar()
    offset = bar.value() if browser.property("sessionEpic") == epic else 0
    browser.setProperty("sessionEpic", epic)
    browser.setProperty("planHtml", html)
    browser.setProperty("plotWidth", width)
    if 'src="session:plot"' in html:
        image = _plot(view, width)
        browser.document().addResource(
            QtGui.QTextDocument.ImageResource, QtCore.QUrl("session:plot"), image
        )
    browser.setHtml(html)
    bar.setValue(offset)
