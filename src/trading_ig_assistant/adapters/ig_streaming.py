"""Lightstreamer-backed IG streaming adapter."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from trading_ig_assistant.adapters.ig_rest import IGSession
from trading_ig_assistant.domain.market_data import AccountMetricsUpdate, ChartCandleUpdate, Quote
from trading_ig_assistant.domain.streaming import (
    ACCOUNT_METRICS_SPEC,
    CHART_CANDLE_SPEC,
    MARKET_QUOTE_SPEC,
    POSITION_UPDATES_SPEC,
    PRICE_QUOTE_SPEC,
    StreamState,
    StreamSubscriptionSpec,
)

try:  # pragma: no cover - exercised in runtime, not in unit tests
    from lightstreamer.client import (
        ClientListener,
        LightstreamerClient,
        Subscription,
        SubscriptionListener,
    )
except ImportError:  # pragma: no cover - keep import errors explicit at runtime
    ClientListener = object  # type: ignore[assignment]
    LightstreamerClient = None  # type: ignore[assignment]
    Subscription = None  # type: ignore[assignment]
    SubscriptionListener = object  # type: ignore[assignment]

LOGGER = logging.getLogger(__name__)


class StreamingEventSink(Protocol):
    def on_stream_status(self, status: str) -> None:
        """Receive Lightstreamer connection status."""

    def on_quote(self, quote: Quote) -> None:
        """Receive a normalized market quote."""

    def on_chart(self, chart_update: ChartCandleUpdate) -> None:
        """Receive a normalized chart candle update."""

    def on_account_metrics(self, update: AccountMetricsUpdate) -> None:
        """Receive partial read-only account metrics."""

    def on_positions_changed(self) -> None:
        """Invalidate the current broker ledger without exposing a trade payload."""

    def on_stream_error(self, message: str) -> None:
        """Receive a stream error message."""


@dataclass
class IGStreamingAdapter:
    session: IGSession
    account_id: str
    adapter_set: str | None = "DEFAULT"
    event_sink: StreamingEventSink | None = None
    client_factory: Callable[[str, str | None], Any] | None = None
    _client: Any = field(default=None, init=False, repr=False)
    _price_subscription: Any = field(default=None, init=False, repr=False)
    _individual_price_subscriptions: list[Any] = field(
        default_factory=list,
        init=False,
        repr=False,
    )
    _account_subscription: Any = field(default=None, init=False, repr=False)
    _positions_subscription: Any = field(default=None, init=False, repr=False)
    _reference_probe_subscription: Any = field(default=None, init=False, repr=False)
    _chart_subscription: Any = field(default=None, init=False, repr=False)
    _individual_chart_subscriptions: list[Any] = field(
        default_factory=list,
        init=False,
        repr=False,
    )
    _current_epic: str | None = field(default=None, init=False, repr=False)
    _current_chart_epics: tuple[str, ...] = field(default_factory=tuple, init=False, repr=False)
    _current_price_epics: tuple[str, ...] = field(default_factory=tuple, init=False, repr=False)
    _quote_spec: StreamSubscriptionSpec = field(
        default=PRICE_QUOTE_SPEC,
        init=False,
        repr=False,
    )
    _chart_spec: StreamSubscriptionSpec = field(
        default=CHART_CANDLE_SPEC,
        init=False,
        repr=False,
    )
    _chart_scale: str = field(default="1MINUTE", init=False, repr=False)
    _state: StreamState = field(default=StreamState.DISCONNECTED, init=False, repr=False)

    @property
    def provider_id(self) -> str:
        return "ig"

    def start(self) -> None:
        if self._client is not None:
            return
        if not self.session.lightstreamer_endpoint:
            raise RuntimeError("IG session does not expose a Lightstreamer endpoint.")
        client_factory = self.client_factory or self._default_client_factory
        self._client = client_factory(self.session.lightstreamer_endpoint, self.adapter_set)
        self._client.addListener(_ClientListener(self))
        self._client.connectionDetails.setUser(self.account_id)
        self._client.connectionDetails.setPassword(
            f"CST-{self.session.cst}|XST-{self.session.security_token}"
        )
        LOGGER.debug(
            "IG streaming connect start account=%s endpoint=%s",
            self._mask_account_id(self.account_id),
            self.session.lightstreamer_endpoint,
        )
        self._set_state(StreamState.CONNECTING)
        self._client.connect()

    def stop(self) -> None:
        if self._client is None:
            return
        LOGGER.debug(
            "IG streaming stop account=%s epic=%s",
            self._mask_account_id(self.account_id),
            self._current_epic or "<none>",
        )
        positions, self._positions_subscription = self._positions_subscription, None
        if positions is not None:
            try:
                self._client.unsubscribe(positions)
            except Exception:
                LOGGER.warning("IG position notifications could not be detached")
        try:
            if self._price_subscription is not None:
                self._client.unsubscribe(self._price_subscription)
            for subscription in self._individual_price_subscriptions:
                self._client.unsubscribe(subscription)
            if self._account_subscription is not None:
                self._client.unsubscribe(self._account_subscription)
            if self._reference_probe_subscription is not None:
                self._client.unsubscribe(self._reference_probe_subscription)
            if self._chart_subscription is not None:
                self._client.unsubscribe(self._chart_subscription)
            for subscription in self._individual_chart_subscriptions:
                self._client.unsubscribe(subscription)
        finally:
            self._price_subscription = None
            self._individual_price_subscriptions = []
            self._account_subscription = None
            self._reference_probe_subscription = None
            self._chart_subscription = None
            self._individual_chart_subscriptions = []
            self._current_epic = None
            self._current_chart_epics = ()
            self._current_price_epics = ()
            try:
                self._client.disconnect()
            finally:
                self._client = None
                self._set_state(StreamState.DISCONNECTED)

    def subscribe_market(self, epic: str) -> None:
        self.subscribe_markets([epic], spec=PRICE_QUOTE_SPEC)

    def subscribe_account(
        self,
        *,
        spec: StreamSubscriptionSpec = ACCOUNT_METRICS_SPEC,
    ) -> None:
        """Subscribe once to read-only metrics for the authenticated account."""
        if self._client is None:
            self.start()
        if self._client is None or self._account_subscription is not None:
            return
        item = spec.render_item(epic="", account_id=self.account_id)
        LOGGER.debug(
            "IG streaming subscribe account account=%s spec=%s",
            self._mask_account_id(self.account_id),
            spec.name,
        )
        subscription = Subscription(spec.mode, [item], list(spec.fields))
        if spec.data_adapter:
            subscription.setDataAdapter(spec.data_adapter)
        subscription.addListener(_AccountSubscriptionListener(self, spec))
        self._account_subscription = subscription
        self._client.subscribe(subscription)

    def subscribe_positions(self) -> None:
        """Listen for position changes on this connection only. Never request old events."""
        if self._client is None or self._positions_subscription is not None:
            return
        if not self.account_id or self.account_id != self.session.current_account_id:
            return
        spec = POSITION_UPDATES_SPEC
        item = spec.render_item(epic="", account_id=self.account_id)
        subscription = Subscription(spec.mode, [item], list(spec.fields))
        subscription.setRequestedSnapshot("no")
        subscription.addListener(_PositionsListener(self, subscription, item))
        self._positions_subscription = subscription
        try:
            self._client.subscribe(subscription)
        except Exception:
            self._positions_subscription = None
            raise

    def subscribe_quote(
        self,
        epic: str,
        *,
        spec: StreamSubscriptionSpec = PRICE_QUOTE_SPEC,
    ) -> None:
        self.subscribe_markets([epic], spec=spec)

    def subscribe_markets(
        self,
        epics: list[str],
        *,
        spec: StreamSubscriptionSpec = PRICE_QUOTE_SPEC,
    ) -> None:
        if self._client is None:
            self.start()
        if self._client is None:
            return
        normalized_epics = tuple(dict.fromkeys(epic for epic in epics if epic))
        if not normalized_epics:
            return
        if (
            self._current_price_epics == normalized_epics
            and self._price_subscription is not None
            and self._quote_spec == spec
        ):
            return
        if self._price_subscription is not None:
            self._client.unsubscribe(self._price_subscription)
            self._price_subscription = None
        for subscription in self._individual_price_subscriptions:
            self._client.unsubscribe(subscription)
        self._individual_price_subscriptions = []
        self._set_state(StreamState.SUBSCRIBING)
        item_names = build_stream_items(
            spec,
            epics=normalized_epics,
            account_id=self.account_id,
        )
        LOGGER.debug(
            "IG streaming subscribe quote account=%s spec=%s count=%s items=%s",
            self._mask_account_id(self.account_id),
            spec.name,
            len(item_names),
            [
                spec.render_item(epic=epic, account_id=self._mask_account_id(self.account_id))
                for epic in normalized_epics
            ],
        )
        subscription = Subscription(spec.mode, item_names, list(spec.fields))
        if spec.data_adapter:
            subscription.setDataAdapter(spec.data_adapter)
        subscription.addListener(_SubscriptionListener(self, spec))
        self._price_subscription = subscription
        self._current_price_epics = normalized_epics
        self._quote_spec = spec
        self._client.subscribe(subscription)

    def subscribe_markets_individually(
        self,
        epics: list[str],
        *,
        spec: StreamSubscriptionSpec = PRICE_QUOTE_SPEC,
    ) -> None:
        """Isolate one invalid PRICE item after IG rejects a grouped subscription."""
        if self._client is None:
            self.start()
        if self._client is None:
            return
        normalized_epics = tuple(dict.fromkeys(epic for epic in epics if epic))
        if not normalized_epics:
            return
        if (
            self._current_price_epics == normalized_epics
            and len(self._individual_price_subscriptions) == len(normalized_epics)
            and self._quote_spec == spec
        ):
            return
        if self._price_subscription is not None:
            self._client.unsubscribe(self._price_subscription)
            self._price_subscription = None
        for subscription in self._individual_price_subscriptions:
            self._client.unsubscribe(subscription)
        self._individual_price_subscriptions = []
        self._set_state(StreamState.SUBSCRIBING)
        LOGGER.debug(
            "IG streaming subscribe quotes individually account=%s spec=%s count=%s",
            self._mask_account_id(self.account_id),
            spec.name,
            len(normalized_epics),
        )
        for epic in normalized_epics:
            item_name = spec.render_item(epic=epic, account_id=self.account_id)
            subscription = Subscription(spec.mode, [item_name], list(spec.fields))
            if spec.data_adapter:
                subscription.setDataAdapter(spec.data_adapter)
            subscription.addListener(_IndividualPriceSubscriptionListener(self, spec, epic))
            self._individual_price_subscriptions.append(subscription)
            self._client.subscribe(subscription)
        self._current_price_epics = normalized_epics
        self._quote_spec = spec

    def subscribe_chart(
        self,
        epic: str,
        scale: str = "1MINUTE",
        *,
        spec: StreamSubscriptionSpec = CHART_CANDLE_SPEC,
    ) -> None:
        self.subscribe_charts([epic], scale, spec=spec)

    def probe_reference_quote(self, epic: str) -> None:
        """Try one separate reference subscription without replacing product quotes."""
        if self._client is None or self._reference_probe_subscription is not None:
            return
        item = MARKET_QUOTE_SPEC.render_item(epic=epic, account_id=self.account_id)
        subscription = Subscription(MARKET_QUOTE_SPEC.mode, [item], list(MARKET_QUOTE_SPEC.fields))
        if MARKET_QUOTE_SPEC.data_adapter:
            subscription.setDataAdapter(MARKET_QUOTE_SPEC.data_adapter)
        subscription.addListener(_ReferenceQuoteProbeListener(self, epic))
        self._reference_probe_subscription = subscription
        self._client.subscribe(subscription)

    def subscribe_charts(
        self,
        epics: list[str],
        scale: str = "1MINUTE",
        *,
        spec: StreamSubscriptionSpec = CHART_CANDLE_SPEC,
    ) -> None:
        if self._client is None:
            self.start()
        if self._client is None:
            return
        normalized_epics = tuple(dict.fromkeys(epic for epic in epics if epic))
        if not normalized_epics:
            return
        if (
            self._current_chart_epics == normalized_epics
            and self._chart_subscription is not None
            and self._chart_scale == scale
            and self._chart_spec == spec
        ):
            return
        if self._chart_subscription is not None:
            self._client.unsubscribe(self._chart_subscription)
            self._chart_subscription = None
        for subscription in self._individual_chart_subscriptions:
            self._client.unsubscribe(subscription)
        self._individual_chart_subscriptions = []
        self._set_state(StreamState.SUBSCRIBING)
        item_names = [
            spec.render_item(epic=epic, account_id=self.account_id, scale=scale)
            for epic in normalized_epics
        ]
        LOGGER.debug(
            "IG streaming subscribe chart account=%s epics=%s scale=%s items=%s",
            self._mask_account_id(self.account_id),
            normalized_epics,
            scale,
            item_names,
        )
        chart_subscription = Subscription(spec.mode, item_names, list(spec.fields))
        chart_subscription.addListener(
            _ChartSubscriptionListener(self, spec, normalized_epics, scale)
        )
        self._chart_subscription = chart_subscription
        self._current_epic = normalized_epics[0]
        self._current_chart_epics = normalized_epics
        self._chart_scale = scale
        self._chart_spec = spec
        self._client.subscribe(chart_subscription)

    def subscribe_charts_individually(
        self,
        epics: list[str],
        scale: str = "1MINUTE",
        *,
        spec: StreamSubscriptionSpec = CHART_CANDLE_SPEC,
    ) -> None:
        """Isolate per-market entitlement failures after a grouped CHART rejection."""
        if self._client is None:
            self.start()
        if self._client is None:
            return
        normalized_epics = tuple(dict.fromkeys(epic for epic in epics if epic))
        if not normalized_epics:
            return
        if (
            self._current_chart_epics == normalized_epics
            and len(self._individual_chart_subscriptions) == len(normalized_epics)
            and self._chart_scale == scale
            and self._chart_spec == spec
        ):
            return
        if self._chart_subscription is not None:
            self._client.unsubscribe(self._chart_subscription)
            self._chart_subscription = None
        for subscription in self._individual_chart_subscriptions:
            self._client.unsubscribe(subscription)
        self._individual_chart_subscriptions = []
        self._set_state(StreamState.SUBSCRIBING)
        LOGGER.debug(
            "IG streaming subscribe charts individually account=%s epics=%s scale=%s",
            self._mask_account_id(self.account_id),
            normalized_epics,
            scale,
        )
        for epic in normalized_epics:
            item_name = spec.render_item(epic=epic, account_id=self.account_id, scale=scale)
            subscription = Subscription(spec.mode, [item_name], list(spec.fields))
            subscription.addListener(_ChartSubscriptionListener(self, spec, (epic,), scale))
            self._individual_chart_subscriptions.append(subscription)
            self._client.subscribe(subscription)
        self._current_epic = normalized_epics[0]
        self._current_chart_epics = normalized_epics
        self._chart_scale = scale
        self._chart_spec = spec

    def _handle_status(self, status: str) -> None:
        LOGGER.debug(
            "IG streaming status account=%s status=%s epic=%s",
            self._mask_account_id(self.account_id),
            status,
            self._current_epic or "<none>",
        )
        upper = status.upper()
        if upper.startswith("CONNECTED"):
            self._state = StreamState.CONNECTED
        elif upper.startswith("DISCONNECTED"):
            self._state = StreamState.DISCONNECTED
        elif upper.startswith("STALLED"):
            self._state = StreamState.STALE
        elif upper.startswith("CONNECTING"):
            self._state = StreamState.CONNECTING
        elif upper.startswith("RECONNECTING"):
            self._state = StreamState.RECONNECTING
        self._emit_status(status)

    def _handle_server_error(self, code: int, message: str) -> None:
        error_message = f"Lightstreamer server error {code}: {message}"
        LOGGER.debug(
            "IG streaming server error account=%s error=%s",
            self._mask_account_id(self.account_id),
            error_message,
        )
        self._state = StreamState.FAILED
        self._emit_error(error_message)

    def _handle_subscription_error(self, code: int, message: str, epic: str) -> None:
        error_message = f"Subscription error for {epic}: {code} {message}"
        LOGGER.debug(
            "IG streaming subscription error account=%s epic=%s error=%s",
            self._mask_account_id(self.account_id),
            epic,
            error_message,
        )
        self._state = StreamState.FAILED
        self._emit_error(error_message)

    def _handle_quote_update(self, quote: Quote) -> None:
        LOGGER.debug(
            "IG streaming quote account=%s epic=%s bid=%s offer=%s change=%s pct=%s state=%s",
            self._mask_account_id(self.account_id),
            quote.epic,
            quote.bid,
            quote.offer,
            quote.net_change,
            quote.percent_change,
            quote.market_state,
        )
        self._state = StreamState.LIVE
        self._emit_quote(quote)

    def _handle_chart_update(self, chart_update: ChartCandleUpdate) -> None:
        LOGGER.debug(
            "IG streaming chart account=%s epic=%s interval=%s open=%s high=%s low=%s "
            "close=%s end=%s",
            self._mask_account_id(self.account_id),
            chart_update.epic,
            chart_update.interval,
            chart_update.open,
            chart_update.high,
            chart_update.low,
            chart_update.close,
            chart_update.end_of_candle,
        )
        self._state = StreamState.LIVE
        if self.event_sink is not None:
            self.event_sink.on_chart(chart_update)

    def _handle_account_update(self, update: AccountMetricsUpdate) -> None:
        if update.account_id != self.account_id:
            self._emit_error("Lightstreamer account update has an unexpected item identity")
            return
        LOGGER.debug(
            "IG streaming account update account=%s equity=%s available=%s pnl=%s",
            self._mask_account_id(self.account_id),
            update.equity,
            update.available_to_deal,
            update.profit_loss,
        )
        self._state = StreamState.LIVE
        if self.event_sink is not None:
            self.event_sink.on_account_metrics(update)

    @property
    def state(self) -> StreamState:
        return self._state

    def _set_state(self, state: StreamState) -> None:
        self._state = state
        self._emit_status(state.value)

    def _emit_status(self, status: str) -> None:
        if self.event_sink is not None:
            self.event_sink.on_stream_status(status)

    def _emit_quote(self, quote: Quote) -> None:
        if self.event_sink is not None:
            self.event_sink.on_quote(quote)

    def _emit_error(self, message: str) -> None:
        if self.event_sink is not None:
            self.event_sink.on_stream_error(message)

    @staticmethod
    def _default_client_factory(server_address: str, adapter_set: str | None) -> Any:
        if LightstreamerClient is None:
            raise RuntimeError(
                "lightstreamer-client-lib is not installed. Install the optional streaming "
                "dependency to enable live market data."
            )
        return LightstreamerClient(server_address, adapter_set)

    @staticmethod
    def _mask_account_id(account_id: str) -> str:
        if len(account_id) <= 4:
            return "****"
        return f"{account_id[:2]}...{account_id[-2:]}"


class _ClientListener(ClientListener):
    def __init__(self, adapter: IGStreamingAdapter) -> None:
        self._adapter = adapter

    def onStatusChange(self, status: str) -> None:  # noqa: N802
        self._adapter._handle_status(status)

    def onServerError(self, code: int, message: str) -> None:  # noqa: N802
        self._adapter._handle_server_error(code, message)


class _SubscriptionListener(SubscriptionListener):
    def __init__(self, adapter: IGStreamingAdapter, spec: StreamSubscriptionSpec) -> None:
        self._adapter = adapter
        self._spec = spec

    def onSubscription(self) -> None:  # noqa: N802
        self._adapter._state = StreamState.SUBSCRIBED_WAITING_FIRST_TICK
        self._adapter._handle_status(f"SUBSCRIBED:{self._spec.name}")

    def onUnsubscription(self) -> None:  # noqa: N802
        self._adapter._handle_status(f"UNSUBSCRIBED:{self._spec.name}")

    def onSubscriptionError(self, code: int, message: str) -> None:  # noqa: N802
        self._adapter._handle_subscription_error(code, message, self._spec.name)

    def onItemUpdate(self, update_info: Any) -> None:  # noqa: N802
        self._adapter._handle_quote_update(_quote_from_update(update_info))


class _IndividualPriceSubscriptionListener(_SubscriptionListener):
    def __init__(
        self,
        adapter: IGStreamingAdapter,
        spec: StreamSubscriptionSpec,
        epic: str,
    ) -> None:
        super().__init__(adapter, spec)
        self._epic = epic

    def onSubscriptionError(self, code: int, message: str) -> None:  # noqa: N802
        self._adapter._handle_subscription_error(
            code,
            message,
            f"{self._spec.name}:{self._epic}",
        )


class _AccountSubscriptionListener(SubscriptionListener):
    def __init__(self, adapter: IGStreamingAdapter, spec: StreamSubscriptionSpec) -> None:
        self._adapter = adapter
        self._spec = spec

    def onSubscription(self) -> None:  # noqa: N802
        self._adapter._handle_status(f"SUBSCRIBED:{self._spec.name}")

    def onUnsubscription(self) -> None:  # noqa: N802
        self._adapter._handle_status(f"UNSUBSCRIBED:{self._spec.name}")

    def onSubscriptionError(self, code: int, message: str) -> None:  # noqa: N802
        self._adapter._handle_subscription_error(code, message, self._spec.name)

    def onItemUpdate(self, update_info: Any) -> None:  # noqa: N802
        update = _account_metrics_from_update(update_info)
        if not update.account_id:
            self._adapter._emit_error("Lightstreamer account update has no item identity")
            return
        self._adapter._handle_account_update(update)


class _PositionsListener(SubscriptionListener):
    """Treat OPU solely as a refresh hint. No deal data leaves the listener."""

    def __init__(self, adapter: IGStreamingAdapter, subscription: Any, item: str) -> None:
        self._adapter = adapter
        self._subscription = subscription
        self._item = item

    def onSubscriptionError(self, code: int, message: str) -> None:  # noqa: N802
        # The provider message may include an account or deal identifier.
        LOGGER.warning("IG position notifications unavailable, using periodic refresh")

    def onItemUpdate(self, update_info: Any) -> None:  # noqa: N802
        adapter = self._adapter
        if (adapter._positions_subscription is not self._subscription
                or adapter.account_id != adapter.session.current_account_id):
            return
        try:
            if update_info.getItemName() != self._item or update_info.isSnapshot():
                return
            raw = update_info.getValue("OPU")
            if not isinstance(raw, str):
                return
            event = json.loads(raw)
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            return
        if not isinstance(event, dict):
            return
        deal_id = event.get("dealId")
        if (
            not isinstance(deal_id, str) or not deal_id.strip()
            or event.get("status") not in ("OPEN", "UPDATED", "DELETED")
            or ("dealStatus" in event and event["dealStatus"] != "ACCEPTED")
            or ("accountId" in event and event["accountId"] != adapter.account_id)
        ):
            return
        if adapter.event_sink is not None:
            adapter.event_sink.on_positions_changed()


class _ReferenceQuoteProbeListener(SubscriptionListener):
    """Report probe evidence without feeding the chart or scanner."""

    def __init__(self, adapter: IGStreamingAdapter, epic: str) -> None:
        self._adapter = adapter
        self._epic = epic
        self._received = False

    def onSubscription(self) -> None:  # noqa: N802
        LOGGER.debug("Reference MARKET probe subscribed epic=%s", self._epic)

    def onSubscriptionError(self, code: int, message: str) -> None:  # noqa: N802
        LOGGER.debug(
            "Reference MARKET probe rejected epic=%s code=%s message=%s", self._epic, code, message
        )

    def onItemUpdate(self, update_info: Any) -> None:  # noqa: N802
        quote = _quote_from_update(update_info)
        if (
            not self._received
            and quote.epic == self._epic
            and (quote.bid is not None or quote.offer is not None)
        ):
            self._received = True
            LOGGER.debug("Reference MARKET probe received epic=%s", self._epic)


class _ChartSubscriptionListener(SubscriptionListener):
    def __init__(
        self,
        adapter: IGStreamingAdapter,
        spec: StreamSubscriptionSpec,
        epics: tuple[str, ...],
        interval: str,
    ) -> None:
        self._adapter = adapter
        self._spec = spec
        self._epics = epics
        self._interval = interval

    @property
    def _status_scope(self) -> str:
        return self._epics[0] if len(self._epics) == 1 else f"{len(self._epics)}-markets"

    def onSubscription(self) -> None:  # noqa: N802
        self._adapter._state = StreamState.SUBSCRIBED_WAITING_FIRST_TICK
        self._adapter._handle_status(
            f"SUBSCRIBED:{self._spec.name}:{self._status_scope}:{self._interval}"
        )

    def onUnsubscription(self) -> None:  # noqa: N802
        self._adapter._handle_status(
            f"UNSUBSCRIBED:{self._spec.name}:{self._status_scope}:{self._interval}"
        )

    def onSubscriptionError(self, code: int, message: str) -> None:  # noqa: N802
        self._adapter._handle_subscription_error(
            code,
            message,
            f"CHART:{self._status_scope}:{self._interval}",
        )

    def onItemUpdate(self, update_info: Any) -> None:  # noqa: N802
        epic, interval = _chart_identity_from_update(update_info)
        if not epic and len(self._epics) == 1:
            epic = self._epics[0]
        if not interval:
            interval = self._interval
        if epic not in self._epics:
            self._adapter._emit_error("Lightstreamer chart update has an unexpected item identity")
            return
        self._adapter._handle_chart_update(_chart_update_from_update(update_info, epic, interval))


def _quote_from_update(update_info: Any) -> Quote:
    fields = {}
    try:
        fields = dict(update_info.getFields())
    except Exception:  # pragma: no cover - defensive only
        fields = {}
    epic = _epic_from_update(update_info)

    bid = _optional_float(_first_value(update_info, ["BID", "BIDPRICE1", "BIDPRICE"]))
    offer = _optional_float(_first_value(update_info, ["OFFER", "ASKPRICE1", "ASK"]))
    net_change = _optional_float(
        _first_value(update_info, ["CHANGE", "DAY_NET_CHG_MID", "NET_CHG", "NET_CHANGE"])
    )
    percent_change = _optional_float(
        _first_value(
            update_info,
            ["CHANGE_PCT", "DAY_PERC_CHG_MID", "NET_CHG_PCT", "PERCENT_CHANGE"],
        )
    )
    market_state = _first_string(update_info, ["MARKET_STATE"])
    timestamp_ms = _optional_int(_first_value(update_info, ["TIMESTAMP", "UTM", "UPDATE_TIME"]))
    return Quote(
        epic=epic,
        bid=bid,
        offer=offer,
        net_change=net_change,
        percent_change=percent_change,
        market_state=market_state,
        timestamp_ms=timestamp_ms,
        snapshot=bool(getattr(update_info, "isSnapshot", lambda: False)()),
        raw=fields,
    )


def _account_metrics_from_update(update_info: Any) -> AccountMetricsUpdate:
    fields = {}
    try:
        fields = dict(update_info.getFields())
    except Exception:  # pragma: no cover - defensive only
        fields = {}
    return AccountMetricsUpdate(
        account_id=_account_id_from_update(update_info),
        funds=_optional_float(_first_value(update_info, ["FUNDS"])),
        available_cash=_optional_float(_first_value(update_info, ["AVAILABLE_CASH"])),
        available_to_deal=_optional_float(_first_value(update_info, ["AVAILABLE_TO_DEAL"])),
        profit_loss=_optional_float(_first_value(update_info, ["PNL"])),
        deposit=_optional_float(_first_value(update_info, ["DEPOSIT"])),
        equity=_optional_float(_first_value(update_info, ["EQUITY"])),
        margin=_optional_float(_first_value(update_info, ["MARGIN"])),
        equity_used=_optional_float(_first_value(update_info, ["EQUITY_USED"])),
        snapshot=bool(getattr(update_info, "isSnapshot", lambda: False)()),
        raw=fields,
    )


def _epic_from_update(update_info: Any) -> str:
    try:
        item_name = update_info.getItemName()
    except Exception:
        item_name = None
    if not item_name:
        return ""
    parts = str(item_name).split(":")
    if parts and parts[0] == "MARKET" and len(parts) >= 2:
        return ":".join(parts[1:])
    if parts and parts[0] == "PRICE" and len(parts) >= 3:
        return ":".join(parts[2:])
    if parts and parts[0] == "CHART" and len(parts) >= 2:
        return parts[1]
    return str(item_name)


def _account_id_from_update(update_info: Any) -> str:
    try:
        item_name = update_info.getItemName()
    except Exception:
        item_name = None
    if not item_name:
        return ""
    prefix, separator, account_id = str(item_name).partition(":")
    if prefix == "ACCOUNT" and separator:
        return account_id
    return ""


def _chart_identity_from_update(update_info: Any) -> tuple[str, str]:
    try:
        item_name = update_info.getItemName()
    except Exception:
        item_name = None
    if not item_name:
        return "", ""
    parts = str(item_name).split(":")
    if len(parts) == 3 and parts[0] == "CHART":
        return parts[1], parts[2]
    return "", ""


def _chart_update_from_update(update_info: Any, epic: str, interval: str) -> ChartCandleUpdate:
    fields = {}
    try:
        fields = dict(update_info.getFields())
    except Exception:  # pragma: no cover - defensive only
        fields = {}
    return ChartCandleUpdate(
        epic=epic,
        interval=interval,
        timestamp_ms=_optional_int(_first_value(update_info, ["UTM"])),
        open=_optional_float(
            _first_value(
                update_info,
                ["BID_OPEN", "OFR_OPEN", "LTP_OPEN", "DAY_OPEN_MID"],
            )
        ),
        high=_optional_float(
            _first_value(update_info, ["BID_HIGH", "OFR_HIGH", "LTP_HIGH", "DAY_HIGH"])
        ),
        low=_optional_float(
            _first_value(update_info, ["BID_LOW", "OFR_LOW", "LTP_LOW", "DAY_LOW"])
        ),
        close=_optional_float(_first_value(update_info, ["BID_CLOSE", "OFR_CLOSE", "LTP_CLOSE"])),
        volume=_optional_float(_first_value(update_info, ["LTV", "TTV"])),
        tick_count=_optional_int(_first_value(update_info, ["CONS_TICK_COUNT"])),
        end_of_candle=str(_first_value(update_info, ["CONS_END"])) == "1",
        snapshot=bool(getattr(update_info, "isSnapshot", lambda: False)()),
        raw=fields,
    )


def _first_value(update_info: Any, field_names: list[str]) -> Any:
    for field_name in field_names:
        try:
            value = update_info.getValue(field_name)
        except Exception:
            continue
        if value not in (None, ""):
            return value
    return None


def _first_string(update_info: Any, field_names: list[str]) -> str | None:
    value = _first_value(update_info, field_names)
    if value is None:
        return None
    return str(value)


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None


def build_stream_items(
    spec: StreamSubscriptionSpec,
    *,
    epics: tuple[str, ...] | list[str],
    account_id: str | None = None,
    scale: str | None = None,
) -> list[str]:
    return [
        spec.render_item(epic=epic, account_id=account_id, scale=scale) for epic in epics if epic
    ]
