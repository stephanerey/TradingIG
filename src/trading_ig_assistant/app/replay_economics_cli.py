"""Run a bounded read-only market-filter comparison from the console."""

from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING

from trading_ig_assistant import __version__
from trading_ig_assistant.adapters.official_market_watch import official_market_watch_sources
from trading_ig_assistant.app.config import (
    IGEnvironment,
    default_config_path,
    default_paper_database_path,
    load_config,
)
from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_data import ChartPriceBasis, opaque_ig_account_ref
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_sentiment import SENTIMENT_POLICY_VERSION, MarketSentiment
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.replay import (
    ReplayDataset,
    ReplayExperimentConfig,
    ReplayPricePrecision,
)
from trading_ig_assistant.domain.risk import RiskRejectionReason
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore, StoreNotInitializedError
from trading_ig_assistant.services.market_sentiment_economics_service import (
    REPLAY_OHLC_FILL_MODEL_VERSION,
    MarketSentimentEconomicsComparison,
    ReplayEconomicsAssumptions,
    simulate_market_sentiment_economics,
)
from trading_ig_assistant.services.market_sentiment_replay_service import (
    MAX_SENTIMENT_REPLAY_CANDLES,
    MarketSentimentReplayComparison,
    run_market_sentiment_replay,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.replay_validation_service import (
    build_chronological_validation_plan,
)
from trading_ig_assistant.services.scanner_preview_service import (
    default_scanner_strategy_profile,
    required_closed_candles,
)
from trading_ig_assistant.services.strategy_lab_dataset_service import (
    StrategyLabDatasetRequest,
    StrategyLabDatasetService,
    StrategyLabDatasetUnavailable,
)
from trading_ig_assistant.services.technical_strategy_service import TrendFollowStrategy
from trading_ig_assistant.utils.money import format_money

if TYPE_CHECKING:
    from trading_ig_assistant.services.replay_postmortem_service import ReplayPostmortem

_MINUTE = timedelta(minutes=1)
_REFERENCE_EPICS = dict(INITIAL_IG_REFERENCE_EPICS)
_VARIANT_LABELS = {
    "technical_only": "Technique seule",
    "calendar_guarded": "Technique + calendrier",
    "calendar_and_news": "Technique + calendrier + actualité",
}
_REQUIRED_ARGUMENTS = {
    "market": "--market",
    "epic": "--epic",
    "environment": "--environment",
    "price_basis": "--price-basis",
    "start": "--start",
    "end": "--end",
    "currency": "--currency",
    "initial_equity": "--initial-equity",
    "cash_per_point": "--cash-per-point",
    "spread_points": "--spread-points",
    "fee_per_unit_per_side": "--fee-per-unit-per-side",
    "slippage_points_per_side": "--slippage-points-per-side",
}
_DECISION_REASONS = {
    "BRACKET_BREACHED_AT_OPEN": "stop ou objectif déjà franchi à l'ouverture",
    "CALENDAR_COVERAGE_UNKNOWN": "calendrier indisponible",
    "CALENDAR_DATE_ONLY": "événement annoncé sans heure officielle",
    "CALENDAR_HOLD": "temporisation calendrier",
    "NEWS_CONTRADICTORY": "actualités contradictoires",
    "NEWS_EVIDENCE_UNKNOWN": "actualité directionnelle insuffisante",
    "NEWS_OPPOSES_TECHNICAL": "actualité opposée au signal",
    "NO_LATER_OPEN_IN_SAMPLE": "plus d'ouverture disponible dans la période",
    "OPEN_CALENDAR_COVERAGE_UNKNOWN": "calendrier indisponible à l'ouverture",
    "OPEN_CALENDAR_HOLD": "temporisation à l'ouverture",
    "OPEN_NEWS_CONTRADICTORY": "actualités contradictoires à l'ouverture",
    "OPEN_NEWS_EVIDENCE_UNKNOWN": "actualité insuffisante à l'ouverture",
    "OPEN_NEWS_OPPOSES_TECHNICAL": "actualité opposée au signal à l'ouverture",
    "OPEN_OUTSIDE_ENTRY_ZONE": "prix d'ouverture hors de la zone d'entrée",
    "POSITION_ALREADY_OPEN": "position déjà ouverte",
    "PRIOR_EXIT_NOT_YET_OBSERVED": "clôture précédente pas encore reçue",
    "SIGNAL_EXPIRED_BEFORE_OPEN": "signal expiré avant l'ouverture",
    "SIMULATED_ENTRY": "conditions d'entrée remplies",
    "SIMULATION_ENTRY_REFUSED": "entrée refusée par le simulateur",
    "SUPERSEDED_AT_OPEN": "signal remplacé par un signal plus récent",
    "TECHNICAL_LEVELS_INVALID": "niveaux techniques incompatibles avec l'ouverture",
    "TECHNICAL_LEVELS_UNAVAILABLE": "niveaux techniques indisponibles",
    "TECHNICAL_SIGNAL_EXPIRED": "signal technique expiré",
    "TECHNICAL_WAIT": "aucun signal technique",
    "UNOBSERVED_ENTRY_GAP": "données manquantes avant l'ouverture",
    RiskRejectionReason.DAILY_LOSS_LIMIT.value: "plafond de perte journalière",
    RiskRejectionReason.GLOBAL_EXPOSURE_LIMIT.value: "plafond de positions simultanées",
    RiskRejectionReason.PER_TRADE_LIMIT.value: "plafond de risque par trade",
    RiskRejectionReason.UNDERLYING_EXPOSURE_LIMIT.value: "plafond de positions sur le marché",
}
_POST_MORTEM_STATUS = {
    "wait": "attente",
    "not_filled": "entrée non exécutée",
    "risk_refused": "refus du risque",
    "executed": "entrée simulée",
}
_SIGNAL_DIRECTION = {"buy": "achat", "sell": "vente", "wait": "attente", "flat": "neutre"}
_EXIT_LABELS = {
    "manual": "clôture de la simulation",
    "stop": "stop",
    "target": "objectif",
    "knockout": "knock-out",
}
_EXECUTION_UNCERTAINTY = {
    "FORCED_CLOSE_AT_SAMPLE_END": "clôture forcée en fin d'échantillon",
    "INTRABAR_STOP_FIRST": "stop retenu car le stop et l'objectif ont été touchés",
    "STOP_GAP_AT_OPEN": "saut de cours au-delà du stop à l'ouverture",
    "UNOBSERVED_GAP": "cotations manquantes pendant la position",
}
_CAPACITY_EXAMPLE_MARKET_LABELS = {
    CanonicalUnderlyingId.FRANCE_40: "France 40",
    CanonicalUnderlyingId.GERMANY_40: "Allemagne 40",
    CanonicalUnderlyingId.US_TECH_100: "US Tech 100",
}
_POST_MORTEM_DETAIL_LIMIT = 12

_DATASET_REASONS = {
    "EMPTY_DATASET": "Aucune bougie STREAM attestée pour ce périmètre et cette période.",
    "DATASET_LIMIT_EXCEEDED": "La période dépasse la limite de bougies du replay.",
    "INSUFFICIENT_WARMUP": "La période ne contient pas assez de bougies de préchauffage.",
    "DATASET_GAP": "La période ne forme pas une série M1 continue et complète.",
    "INVALID_RECEIPT": "Une bougie a une heure de réception absente ou incohérente.",
}


def configure_replay_economics_parser(parser: argparse.ArgumentParser) -> None:
    examples = parser.add_mutually_exclusive_group()
    examples.add_argument(
        "--example", action="store_true", help="Exemple fictif, autonome et local."
    )
    examples.add_argument(
        "--capacity-example", action="store_true", help="Exemple fictif des plafonds de positions."
    )
    parser.add_argument(
        "--post-mortem", action="store_true", help="Détail des décisions et des entrées simulées."
    )
    parser.add_argument(
        "--post-mortem-csv",
        type=Path,
        metavar="FICHIER",
        help="Exporter toutes les décisions simulées dans un nouveau CSV local.",
    )
    parser.add_argument("--database", type=Path, help="Base SQLite locale à lire.")
    parser.add_argument("--config", type=Path, help="Configuration locale du compte sélectionné.")
    parser.add_argument("--market", choices=tuple(_REFERENCE_EPICS), help="Référence du Scanner.")
    parser.add_argument("--epic", help="EPIC exact de référence, sans substitution.")
    parser.add_argument("--environment", choices=tuple(IGEnvironment), help="Série DEMO ou LIVE.")
    parser.add_argument("--price-basis", choices=tuple(ChartPriceBasis), help="Base des prix OHLC.")
    parser.add_argument("--start", type=_utc_timestamp, help="Début inclus, ISO 8601 UTC.")
    parser.add_argument("--end", type=_utc_timestamp, help="Fin exclue, ISO 8601 UTC.")
    parser.add_argument("--currency", type=_currency, help="Devise de la simulation, ex. EUR.")
    for dest, help_text in (
        ("initial_equity", "Capital initial dans la devise choisie."),
        ("cash_per_point", "Exposition fixe dans la devise choisie par point."),
        ("spread_points", "Écart total acheteur-vendeur en points."),
        ("fee_per_unit_per_side", "Commission par côté et par unité de valeur par point."),
        ("slippage_points_per_side", "Glissement défavorable par côté, en points."),
    ):
        parser.add_argument(_REQUIRED_ARGUMENTS[dest], type=_decimal, help=help_text)
    parser.add_argument("--train-points", type=int, help="Bougies antérieures de la partition.")
    parser.add_argument("--validation-points", type=int, help="Bougies précédant le test.")
    parser.set_defaults(func=replay_economics)


def replay_economics(args: argparse.Namespace) -> int:
    extra = (*_REQUIRED_ARGUMENTS, "database", "config", "train_points", "validation_points")
    if args.capacity_example:
        if (
            any(getattr(args, name) is not None for name in extra)
            or args.post_mortem
            or args.post_mortem_csv is not None
        ):
            return _error("--capacity-example est un scénario fixe et s'utilise seul.")
        return _run_capacity_example()
    if args.example:
        if any(getattr(args, name) is not None for name in extra):
            return _error("--example est un scénario fixe, sans données locales ni réglages.")
    else:
        missing = [
            flag for dest, flag in _REQUIRED_ARGUMENTS.items() if getattr(args, dest) is None
        ]
        if missing:
            return _error("Arguments requis pour une base locale : " + " ".join(missing))
        if (args.train_points is None) != (args.validation_points is None):
            return _error("--train-points et --validation-points se renseignent ensemble.")

    profile = default_scanner_strategy_profile()
    warmup = required_closed_candles(profile)
    strategy = TrendFollowStrategy(profile.trend_follow)
    try:
        if args.example:
            dataset, market, sentiment_at = _example_dataset()
            assumptions = ReplayEconomicsAssumptions(
                initial_equity=Decimal("10000"),
                cash_per_point=Decimal("1"),
                spread_points=Decimal("0.02"),
                fee_per_unit_per_side=Decimal("0.01"),
                slippage_points_per_side=Decimal("0.01"),
            )
            currency = "EUR"
            train, validation = 24, 10
            scope_label = "Scénario fictif Or Spot · M1 · MID"
        else:
            market = CanonicalUnderlyingId(args.market)
            dataset, sentiment_at = _prepare_local_replay(args, market, warmup)
            assumptions = ReplayEconomicsAssumptions(
                initial_equity=args.initial_equity,
                cash_per_point=args.cash_per_point,
                spread_points=args.spread_points,
                fee_per_unit_per_side=args.fee_per_unit_per_side,
                slippage_points_per_side=args.slippage_points_per_side,
            )
            currency = args.currency
            train, validation = args.train_points, args.validation_points
            scope_label = (
                f"{market.value} · {args.epic} · {args.environment.upper()}"
                f" · M1 · {args.price_basis.upper()}"
            )
        plan = (
            build_chronological_validation_plan(
                dataset,
                train_points=train,
                validation_points=validation,
                test_points=len(dataset.candles) - train - validation,
            )
            if train is not None and validation is not None
            else None
        )
        revision = f"{__version__}/{SENTIMENT_POLICY_VERSION}/{REPLAY_OHLC_FILL_MODEL_VERSION}"
        experiment_id = sha256(
            repr(
                (
                    dataset.dataset_id,
                    dataset.dataset_version,
                    profile.profile_id,
                    revision,
                    assumptions,
                    currency,
                    train,
                    validation,
                )
            ).encode("utf-8")
        ).hexdigest()
        comparison = run_market_sentiment_replay(
            ReplayExperimentConfig(
                experiment_id=experiment_id,
                dataset_id=dataset.dataset_id,
                dataset_version=dataset.dataset_version,
                strategy_id=strategy.strategy_id,
                rules_version=profile.profile_id,
                code_revision=revision,
                management_mode="market-filter-comparison",
                currency=currency,
                fill_model_version=REPLAY_OHLC_FILL_MODEL_VERSION,
                price_precision=ReplayPricePrecision.OHLC_APPROXIMATION,
            ),
            dataset,
            strategy,
            market=market,
            sentiment_at=sentiment_at,
            required_warmup_points=warmup,
            validation_plan=plan,
        )
        report = simulate_market_sentiment_economics(
            comparison, dataset, assumptions, sentiment_at=sentiment_at
        )
    except _ReplayInputError as exc:
        return _error(str(exc))
    except StrategyLabDatasetUnavailable as exc:
        return _error(_DATASET_REASONS.get(exc.reason.value, "Série locale indisponible."))
    except (OSError, sqlite3.Error, StoreNotInitializedError):
        return _error("Base locale inaccessible ou schéma incompatible pour la lecture.")
    except (ValueError, ArithmeticError):
        return _error("Données, partition ou hypothèses de simulation invalides.")

    post_mortem = None
    if args.post_mortem or args.post_mortem_csv is not None:
        from trading_ig_assistant.services.replay_postmortem_service import build_replay_postmortem

        try:
            post_mortem = build_replay_postmortem(comparison, report, dataset)
        except ValueError:
            return _error("Les décisions et les exécutions ne peuvent pas être rapprochées.")
        if args.post_mortem_csv is not None:
            try:
                _export_post_mortem(args.post_mortem_csv, post_mortem, synthetic=args.example)
            except FileExistsError:
                return _error("Le fichier CSV existe déjà. Choisissez un nouveau fichier.")
            except OSError:
                return _error("Impossible d'écrire le fichier CSV demandé.")

    _print_report(report, comparison, scope_label, currency, len(dataset.candles), args.example)
    if args.post_mortem and post_mortem is not None:
        _print_post_mortem(post_mortem)
    if args.post_mortem_csv is not None:
        print("Export post-mortem CSV écrit.")
    return 0


def _prepare_local_replay(
    args: argparse.Namespace,
    market: CanonicalUnderlyingId,
    warmup: int,
) -> tuple[ReplayDataset, Callable[[CanonicalUnderlyingId, datetime], MarketSentiment]]:
    if args.end <= args.start or args.end - args.start > MAX_SENTIMENT_REPLAY_CANDLES * _MINUTE:
        raise _ReplayInputError(
            f"Indiquez une période croissante de {MAX_SENTIMENT_REPLAY_CANDLES} M1 au plus."
        )
    try:
        config = load_config(args.config or default_config_path())
    except (OSError, ValueError):
        raise _ReplayInputError("Configuration locale illisible.") from None
    if args.epic != _REFERENCE_EPICS[market] or any(
        item.product_epic == args.epic
        and (item.canonical_underlying_id != market or item.reference_epic != args.epic)
        for item in config.product_market_bindings
    ):
        raise _ReplayInputError("L'EPIC ne correspond pas à la référence approuvée de ce marché.")

    environment = IGEnvironment(args.environment)
    selected_account = config.connection_profiles[environment].selected_account_id
    if not selected_account or not selected_account.strip():
        raise _ReplayInputError("Aucun compte sélectionné enregistré pour cet environnement.")
    scope = MarketCandleScope(
        environment.value,
        opaque_ig_account_ref(selected_account),
        args.epic,
        ChartPriceBasis(args.price_basis),
    )
    store = SQLiteStore(args.database or default_paper_database_path(), read_only=True)
    data = StrategyLabDatasetService(MarketCandleRepository(store)).qualify(
        StrategyLabDatasetRequest(
            scope,
            args.start,
            args.end,
            warmup,
            max_candles=MAX_SENTIMENT_REPLAY_CANDLES,
            point_in_time_stream=True,
        )
    )
    dataset = data.replay_dataset
    history = MarketWatchService(
        official_market_watch_sources(), JournalEventRepository(store)
    ).prepare_replay_history(
        starts_at_utc=args.start,
        ends_at_utc=dataset.candle_available_at(len(dataset.candles) - 1),
    )
    return dataset, history.score


def _example_dataset() -> tuple[
    ReplayDataset,
    CanonicalUnderlyingId,
    Callable[[CanonicalUnderlyingId, datetime], MarketSentiment],
]:
    start = datetime(2026, 6, 15, 10, tzinfo=UTC)
    market = CanonicalUnderlyingId.SPOT_GOLD
    release = start + 70 * _MINUTE
    step = Decimal("0.10")
    candles = []
    for index in range(126):
        price = Decimal("100") + index * step
        candles.append(
            AnalysisCandle(
                timestamp_utc=start + index * _MINUTE,
                open=price,
                high=price + Decimal("0.80"),
                low=price - Decimal("0.70"),
                close=price + step,
                volume=None,
                closed=True,
            )
        )
    dataset = ReplayDataset(
        dataset_id="replay-economics-fiction-or-spot",
        dataset_version="1",
        instrument_id=_REFERENCE_EPICS[market],
        timeframe="60s",
        source="SYNTHETIC",
        price_basis=ChartPriceBasis.MID.value,
        resolution_seconds=60,
        candles=tuple(candles),
        available_at_utc=tuple(
            candle.timestamp_utc + _MINUTE + timedelta(milliseconds=100) for candle in candles
        ),
    )
    watch = (
        WatchItem(
            "fiction-fomc",
            "FOMC Meeting",
            "Federal Reserve (fixture)",
            "https://www.federalreserve.gov/newsevents/fiction-calendar.htm",
            ContextCategory.CENTRAL_BANK,
            start,
            scheduled_at_utc=release,
            tags=("fomc", "us"),
            markets=(market,),
        ),
        WatchItem(
            "fiction-announcement",
            "Federal Reserve lowers the target range for the federal funds rate",
            "Federal Reserve (fixture)",
            "https://www.federalreserve.gov/newsevents/pressreleases/monetary-fiction.htm",
            ContextCategory.CENTRAL_BANK,
            release + _MINUTE,
            published_at_utc=release,
            markets=(market,),
        ),
    )

    def context(selected_market: CanonicalUnderlyingId, as_of_utc: datetime) -> MarketSentiment:
        return score_market_sentiment(
            selected_market, watch, as_of_utc=as_of_utc, calendar_covered=True
        )

    return dataset, market, context


def _print_report(
    report: MarketSentimentEconomicsComparison,
    comparison: MarketSentimentReplayComparison,
    scope: str,
    currency: str,
    count: int,
    synthetic: bool,
) -> None:
    print(
        "Comparaison en simulation locale · Données fictives"
        if synthetic
        else "Comparaison en simulation locale · Bougies STREAM de la base"
    )
    print(scope)
    print(
        f"Fenêtre simulée : {report.starts_at_utc.isoformat()} au {report.ends_at_utc.isoformat()}"
    )
    print(f"Jeu : {count} bougies · SHA-256 {report.dataset_sha256}")
    if report.test_partition is not None:
        print(f"Partition chronologique de test : {report.test_partition.point_count} bougies.")
    else:
        print("Échantillon exploratoire complet.")
    costs = report.assumptions
    print(
        f"Hypothèses : {format_money(costs.initial_equity)} {currency} de capital, "
        f"{costs.cash_per_point} {currency}/point, spread {costs.spread_points} pts, "
        f"glissement {costs.slippage_points_per_side} pts/côté, "
        f"commission {costs.fee_per_unit_per_side} {currency}/unité/côté."
    )
    print(
        f"Modèle {comparison.config.fill_model_version} · OHLC à spread fixe"
        f" · Une position simultanée par variante · {comparison.config.rules_version}."
    )
    risk = costs.risk_limits
    print(
        f"Limites simulées : risque initial {100 * risk.per_trade_fraction:g} % par trade"
        f", perte journalière {100 * risk.daily_loss_fraction:g} %."
    )
    print(
        "Variante | Achat/Vente/Attente | Entrées | Clôtures | Clôtures incertaines"
        " | PnL net réalisé | Drawdown réalisé"
    )
    for result in report.variants:
        metrics = result.metrics
        decisions = Counter(str(item.status) for item in result.decisions)
        directions = getattr(comparison, result.variant.value)
        pnl = drawdown = "—"
        if metrics.trade_count:
            pnl = f"{format_money(metrics.net_pnl, signed=True)} {currency}"
            drawdown = f"{format_money(metrics.max_drawdown)} {currency}"
        print(
            f"{_VARIANT_LABELS[result.variant.value]} | "
            f"{directions.buy}/{directions.sell}/{directions.wait} | "
            f"{decisions['executed']} | {metrics.trade_count} | {metrics.uncertain_trade_count} | "
            f"{pnl} | {drawdown}"
        )
        reasons = Counter(
            reason
            for item in result.decisions
            if str(item.status) != "executed"
            for reason in item.reason_codes
        )
        if reasons:
            summary = ", ".join(
                f"{_DECISION_REASONS.get(key, key)} : {frequency}"
                for key, frequency in sorted(reasons.items())
            )
            print(f"  Motifs : {summary}")


def _print_post_mortem(report: ReplayPostmortem) -> None:
    print("\nPost-mortem de la simulation")
    coverage = report.coverage
    count = len(report.rows)
    divergent = sum(row.changed for row in report.rows)
    print(
        f"{count} décisions · {divergent} avec un écart entre variantes · "
        f"{coverage.calendar_covered_decisions}/{count} avec calendrier couvert "
        f"dont {coverage.calendar_hold_decisions} en temporisation."
    )
    print(
        f"Actualité directionnelle {coverage.news_directional_decisions}/{count} · "
        f"Contradictions {coverage.contradictory_news_decisions} · "
        f"Publications horodatées {coverage.timed_publications} · "
        f"Lacunes de prix {coverage.price_gap_count} "
        f"({coverage.missing_price_intervals} intervalles manquants)."
    )
    if coverage.maximum_publication_delay is not None:
        print(
            "Plus long délai de réception d'une publication "
            f"{_delay_seconds(coverage.maximum_publication_delay)} s."
        )
    for summary in report.variants:
        trades = tuple(
            outcome.trade
            for row in report.rows
            for outcome in row.outcomes
            if outcome.variant == summary.variant and outcome.trade is not None
        )
        fees = sum((trade.opening_fee + trade.closing_fee for trade in trades), Decimal(0))
        reasons = dict(summary.reason_counts)
        overlapping = reasons.get("POSITION_ALREADY_OPEN", 0)
        unobserved_closures = reasons.get("PRIOR_EXIT_NOT_YET_OBSERVED", 0)
        print(
            f"{_VARIANT_LABELS[summary.variant.value]} · "
            f"{overlapping} entrées écartées pour chevauchement · "
            f"{unobserved_closures} pour clôture précédente non reçue · "
            f"commissions des clôtures {format_money(fees)} {report.currency}."
        )

    relevant_rows = tuple(
        row
        for row in report.rows
        if row.changed
        or any(
            item.trade
            or "POSITION_ALREADY_OPEN" in item.reason_codes
            or "PRIOR_EXIT_NOT_YET_OBSERVED" in item.reason_codes
            for item in row.outcomes
        )
    )
    ordered = sorted(relevant_rows, key=lambda row: not any(item.trade for item in row.outcomes))
    chosen = sorted(ordered[:_POST_MORTEM_DETAIL_LIMIT], key=lambda row: row.decision_at_utc)
    print(
        f"Détail affiché pour {len(chosen)}/{len(relevant_rows)} décisions "
        "avec écart, entrée ou chevauchement."
    )
    for row in chosen:
        signal = _SIGNAL_DIRECTION[row.signal_side.value]
        print(
            f"  {row.decision_at_utc.isoformat()} · {signal} · "
            f"bougie source clôturée à {row.candle_closed_at_utc.isoformat()}"
        )
        for outcome in row.outcomes:
            status = _POST_MORTEM_STATUS[outcome.status.value]
            reasons = ", ".join(_DECISION_REASONS.get(code, code) for code in outcome.reason_codes)
            label = _VARIANT_LABELS[outcome.variant.value]
            print(f"    {label} · {status} · {reasons}")
            if outcome.attempted_open_at_utc is not None and outcome.trade is None:
                print(f"      tentative à {outcome.attempted_open_at_utc.isoformat()}")
            trade = outcome.trade
            if trade is not None:
                fees = trade.opening_fee + trade.closing_fee
                exit_label = _EXIT_LABELS[trade.exit_reason.value]
                print(
                    f"      entrée {trade.opened_at_utc.isoformat()} à {trade.entry_price} · "
                    f"attente {_delay_seconds(trade.entry_delay)} s · "
                    f"sortie {trade.closed_at_utc.isoformat()} à {trade.exit_price} "
                    f"({exit_label}) · "
                    f"commissions {format_money(fees)} {report.currency} · "
                    f"net {format_money(trade.net_pnl, signed=True)} {report.currency}"
                )
                if trade.uncertainty_codes:
                    flags = ", ".join(
                        _EXECUTION_UNCERTAINTY.get(code, code) for code in trade.uncertainty_codes
                    )
                    print(f"      {flags}")


def _export_post_mortem(destination: Path, report: ReplayPostmortem, *, synthetic: bool) -> None:
    columns = (
        "dataset_sha256",
        "market",
        "timeframe",
        "price_basis",
        "strategy",
        "rules",
        "synthetic",
        "partition",
        "signal_ref",
        "candle_closed_at_utc",
        "decision_at_utc",
        "signal_side",
        "data_state",
        "signal_reasons",
        "calendar_covered",
        "calendar_timing",
        "news_bias",
        "news_score",
        "variant",
        "status",
        "direction",
        "reasons",
        "attempted_open_at_utc",
        "open_exposure_count",
        "open_risk_amount",
        "opening_cap",
        "open_calendar_timing",
        "open_news_bias",
        "opened_at_utc",
        "closed_at_utc",
        "entry_price",
        "exit_price",
        "opening_fee",
        "closing_fee",
        "net_pnl",
        "entry_delay_seconds",
        "exit_reason",
        "uncertainty",
        "currency",
    )
    common = (
        report.dataset_sha256,
        report.market.value,
        report.timeframe,
        report.price_basis,
        report.strategy_id,
        report.rules_version,
        int(synthetic),
        "test" if report.test_partition is not None else "full",
    )
    with destination.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(columns)
        for row in report.rows:
            signal = (
                sha256(f"{report.dataset_sha256}:{row.signal_id}".encode()).hexdigest(),
                row.candle_closed_at_utc.isoformat(),
                row.decision_at_utc.isoformat(),
                row.signal_side.value,
                row.data_state.value,
                "|".join(row.signal_reason_codes),
                int(row.context.calendar_covered),
                row.context.timing,
                row.context.bias.value,
                row.context.score,
            )
            for outcome in row.outcomes:
                opening = outcome.opening_context
                outcome_values = (
                    outcome.variant.value,
                    outcome.status.value,
                    outcome.direction.value,
                    "|".join(outcome.reason_codes),
                    _iso_utc(outcome.attempted_open_at_utc),
                    outcome.open_exposure_count,
                    outcome.open_risk_amount,
                    outcome.opening_cap,
                    opening.timing if opening is not None else None,
                    opening.bias.value if opening is not None else None,
                )
                trade = outcome.trade
                result = (
                    (
                        trade.opened_at_utc.isoformat(),
                        trade.closed_at_utc.isoformat(),
                        trade.entry_price,
                        trade.exit_price,
                        trade.opening_fee,
                        trade.closing_fee,
                        trade.net_pnl,
                        _delay_seconds(trade.entry_delay),
                        trade.exit_reason.value,
                        "|".join(trade.uncertainty_codes),
                    )
                    if trade is not None
                    else (None,) * 10
                )
                writer.writerow(
                    _safe_csv_cell(value)
                    for value in (*common, *signal, *outcome_values, *result, report.currency)
                )


def _safe_csv_cell(value: str | int | Decimal | None) -> str | int | Decimal | None:
    if isinstance(value, str) and re.match(r"[\s\x00-\x1f\ufeff]*[=+@-]", value):
        return "'" + value
    return value


def _iso_utc(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _delay_seconds(value: timedelta) -> Decimal:
    return Decimal(value // timedelta(microseconds=1)) / 1_000_000


def _run_capacity_example() -> int:
    from trading_ig_assistant.services.replay_capacity_example import run_capacity_example

    results = run_capacity_example()
    assumptions = results[0].assumptions
    currency = results[0].currency
    print("Portefeuille en simulation locale · Données fictives")
    print(
        f"Capital initial {format_money(assumptions.initial_equity)} {currency} · "
        f"Montant {assumptions.cash_per_point} {currency}/point · "
        f"Spread {assumptions.spread_points} pts · "
        f"Glissement {assumptions.slippage_points_per_side} pts/côté · "
        f"Commission {assumptions.fee_per_unit_per_side} {currency}/unité/côté."
    )
    print(
        "Plafond | Pic de positions | Pic de risque engagé | Entrées | Clôtures "
        "| PnL net réalisé | Drawdown réalisé"
    )
    for result in results:
        pnl = drawdown = "—"
        if result.closed_count:
            pnl = f"{format_money(result.net_pnl, signed=True)} {currency}"
            drawdown = f"{format_money(result.max_drawdown)} {currency}"
        print(
            f"{result.position_cap} | {result.peak_open_positions} | "
            f"{format_money(result.peak_open_risk_amount)} {currency} | {result.executed_count} | "
            f"{result.closed_count} | {pnl} | {drawdown}"
        )
        for leg in result.legs:
            market = _CAPACITY_EXAMPLE_MARKET_LABELS[leg.market]
            for trade in leg.trades:
                position = trade.position
                close_time = position.closed_at_utc
                reason = position.exit_reason
                net_pnl = position.realized_pnl
                assert close_time is not None and reason is not None and net_pnl is not None
                print(
                    f"  {market} · entrée à {position.opened_at_utc:%H:%M:%S} UTC · "
                    f"clôture à {close_time:%H:%M:%S} UTC ({_EXIT_LABELS[reason.value]}) · "
                    f"net {format_money(net_pnl, signed=True)} {currency}."
                )
            for outcome in leg.decisions:
                if RiskRejectionReason.GLOBAL_EXPOSURE_LIMIT.value not in outcome.reason_codes:
                    continue
                attempted_at = outcome.attempted_open_at_utc
                assert attempted_at is not None and outcome.open_risk_amount is not None
                print(
                    f"  {market} · plafond global atteint à {attempted_at:%H:%M:%S} UTC · "
                    f"{outcome.open_exposure_count}/{result.position_cap} places occupées · "
                    f"{format_money(outcome.open_risk_amount)} {currency} de risque engagé."
                )
    return 0


class _ReplayInputError(ValueError):
    """Known input error safe to display without local configuration details."""


def _error(message: str) -> int:
    print(f"Replay indisponible. {message}", file=sys.stderr)
    return 1


def _decimal(value: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("Une valeur décimale est requise.") from exc
    if not parsed.is_finite() or abs(parsed.as_tuple().exponent) > 12:
        raise argparse.ArgumentTypeError("Une valeur décimale finie est requise.")
    return parsed


def _currency(value: str) -> str:
    if not re.fullmatch(r"[A-Z]{3}", value):
        raise argparse.ArgumentTypeError("La devise doit comporter trois lettres majuscules.")
    return value


def _utc_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Une date ISO 8601 UTC est requise.") from exc
    if parsed.utcoffset() != timedelta(0):
        raise argparse.ArgumentTypeError("Utilisez une date UTC suffixée par Z ou +00:00.")
    return parsed.astimezone(UTC)
