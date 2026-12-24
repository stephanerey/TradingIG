"""Aide à la saisie séparée des hypothèses financières signées du bureau."""

from decimal import ROUND_CEILING, Decimal

from trading_ig_assistant.domain.market_navigation import resolve_ig_display_reference

REFERENCES = ("day_start", "week_start", "peak")


def matches(cfg, day, expiry):
    # Pre-correctif, only perpetual instruments can be unambiguously matched.
    return bool(expiry and cfg.get("day") == day and cfg.get("expiry", "-") == expiry)


def contract_of(row):
    contract = row.cfd_terms if row and row.exact_identity else None
    if (
        contract
        and row.expiry
        and row.epic == contract.epic
        and row.expiry == contract.expiry
        and contract.unit == "CONTRACTS"
    ):
        return contract
    return None


def margin_floor(row, price, fx):
    rate = getattr(row, "cfd_margin_percent", None)
    if rate and price and fx:
        nominal = price * row.cfd_terms.point_value * fx
        return (nominal * rate / 100).quantize(Decimal("0.01"), rounding=ROUND_CEILING)
    return None


def floors(row, cfg, ask, fx):
    """Les règles publiées ne peuvent jamais diminuer les provisions confirmées."""
    updated = cfg.copy()
    for key, floor in (
        ("min_stop", getattr(row, "cfd_min_distance", None)),
        ("min_limit", getattr(row, "cfd_min_distance", None)),
        ("margin_per_unit", margin_floor(row, ask, fx)),
    ):
        if floor and key in cfg:
            updated[key] = max(floor, cfg[key])
    return updated


def guidance(row, config, ask=None, fx=None):
    """Aucune valeur ici ne constitue une autorisation, même si elle est préremplie."""
    c = contract_of(row)
    if not c:
        return {}, {}
    sources, values = {}, {}

    def add(key, value, source):
        if value is not None:
            sources[key] = source
            values[key] = value

    add("size_step", c.size_step, "Pas de quantité publié par IG")
    for key in ("min_stop", "min_limit"):
        add(key, getattr(row, "cfd_min_distance", None), "Minimum publié par IG en points")
    if c.currency == "EUR":
        fx = Decimal(1)
        add("conversion", Decimal(0), "Même devise pour le contrat et le compte EUR")
    add(
        "margin_per_unit",
        margin_floor(row, ask, fx),
        "Estimation au cours ASK et au taux IG le plus élevé, au centime supérieur",
    )
    ref = resolve_ig_display_reference(row.epic, getattr(config, "product_market_bindings", ()))
    estimates = dict(getattr(config.trading_preferences, "plan_estimates", ()))
    if ref and ref.verified and (plan := estimates.get(ref.market)):
        add(
            "slippage",
            2 * plan.slippage_points_per_side,
            "Préférence du marché pour un côté, multipliée par deux",
        )
        if c.currency == "EUR":
            add("financing", plan.financing_per_unit, "Préférence du marché en euros par contrat")
    if c.currency == "EUR":
        costs = getattr(config, "scanner_execution_costs", None)
        fee = getattr(costs, "cash_or_dfb_fee_per_unit_per_side", None)
        # The old scanner also preselects 0 as an indicative fee. It is not proof.
        if fee is not None and fee > 0:
            for key in ("commission_open", "commission_close"):
                add(key, fee, "Préférence CFD du Scanner, à vérifier pour ce contrat")
    return values, sources
