"""Démonstration synthétique hors ligne de la comparaison prospective."""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

from trading_ig_assistant.v2.benchmark import GPT, Experiment, virtual
from trading_ig_assistant.v2.health import Filter, HealthJournal, Scope
from trading_ig_assistant.v2.health_report import eur, lines, pct, report
from trading_ig_assistant.v2.health_validation import stressed
from trading_ig_assistant.v2.risk import Terms

SOURCE = Scope("SYNTHÉTIQUE", "local", "Rejeu")
BASE = datetime(2026, 1, 5, 12, 5, tzinfo=UTC)
TERMS = Terms(
    "X",
    D(1),
    D(1),
    D(".5"),
    D(".5"),
    D(".01"),
    D(1),
    D(1),
    D(10),
    D(0),
    D(0),
    D(0),
    D(0),
    D(0),
    D(0),
    max_size=D(1),
)


def session(
    experiment,
    day,
    action,
    pnl,
    *,
    side="BUY",
    terms=TERMS,
    market="Indice",
    capacity=None,
    tradable=True,
):
    """Cassure de dix points de risque. Les prix de sortie arrivent après la décision."""
    at = BASE + timedelta(days=day)
    down = side == "SELL"
    sign = -1 if down else 1
    epic = terms.epic
    for i, frame in (
        (245, "H4"),
        (65, "H1"),
        (50, "M15"),
        (35, "M15"),
        (20, "M15"),
        (5, "H4"),
        (5, "H1"),
        (5, "M15"),
        (5, "M5"),
    ):
        close = 1000 - sign * (6 if i > 5 else 3)
        low, high = sorted((1000 - sign, 1000 - 10 * sign))
        t = at - timedelta(minutes=i)
        experiment.bar(market, epic, frame, t, t, high, low, close)
    experiment.advice(
        market,
        epic,
        at,
        f"I{day}",
        action,
        at + timedelta(hours=1),
        side=side,
        stop=1000 - 10 * sign,
        target=1000 + 30 * sign,
        bound=1000,
        confidence="Moyenne",
        reference=1000,
        horizon=120,
    )
    experiment.bar(market, epic, "M5", at, at, 1001, 999, 1000)
    experiment.quote(
        market,
        epic,
        at + timedelta(seconds=1),
        1000,
        1000,
        terms,
        capacity=capacity,
        tradable=tradable,
    )
    if tradable:
        level = 1000 + sign * pnl
        experiment.quote(market, epic, at + timedelta(hours=2, seconds=1), level, level, terms)


def synthetic(journal, *, factor=D(1)):
    exp = Experiment(journal, SOURCE, 3200, latency_ms=150)
    markets = ("France 40", "Allemagne 40", "US Tech 100", "Or", "Pétrole")
    for i in range(25):
        day = i + 2 * (i // 5)
        market = markets[i % 5]
        if i in (4, 13):
            exp.quote(market, "X", BASE + timedelta(days=day), 1000, 1001, TERMS)
            continue
        action = {2: "veto", 6: "veto", 11: "failure", 18: "veto"}.get(i, "allow")
        terms = replace(
            TERMS,
            epic="X" + str(i % 5),
            slippage=D(".5"),
            commission_open=D(".25"),
            commission_close=D(".25"),
        )
        session(
            exp,
            day,
            action,
            (30, -10, 30, -12, 8, 2, -12, 30)[i % 8],
            market=market,
            terms=stressed(terms, factor),
            side="BUY" if i % 2 else "SELL",
        )
        journal.record(
            SOURCE, "api", f"r{i}", BASE + timedelta(days=day), amount_eur=D(".01"), estimated=True
        )
    return report(journal, virtual(SOURCE, GPT), Filter())


def capture(journal, destination):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["WINDIR"]) / "Fonts"))
    from PyQt5 import QtCore, QtGui, QtWidgets

    from trading_ig_assistant.ui.pages.strategy_health import StrategyHealthPage
    from trading_ig_assistant.ui.theme import ThemeManager

    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    ThemeManager().apply(application)
    if os.name == "nt":
        application.setFont(QtGui.QFont("Segoe UI", 10))
    page = StrategyHealthPage(journal)
    page.set_scope(virtual(SOURCE, GPT))
    page.resize(1360, 855)
    page.show()
    loop = QtCore.QEventLoop()
    page.summaryChanged.connect(loop.quit)
    QtCore.QTimer.singleShot(10000, loop.quit)
    loop.exec()
    application.processEvents()
    if not page.view or not page.grab().save(str(destination)):
        raise RuntimeError("Capture Qt impossible")
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, help="Nouveau PNG de la page synthétique")
    args = parser.parse_args()
    if args.capture and args.capture.exists():
        parser.error("Le fichier de capture existe déjà")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("EXEMPLE SYNTHÉTIQUE · 25 séances fictives · aucune connexion")
    for factor in (D(1), D("1.5")):
        journal = HealthJournal()
        result = synthetic(journal, factor=factor)
        print(f"\nCoûts unitaires et glissement × {factor}")
        print(*lines(result), sep="\n")
        c = result.comparison
        print("Écart après API", eur(c.after_api))
        if c.interval:
            print(
                "Intervalle descriptif de l’écart moyen par séance",
                " à ".join(map(eur, c.interval)),
            )
        for arm, values in c.metrics.items():
            print(
                f"{arm} · {values['positions']} positions · "
                f"recul {pct(values['drawdown'])} · rendement {pct(values['return'])}"
            )
        if args.capture and factor == 1:
            capture(journal, args.capture)
        journal.close()


if __name__ == "__main__":
    main()
