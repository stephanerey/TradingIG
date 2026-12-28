"""Persistable authorizations and exposure limits for the trading workspace."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from trading_ig_assistant.domain.analysis import TECHNICAL_STRATEGY_IDS
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

_STRATEGIES = frozenset(strategy.value for strategy in TECHNICAL_STRATEGY_IDS)
_ACCOUNT_KEY = re.compile(r"(?:demo|live):ig-account:[0-9a-f]{16}")
_MONEY = re.compile(r"[0-9]+(?:[.,][0-9]{1,2})?")
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}")
_SPIN_BOX_LIMIT = 2_147_483_647
MARKET_PLANS_CYCLE_TIMEOUT_SECONDS = 180
MARKET_PLANS_WEB_REQUEST_COST = 2


def valid_plan_hours(hours: object) -> bool:
    return (
        isinstance(hours, tuple)
        and all(type(hour) is int and 0 <= hour < 24 for hour in hours)
        and tuple(sorted(set(hours))) == hours
    )


def valid_plan_timeouts(web: object, synthesis: object) -> bool:
    return (
        type(web) is int and web > 0 and type(synthesis) is int and synthesis > 0
        and web + synthesis <= MARKET_PLANS_CYCLE_TIMEOUT_SECONDS
    )


@dataclass(frozen=True)
class PlanCostEstimate:
    """Explicit assumptions, in points per side and product currency per contract."""

    slippage_points_per_side: Decimal
    financing_per_unit: Decimal

    def __post_init__(self) -> None:
        for value in (self.slippage_points_per_side, self.financing_per_unit):
            if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
                raise ValueError("plan estimates must be finite nonnegative amounts")

    @classmethod
    def parse(cls, slippage: object, financing: object) -> PlanCostEstimate:
        values = (slippage, financing)
        if not all(
            isinstance(value, str) and re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", value.strip())
            for value in values
        ):
            raise ValueError("supply both market plan estimates")
        return cls(*(Decimal(str(value).strip().replace(",", ".")) for value in values))


def _plan_estimates(data: object) -> tuple[tuple[CanonicalUnderlyingId, PlanCostEstimate], ...]:
    if not isinstance(data, dict):
        return ()
    estimates = []
    for market in CanonicalUnderlyingId:
        if market.value not in data:
            continue
        values = data[market.value]
        try:
            if not isinstance(values, dict):
                raise ValueError("plan cost settings must be an object")
            estimate = PlanCostEstimate.parse(
                values.get("slippage_points_per_side"), values.get("financing_per_unit"),
            )
        except ValueError:
            logging.getLogger(__name__).warning("Invalid plan estimates for %s", market.value)
            continue
        estimates.append((market, estimate))
    return tuple(estimates)


class TradingMode(StrEnum):
    READ_ONLY = "read_only"
    MANUAL = "manual"
    AUTOMATIC = "automatic"


class ExposureLimitKind(StrEnum):
    POSITIONS = "positions"
    AMOUNT = "amount"


@dataclass(frozen=True)
class AccountTradingPreferences:
    mode: TradingMode = TradingMode.READ_ONLY
    limit_kind: ExposureLimitKind = ExposureLimitKind.POSITIONS
    max_positions: int = 1
    max_amount: Decimal | None = None
    approved_strategies: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.mode, TradingMode) or not isinstance(
            self.limit_kind, ExposureLimitKind
        ):
            raise ValueError("invalid trading preference")
        if type(self.max_positions) is not int or not 1 <= self.max_positions <= _SPIN_BOX_LIMIT:
            raise ValueError("position limit must be a positive integer")
        if self.max_amount is not None and (
            not isinstance(self.max_amount, Decimal)
            or not self.max_amount.is_finite()
            or self.max_amount <= 0
            or self.max_amount.as_tuple().exponent < -2
        ):
            raise ValueError("amount limit must be positive and finite")
        if self.limit_kind is ExposureLimitKind.AMOUNT and self.max_amount is None:
            raise ValueError("nominal amount limit required")
        if (
            not isinstance(self.approved_strategies, tuple)
            or any(
                not isinstance(value, str) or value not in _STRATEGIES
                for value in self.approved_strategies
            )
            or len(set(self.approved_strategies)) != len(self.approved_strategies)
        ):
            raise ValueError("unknown or duplicate automatic trading strategy")
        if self.mode is TradingMode.AUTOMATIC and not self.approved_strategies:
            raise ValueError("automatic trading requires an approved strategy")

    def to_file_dict(self) -> dict[str, object]:
        return {
            "mode": self.mode.value,
            "limit_kind": self.limit_kind.value,
            "max_positions": self.max_positions,
            "max_amount": format(self.max_amount, "f") if self.max_amount is not None else None,
            "approved_strategies": list(self.approved_strategies),
        }

    @classmethod
    def from_mapping(cls, data: object) -> AccountTradingPreferences:
        if not isinstance(data, dict):
            return cls()
        try:
            amount = data.get("max_amount")
            return cls(
                mode=TradingMode(data.get("mode", TradingMode.READ_ONLY)),
                limit_kind=ExposureLimitKind(data.get("limit_kind", ExposureLimitKind.POSITIONS)),
                max_positions=data.get("max_positions", 1),
                max_amount=parse_exposure_amount(amount) if amount is not None else None,
                approved_strategies=tuple(data.get("approved_strategies", ())),
            )
        except (ValueError, TypeError):
            return cls()


@dataclass(frozen=True)
class TradingPreferences:
    accounts: tuple[tuple[str, AccountTradingPreferences], ...] = ()
    public_watch: bool = True
    tavily_enabled: bool = False
    x_enabled: bool = False
    ai_daily_limit: int = 0
    market_plans_enabled: bool = True
    market_plans_automatic: bool = False
    market_plans_model: str = "gpt-6.3-astra"
    market_plans_web_timeout_seconds: int = 110
    market_plans_synthesis_timeout_seconds: int = 60
    plan_estimates: tuple[tuple[CanonicalUnderlyingId, PlanCostEstimate], ...] = ()
    market_plans_priority_hours_utc: tuple[int, ...] = ()
    # Paris hours for discretionary automatic idea generation and V2 entries only.
    session_hours: tuple[tuple[str, int, int], ...] = ()
    idea_families: tuple[str, ...] = ("breakout", "retest", "rebound")

    def next_session(self, market, now):
        from datetime import timedelta
        from zoneinfo import ZoneInfo
        local = now.astimezone(ZoneInfo("Europe/Paris"))
        start, end = self.interval(market)
        if local.weekday() < 5 and start <= local.hour < end:
            return now
        day = local + timedelta(days=int(local.hour >= end))
        while day.weekday() >= 5:
            day += timedelta(days=1)
        return day.replace(hour=start, minute=0, second=0, microsecond=0).astimezone(now.tzinfo)

    def session_open(self, market, now):
        return self.next_session(market, now) == now

    def interval(self, market):
        return next(((a,b) for k,a,b in self.session_hours if k == market), (8,22))

    def __post_init__(self) -> None:
        if type(self.ai_daily_limit) is not int or not 0 <= self.ai_daily_limit <= _SPIN_BOX_LIMIT:
            raise ValueError("OpenAI daily limit must be a nonnegative integer")
        if (len({r[0] for r in self.session_hours}) != len(self.session_hours)
            or any(m not in set(CanonicalUnderlyingId) or type(a) is not int or type(b) is not int
                   or not 8 <= a < b <= 22 for m,a,b in self.session_hours)
            or not self.idea_families
            or not set(self.idea_families) <= {"breakout", "retest", "rebound"}):
            raise ValueError("Invalid intraday hours or plan families")
        if not valid_plan_hours(self.market_plans_priority_hours_utc):
            raise ValueError("use distinct increasing whole hours in UTC")
        if not isinstance(self.market_plans_model, str) or not _MODEL.fullmatch(
            self.market_plans_model
        ):
            raise ValueError("market plans require an OpenAI model name")
        if not valid_plan_timeouts(
            self.market_plans_web_timeout_seconds, self.market_plans_synthesis_timeout_seconds,
        ):
            raise ValueError("market plan timeouts must fit the cycle deadline")
        if len(dict(self.plan_estimates)) != len(self.plan_estimates) or any(
            not isinstance(market, CanonicalUnderlyingId) or not isinstance(costs, PlanCostEstimate)
            for market, costs in self.plan_estimates
        ):
            raise ValueError("invalid or duplicate market estimate")
        for enabled in (
            self.public_watch, self.tavily_enabled, self.x_enabled,
            self.market_plans_enabled, self.market_plans_automatic,
        ):
            if type(enabled) is not bool:
                raise ValueError("source permissions must be boolean")
        for key, value in self.accounts:
            if not isinstance(key, str) or _ACCOUNT_KEY.fullmatch(key) is None:
                raise ValueError("trading preferences require an opaque account scope")
            if not isinstance(value, AccountTradingPreferences):
                raise ValueError("invalid scoped trading preferences")
        if len({key for key, _value in self.accounts}) != len(self.accounts):
            raise ValueError("duplicate account in trading preferences")

    @property
    def plan_priority(self) -> tuple[int, ...] | None:
        """None disables priority. No fixed slots still protects one daily comparison."""
        if (
            self.market_plans_enabled and self.market_plans_automatic
            and self.ai_daily_limit >= MARKET_PLANS_WEB_REQUEST_COST
        ):
            return self.market_plans_priority_hours_utc
        return None

    def account(self, environment: str, account_id: str | None) -> AccountTradingPreferences:
        key = _account_key(environment, account_id)
        return dict(self.accounts).get(key, AccountTradingPreferences())

    def with_account(
        self, environment: str, account_id: str, preferences: AccountTradingPreferences
    ) -> TradingPreferences:
        key = _account_key(environment, account_id)
        if key is None:
            raise ValueError("a confirmed account is required to save trading preferences")
        accounts = dict(self.accounts)
        accounts[key] = preferences
        return replace(self, accounts=tuple(sorted(accounts.items())))

    def to_file_dict(self) -> dict[str, object]:
        return {
            "accounts": {key: value.to_file_dict() for key, value in self.accounts},
            "public_watch": self.public_watch,
            "tavily_enabled": self.tavily_enabled,
            "x_enabled": self.x_enabled,
            "ai_daily_limit": self.ai_daily_limit,
            "market_plans_enabled": self.market_plans_enabled,
            "market_plans_automatic": self.market_plans_automatic,
            "market_plans_priority_hours_utc": list(self.market_plans_priority_hours_utc),
            "session_hours": [list(r) for r in self.session_hours],
            "idea_families": list(self.idea_families),
            "market_plans_model": self.market_plans_model,
            "market_plans_web_timeout_seconds": self.market_plans_web_timeout_seconds,
            "market_plans_synthesis_timeout_seconds": self.market_plans_synthesis_timeout_seconds,
            "plan_estimates": {
                market.value: {
                    "slippage_points_per_side": format(estimate.slippage_points_per_side, "f"),
                    "financing_per_unit": format(estimate.financing_per_unit, "f"),
                }
                for market, estimate in self.plan_estimates
            },
        }

    @classmethod
    def from_mapping(cls, data: object) -> TradingPreferences:
        if not isinstance(data, dict):
            return cls()
        accounts = data.get("accounts")
        daily_limit = data.get("ai_daily_limit")
        model = data.get("market_plans_model")
        raw_hours = data.get("market_plans_priority_hours_utc", [])
        hours = tuple(raw_hours) if isinstance(raw_hours, list) else None
        if not valid_plan_hours(hours):
            logging.getLogger(__name__).warning("Invalid hours, using an unscheduled cycle")
            hours = ()
        web = data.get("market_plans_web_timeout_seconds", cls.market_plans_web_timeout_seconds)
        synthesis = data.get(
            "market_plans_synthesis_timeout_seconds", cls.market_plans_synthesis_timeout_seconds,
        )
        if not valid_plan_timeouts(web, synthesis):
            logging.getLogger(__name__).warning(
                "Invalid market plan timeouts in settings, applying the default timeouts"
            )
            web, synthesis = (
                cls.market_plans_web_timeout_seconds, cls.market_plans_synthesis_timeout_seconds,
            )
        return cls(
            accounts=tuple(
                sorted(
                    (key, AccountTradingPreferences.from_mapping(value))
                    for key, value in accounts.items()
                    if isinstance(key, str) and _ACCOUNT_KEY.fullmatch(key)
                )
            ) if isinstance(accounts, dict) else (),
            public_watch=data.get("public_watch") is not False,
            tavily_enabled=data.get("tavily_enabled") is True,
            x_enabled=data.get("x_enabled") is True,
            market_plans_enabled=data.get("market_plans_enabled") is not False,
            market_plans_automatic=data.get("market_plans_automatic") is True,
            market_plans_priority_hours_utc=hours,
            session_hours=tuple(tuple(r) for r in data.get("session_hours", ())),
            idea_families=tuple(data.get("idea_families", cls.idea_families)),
            market_plans_web_timeout_seconds=web,
            market_plans_synthesis_timeout_seconds=synthesis,
            plan_estimates=_plan_estimates(data.get("plan_estimates")),
            market_plans_model=(
                model if isinstance(model, str) and _MODEL.fullmatch(model)
                else cls.market_plans_model
            ),
            ai_daily_limit=(
                daily_limit
                if type(daily_limit) is int and 0 <= daily_limit <= _SPIN_BOX_LIMIT
                else 0
            ),
        )


def parse_exposure_amount(value: object) -> Decimal:
    if not isinstance(value, str) or _MONEY.fullmatch(value.strip()) is None:
        raise ValueError("the amount requires at most two decimal places")
    amount = Decimal(value.strip().replace(",", "."))
    if amount <= 0:
        raise ValueError("the amount must be positive")
    return amount


def _account_key(environment: str, account_id: str | None) -> str | None:
    if environment not in ("demo", "live") or not account_id or not account_id.strip():
        return None
    return f"{environment}:{opaque_ig_account_ref(account_id)}"
