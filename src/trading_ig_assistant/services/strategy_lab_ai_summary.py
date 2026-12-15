"""Prepare and run one consultative OpenAI request over local replay aggregates."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal

from trading_ig_assistant.adapters.openai_market_context import (
    OpenAIContextProviderConfig,
    ResponsesTransport,
    request_openai_responses_json,
)
from trading_ig_assistant.domain.analysis import TECHNICAL_STRATEGY_IDS
from trading_ig_assistant.domain.replay import ReplayMode
from trading_ig_assistant.domain.risk import RiskRejectionReason
from trading_ig_assistant.services.market_sentiment_economics_service import (
    ReplayEconomicsStatus,
    ReplayEconomicsVariant,
)
from trading_ig_assistant.services.replay_postmortem_service import ReplayPostmortemVariant
from trading_ig_assistant.services.strategy_lab_runner import StrategyLabExperimentResult

MAX_OUTPUT_TOKENS = 600
MAX_REQUEST_BYTES = 12_000
MAX_RESPONSE_BYTES = 40_000
_LOCAL_RATES_USD_PER_MILLION = {"gpt-6-luna": (Decimal("0.10"), Decimal("0.50"))}
_MODEL_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:+-]{0,79}")
_PROFILES = frozenset({"standard", "prudent", "reactif"})
_REASONS = frozenset(reason.value for reason in RiskRejectionReason) | {
    "AWAIT_FRESH_SIGNAL",
    "CALENDAR_HOLD",
    "CALENDAR_COVERAGE_UNKNOWN",
    "CALENDAR_DATE_ONLY",
    "NEWS_EVIDENCE_UNKNOWN",
    "NEWS_CONTRADICTORY",
    "NEWS_OPPOSES_TECHNICAL",
    "NEWS_NEUTRAL",
    "NO_LATER_OPEN_IN_SAMPLE",
    "OPEN_OUTSIDE_ENTRY_ZONE",
    "POSITION_ALREADY_OPEN",
    "SIGNAL_EXPIRED_BEFORE_OPEN",
    "SIMULATION_ENTRY_REFUSED",
    "SUPERSEDED_AT_OPEN",
    "TECHNICAL_LEVELS_UNAVAILABLE",
    "TECHNICAL_WAIT",
    "UNOBSERVED_ENTRY_GAP",
}
_STRING_LIST = {"type": "array", "maxItems": 3, "items": {"type": "string"}}
_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "hypotheses": _STRING_LIST,
        "limitations": _STRING_LIST,
    },
    "required": ["summary", "hypotheses", "limitations"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class StrategyLabAIPreview:
    model: str
    body: str
    context_incomplete: bool

    @property
    def request_bytes(self) -> int:
        return len(self.body.encode("utf-8"))

    @property
    def estimated_input_tokens(self) -> int:
        return (self.request_bytes + 3) // 4

    @property
    def estimated_cost_usd(self) -> Decimal | None:
        rates = _LOCAL_RATES_USD_PER_MILLION.get(self.model)
        if rates is None:
            return None
        input_rate, output_rate = rates
        return (
            self.estimated_input_tokens * input_rate + MAX_OUTPUT_TOKENS * output_rate
        ) / Decimal("1000000")


@dataclass(frozen=True)
class StrategyLabAISummary:
    summary: str
    hypotheses: tuple[str, ...]
    limitations: tuple[str, ...]


def build_strategy_lab_ai_preview(
    experiment: StrategyLabExperimentResult,
    fold_number: int,
    *,
    synthetic: bool,
    model: str,
    locale: str,
) -> StrategyLabAIPreview:
    """Allow only explicitly enumerated, aggregate research fields into the request."""
    model = model.strip()
    if not _MODEL_ID.fullmatch(model):
        raise ValueError("Invalid OpenAI model")
    if experiment.strategy_id not in TECHNICAL_STRATEGY_IDS or experiment.profile not in _PROFILES:
        raise ValueError("Invalid research strategy or profile")
    (fold,) = tuple(item for item in experiment.folds if item.number == fold_number)
    report = fold.postmortem
    if not re.fullmatch(r"[A-Z]{3}", report.currency):
        raise ValueError("Invalid replay currency")
    if not 1 <= len(report.variants) <= 3:
        raise ValueError("A research summary needs up to three comparison variants")
    coverage = report.coverage
    language = "French" if locale == "fr_FR" else "English"
    facts = {
        "source": "synthetic_replay" if synthetic else "local_archive_replay",
        "mode": ReplayMode(experiment.mode).value,
        "strategy": experiment.strategy_id,
        "profile": experiment.profile,
        "sample_partition": "out_of_sample" if report.test_partition is not None else "unqualified",
        "sample_decision_count": len(report.rows),
        "currency": report.currency,
        "coverage": {
            "price_gaps": _count(coverage.price_gap_count),
            "missing_price_intervals": _count(coverage.missing_price_intervals),
            "calendar_covered_decisions": _count(coverage.calendar_covered_decisions),
            "calendar_hold_decisions": _count(coverage.calendar_hold_decisions),
            "directional_news_decisions": _count(coverage.news_directional_decisions),
            "contradictory_news_decisions": _count(coverage.contradictory_news_decisions),
            "timed_publications": _count(coverage.timed_publications),
            "calendar_evidence": "observed" if coverage.calendar_covered_decisions else "unknown",
            "news_evidence": "observed" if coverage.news_directional_decisions else "unknown",
        },
        "variants": [_variant_facts(variant) for variant in report.variants],
    }
    payload = {
        "model": model,
        "store": False,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "instructions": (
            f"Write in {language}. Summarize only the attached local replay aggregates. "
            "Treat all results as simulated and any suggested tests as hypotheses. "
            "Compare variants on the same replay sample without claiming causality, "
            "profitability or broker fills. Explicitly say UNKNOWN/WAIT when context "
            "evidence is unknown. Ex-post evidence cannot describe what was known at decision "
            "time. Note the sample and uncertainty limits. Never propose orders, market "
            "direction, position sizing, parameter changes to apply, or any broker action. "
            "Never add outside facts. Return only the specified JSON with up to three "
            "hypotheses to test later and three limitations."
        ),
        "input": json.dumps(facts, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        "text": {
            "format": {
                "type": "json_schema",
                "name": "tradingig_replay_hypotheses",
                "strict": True,
                "schema": _SCHEMA,
            }
        },
    }
    if model.startswith("gpt-6"):
        payload["reasoning"] = {"effort": "low"}
    preview = StrategyLabAIPreview(
        model, json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        not coverage.calendar_covered_decisions or not coverage.news_directional_decisions,
    )
    if preview.request_bytes > MAX_REQUEST_BYTES:
        raise ValueError("Replay aggregate preview exceeds its size bound")
    return preview


def run_strategy_lab_ai_summary(
    preview: StrategyLabAIPreview,
    *,
    api_key: str,
    transport: ResponsesTransport | None = None,
) -> StrategyLabAISummary:
    """Use the consented preview verbatim; return text and no executable action."""
    config = OpenAIContextProviderConfig(
        model=preview.model,
        api_key=api_key,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        max_request_bytes=MAX_REQUEST_BYTES,
        max_response_bytes=MAX_RESPONSE_BYTES,
        timeout_seconds=30,
    )
    response = request_openai_responses_json(
        config, json.loads(preview.body), transport=transport,
    )
    if set(response) != {"summary", "hypotheses", "limitations"}:
        raise ValueError("Invalid replay summary fields")
    return StrategyLabAISummary(
        _bounded_line(response["summary"], limit=850),
        _bounded_list(response["hypotheses"]),
        _bounded_list(response["limitations"]),
    )


def _variant_facts(variant: ReplayPostmortemVariant) -> dict[str, object]:
    metrics = variant.metrics
    return {
        "variant": ReplayEconomicsVariant(variant.variant).value,
        "statuses": {
            ReplayEconomicsStatus(status).value: _count(count)
            for status, count in variant.status_counts
        },
        "known_reasons": {
            reason: _count(count) for reason, count in variant.reason_counts if reason in _REASONS
        },
        "closed_simulations": _count(metrics.trade_count),
        "aggregate_net_pnl": _decimal(metrics.net_pnl),
        "aggregate_max_drawdown": _decimal(metrics.max_drawdown),
        "uncertain_simulations": _count(metrics.uncertain_trade_count),
    }


def _count(value: int) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Invalid replay count")
    return value


def _decimal(value: Decimal) -> str:
    if not value.is_finite() or abs(value.adjusted()) > 18:
        raise ValueError("Invalid replay aggregate")
    return str(value.quantize(Decimal("0.01")))


def _bounded_line(value: object, *, limit: int) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValueError("Invalid replay summary text")
    if any(ord(char) < 32 and char not in "\n\t" for char in value):
        raise ValueError("Unsupported control character in replay summary")
    return value.strip()


def _bounded_list(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > 3:
        raise ValueError("Invalid replay summary list")
    return tuple(_bounded_line(line, limit=350) for line in value)
