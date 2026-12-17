"""Re-rank the 17 December 2026 08:24 Paris Scanner batch from a read-only journal."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from trading_ig_assistant.adapters.official_market_watch import official_market_watch_sources
from trading_ig_assistant.app.config import ScannerScoringConfig, default_paper_database_path
from trading_ig_assistant.app.projections.scanner_assisted_news import qualify_demo_neutral_news
from trading_ig_assistant.app.projections.scanner_context import scanner_watch_evidence
from trading_ig_assistant.domain.analysis import (
    ConsensusStatus,
    DataState,
    ScoreBand,
    ScoreComponentName,
    SignalSide,
    StrategyConsensus,
    StrategySignal,
)
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    EUROSTAT_CALENDAR_REFERENCE,
    EUROSTAT_STANDARD_RELEASE_TIME,
    EUROSTAT_STANDARD_RELEASES,
    EUROSTAT_STANDARD_TIME_TAG,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import _event_from_row
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.product_context_projection_service import (
    build_context_score_component,
)
from trading_ig_assistant.services.scanner_component_service import ScannerComponentService
from trading_ig_assistant.services.setup_scoring_service import build_banded_score_component

_EPIC = "IX.D.CAC.IMF.IP"
_PARIS = ZoneInfo("Europe/Paris")
_FEE = "ig_fr_cash_index_cfd_fee_per_unit_per_side"


def _offline(*args, **kwargs):
    raise AssertionError("Offline replay")


class _WatchJournal:
    """Expose just the same bounded streams as MarketWatchService.load up to decision time."""

    def __init__(self, db, cutoff, correct_hicp):
        self.db = db
        self.cutoff = cutoff
        self.correct_hicp = correct_hicp
        self.adjusted = 0

    def recent_events_for_instrument(self, *, account_ref, instrument_id, event_types, limit):
        kind, = event_types
        rows = self.db.execute(
            "SELECT * FROM journal_events WHERE account_ref=? AND instrument_id=? "
            "AND event_type=? AND timestamp_utc<=? ORDER BY sequence DESC LIMIT ?",
            (account_ref, instrument_id, kind, self.cutoff, limit),
        )
        return tuple(self._normalize(_event_from_row(row)) for row in rows)

    def _normalize(self, event):
        fields = event.payload
        if (
            self.correct_hicp and fields.get("url") == EUROSTAT_CALENDAR_REFERENCE
            and fields.get("verification") == "official"
            and fields.get("title", "").casefold() == "inflation (hicp)"
            and fields["title"].casefold() in EUROSTAT_STANDARD_RELEASES
            and fields.get("scheduled_date") == "2026-12-17" and not fields.get("scheduled_at")
        ):
            scheduled = datetime.combine(
                date.fromisoformat(fields["scheduled_date"]), EUROSTAT_STANDARD_RELEASE_TIME,
                tzinfo=ZoneInfo("Europe/Luxembourg"),
            ).astimezone(UTC)
            self.adjusted += 1
            return replace(event, payload={
                **fields, "scheduled_at": scheduled.isoformat(), "scheduled_date": None,
                "tags": [*fields["tags"], EUROSTAT_STANDARD_TIME_TAG],
            })
        return event


def _signal(row):
    return StrategySignal(
        row["signal_id"], row["strategy_id"], row["strategy_version"], _EPIC,
        SignalSide(row["side"]), datetime.fromisoformat(row["generated_at_utc"]),
        datetime.fromisoformat(row["valid_until_utc"]), DataState(row["data_state"]),
        tuple(row["reason_codes"]), tuple(map(tuple, row["features"])), tuple(row["provenance"]),
        entry_zone=tuple(map(Decimal, row["entry_zone"])) if row["entry_zone"] else None,
        invalidation=Decimal(row["invalidation"]) if row["invalidation"] else None,
        target=Decimal(row["target"]) if row["target"] else None,
        data_quality=Decimal(row["data_quality"]),
    )


def _watch(db, cutoff, corrected):
    now = datetime.fromisoformat(cutoff)
    journal = _WatchJournal(db, cutoff, corrected)
    service = MarketWatchService(
        official_market_watch_sources(fetcher=_offline), journal, now=lambda: now,
    )
    service.load()
    view = service.snapshot(running=True, busy=False, discovery_enabled=False)
    report = next(
        item for item in view.sentiments if item.market is CanonicalUnderlyingId.FRANCE_40
        and item.horizon is SentimentHorizon.INTRADAY
    )
    news = qualify_demo_neutral_news(view, now=now)
    event = report.next_event
    details = {
        "corrections_HICP": journal.adjusted,
        "heure_HICP_Paris": event.scheduled_at_utc.astimezone(_PARIS).isoformat()
        if event and event.title.casefold() == "inflation (hicp)" and event.scheduled_at_utc
        else None,
        "risque_evenement": report.event_risk.value,
        "veille_neutre": news is not None,
        "flux_utilises_pour_la_neutralite": len(news.neutral_sources) if news else 0,
        "derniers_succes_Paris": {
            label: source.last_success_at_utc.astimezone(_PARIS).isoformat()
            for source in view.sources if source.last_success_at_utc
            for key, label in (
                ("eurostat-release-calendar", "Calendrier Eurostat"),
                ("insee-conjoncture-rss", "Insee"),
                ("eurostat-euro-indicators-atom", "Actualités Eurostat"),
            ) if source.source_id == key
        },
    }
    if news is None:
        return details, None
    evidence = scanner_watch_evidence(news.sentiment, now)
    if evidence is None:
        raise ValueError("Unqualified coverage")
    return details, replace(
        evidence, news_score=news.sentiment.score, news_provenance=news.neutral_sources,
        neutral_coverage=bool(news.neutral_sources),
    )


def replay(path: Path) -> dict:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT timestamp_utc, payload_json FROM journal_events "
            "WHERE event_type='technical_analysis_evaluated' AND instrument_id=? "
            "AND timestamp_utc>=? AND timestamp_utc<? ORDER BY sequence",
            (_EPIC, "2026-12-17T07:24:00.000000Z", "2026-12-17T07:25:00.000000Z"),
        ).fetchall()
        cutoff, = {row["timestamp_utc"] for row in rows}
        batch = [json.loads(row["payload_json"]) for row in rows]
        raw, _ = _watch(db, cutoff, False)
        corrected, evidence = _watch(db, cutoff, True)

    signals = tuple(_signal(row["signal"]) for row in batch)
    if (
        len(signals) != 3 or any(row["environment"] != "demo" for row in batch)
        or {s.strategy_id for s in signals} != {"pullback", "trend_follow", "breakout"}
        or evidence is None
    ):
        raise ValueError("Missing or ambiguous replay inputs")
    buys = [row for row in batch if row["signal"]["side"] == "buy"]
    archived = buys[0]["scanner"]
    components = {c["name"]: c for c in archived["components"]}
    unknowns = sorted(key for key, c in components.items() if c["score"] is None)
    if (
        len(buys) != 2 or unknowns != ["context", "market_risk"]
        or any(row["scanner"]["ranking_score"] is not None
               or row["scanner"]["recommendation"] != "no_trade" for row in buys)
        or components["data_quality"]["band"] != "exceptional"
        or any(row["consensus"] != batch[0]["consensus"] for row in batch)
    ):
        raise ValueError("Unexpected archived decision")
    provenance = components["execution_cost"]["provenance"]
    costs = dict(v.split(":", 1) for v in provenance)
    spread = Decimal(costs["product_spread"])
    fee = Decimal(costs[_FEE])
    if fee or costs["execution_price_scale"] != "verified":
        raise ValueError("Unverified costs")
    consensus = StrategyConsensus(
        _EPIC, ConsensusStatus(batch[0]["consensus"]["status"]), signals,
        tuple(batch[0]["consensus"]["reason_codes"]),
    )
    scorer = ScannerComponentService()
    unknown = build_banded_score_component(ScoreComponentName.CONTEXT, ScoreBand.UNKNOWN)
    risk = scorer.market_risk_with_watch(scorer.market_risk_from_macro(None), evidence)
    contexts = {}
    for signal in signals:
        context = scorer.context_from_watch(signal, unknown, risk, evidence)
        if context is not None:
            contexts[signal.signal_id] = build_context_score_component(context)
    defaults = ScannerScoringConfig()
    results = scorer.score_signals(
        consensus, unknown, fresh=True, continuous=True, market_risk_component=risk,
        product_spread=spread, fee_per_unit_per_side=fee, fee_source=_FEE,
        execution_price_scale_verified=True, context_by_signal=contexts,
        component_weights={ScoreComponentName(k): Decimal(c["weight"])
                           for k, c in components.items()},
        candidate_threshold=defaults.candidate_threshold, watch_threshold=defaults.watch_threshold,
    )
    decisions = []
    scores = {}
    for signal, result, row in zip(signals, results, batch, strict=True):
        if signal.side is not SignalSide.BUY:
            continue
        gross = signal.target - signal.entry_zone[1]
        share = (spread / gross * 100).quantize(Decimal("0.01"))
        original = {c["name"]: c for c in row["scanner"]["components"]}
        if (
            f"EXECUTION_COST_PERCENT:{share}" not in result.reason_codes
            or f"EXECUTION_COST_PERCENT:{share}" not in row["scanner"]["reason_codes"]
            or original["execution_cost"]["provenance"] != provenance
            or any(c.score != Decimal(original[c.name.value]["score"])
                   for c in result.components if c.name.value not in unknowns)
        ):
            raise ValueError("Replayed inputs differ")
        scores = {
            c.name.value: {"note": str(c.score), "poids": str(c.weight)}
            for c in result.components
        }
        decisions.append({
            "strategie": signal.strategy_id, "gain_brut_points": f"{gross:.6f}",
            "spread_sur_gain_brut_pct": str(share), "classement": str(result.ranking_score),
            "decision": result.recommendation.value,
        })
    return {
        "cas": "France 40 CFD DEMO, Scanner uniquement",
        "heure_Paris": datetime.fromisoformat(cutoff).astimezone(_PARIS).isoformat(),
        "archive": {
            "achats": len(buys), "classement": None, "decision": "no_trade",
            "manques": unknowns, "spread_points": f"{spread:.2f}", "commission": f"{fee:.2f}",
        },
        "rejeu_date_seule": raw, "rejeu_heure_Eurostat": corrected,
        "seuil_candidat_par_defaut": str(defaults.candidate_threshold),
        "notes_et_poids_rejoues": scores,
        "reclassement": decisions,
        "limites": [
            "Signaux archivés, sans recalcul des indicateurs ni cotation exécutable.",
            "Seuil du code et poids archivés. Les réglages du compte ne sont pas lus.",
            "Reçus antérieurs ou simultanés uniquement. Heure HICP ajoutée en mémoire.",
            "Aucune requête OpenAI, aucune connexion IG, aucun ordre ni ticket.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=default_paper_database_path())
    args = parser.parse_args()
    try:
        print(json.dumps(replay(args.db), ensure_ascii=False, indent=2))
    except (OSError, sqlite3.Error, LookupError, TypeError, ValueError, ArithmeticError) as error:
        parser.exit(1, f"Rejeu indisponible ou incohérent ({type(error).__name__}).\n")
