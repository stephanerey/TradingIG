"""Format independent reference, exact CFD and Scanner assessments for the workspace."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from trading_ig_assistant.app.projections.plan_evidence import contract_gaps, scanner_geometry
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM
from trading_ig_assistant.domain.market_plans import ContractTerms


def number(value: Decimal | None, english: bool = False, digits: int = 2) -> str:
    if value is None:
        return "—"
    text = format(value, f".{digits}f")
    return text if english else text.replace(".", ",")


def clock(at: datetime | None) -> str:
    return at.astimezone().strftime("%d/%m %H:%M:%S") if at else "—"


def scanner_text(row: ScannerMarketRowVM | None, now: datetime, english: bool) -> str:
    if row is None:
        return ""
    def t(fr, en):
        return en if english else fr

    head = t("Scanner M1 · évalué le ", "M1 Scanner · evaluated ") + clock(row.evaluated_at_utc)
    head += t(" · cours ", " · quote ") + clock(row.quote_provenance.observed_at_utc)
    g = scanner_geometry(row)
    if g is None:
        return head + t(" · sans niveau directionnel", " · no directional levels")
    def fmt(value):
        return number(value, english, 6)

    stale = t(" · expiré", " · expired") if now >= g.valid_until else ""
    side = t("Vente", "Sell") if g.side == "sell" else t("Achat", "Buy")
    status = t("Classement", "Score") + " " + number(row.ranking_score, english)
    if g.after_spread is not None and g.after_spread <= 0 or (
        g.after_fees is not None and g.after_fees <= 0
    ):
        status += t(" · cible non rentable", " · nonpositive target")
    entry, exit_side = ("ASK", "BID") if g.side == "buy" else ("BID", "ASK")
    return "\n".join((
        head + stale + " · ATR M1 " + fmt(g.atr),
        f"{side} · {status} · " + "signal " + clock(g.generated_at),
        t("Borne prudente BID ", "Conservative BID level ") + fmt(g.entry)
        + f" · stop {fmt(g.stop)} · " + t("cible ", "target ") + fmt(g.target),
        t("Entrée ", "Entry ") + f"{entry} {fmt(g.entry_price)}"
        + f" · stop {exit_side} {fmt(g.stop_exit)}"
        + t(" · limite ", " · limit ") + f"{exit_side} {fmt(g.target_exit)}",
        t("Brut ", "Gross ") + fmt(g.gross)
        + t(" · spread constant ", " · constant spread ") + number(g.spread, english)
        + t(" · commission A/R ", " · round-trip fees ") + number(g.fees, english),
        t("Après spread ", "After spread ") + fmt(g.after_spread)
        + t(" · après commission ", " · after fees ") + fmt(g.after_fees)
        + t(" points, hors glissement, change et financement",
            " points before slippage, FX and funding"),
    ))


def charges_text(terms: ContractTerms, english: bool) -> str:
    """Break down the same native amounts as the assessment. Never infer zero."""
    size = terms.minimum_size
    point = terms.point_value
    commission = terms.commission_per_unit_per_side
    slip = terms.slippage_points_per_side
    fee = 2 * commission * size if size is not None and commission is not None else None
    impact = 2 * slip * point * size if (
        size is not None and slip is not None and point is not None
    ) else None
    return (
        f"{terms.currency or '—'} · commission A/R {number(fee, english)}"
        + (" · slippage " if english else " · glissement ") + number(impact, english)
        + (" · funding " if english else " · financement ") + number(terms.financing_cost, english)
    )


def qualification_text(terms: ContractTerms, english: bool) -> str:
    gaps = contract_gaps(terms)
    missing = {
        "CFD_UNVERIFIED": ("conditions du CFD", "CFD terms"),
        "FX_NATIVE_UNVERIFIED": (
            "devise native non établie, change non certifiable",
            "unverified native currency, FX cannot be certified",
        ),
        "CURRENCY_CONVERSION_UNKNOWN": ("conversion non vérifiée", "unverified conversion"),
        "CFD_POINT_VALUE_MISSING": ("valeur du point", "point value"),
        "MINIMUM_SIZE_UNKNOWN": ("taille minimale", "minimum size"),
        "CFD_COMMISSION_UNVERIFIED": ("commission", "commission"),
        "SLIPPAGE_UNKNOWN": ("glissement", "slippage"),
        "FINANCING_UNKNOWN": ("financement", "funding"),
    }
    text = " · ".join(filter(None, (terms.instrument_type, terms.expiry, terms.currency)))
    if terms.expiry and terms.expiry not in ("-", "DFB"):
        text += (" · dated contract, cash tariff excluded" if english else
                 " · contrat à échéance, tarif au comptant exclu")
    if terms.instrument_type == "CURRENCIES" and not terms.verified_cfd:
        text += (" · commodity tariff excluded" if english else
                 " · tarif matières premières exclu")
    if terms.conversion_currency and terms.currency != terms.conversion_currency:
        if terms.eur_usd is not None:
            fx = terms.eur_usd
            text += (
                f" · EUR/USD {number(fx.bid, english, 5)} / {number(fx.ask, english, 5)}"
                f" · {clock(fx.observed_at_utc)}"
            )
        elif terms.verified_cfd:
            text += (" · waiting for a verified exchange rate" if english else
                     " · en attente d’un taux de change vérifié")
    if gaps:
        msg = "Missing or unverified · " if english else "Manquant ou non vérifié · "
        items = []
        for key in gaps:
            if key.startswith("NATIVE_"):
                items.append("native terms" if english else "conditions en devise native")
            elif key.startswith("ACCOUNT_"):
                items.append("account terms" if english else "conditions en devise du compte")
            else:
                items.append(missing.get(key, (key, key))[english])
        text += "\n" + msg + ", ".join(items)
        if terms.verified_cfd and "SLIPPAGE_UNKNOWN" in gaps:
            text += (
                "\nSimulation settings · Plans · estimated costs for CFD simulation" if english
                else "\nParamètres · Plans · coûts estimés pour la simulation CFD"
            )
    return text.strip()
