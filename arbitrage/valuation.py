"""Pure functions: price parsing, comp cleaning, market value, profit and filters."""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from typing import Any, Iterable

from .config import Settings

STOPWORDS = {
    "new", "used", "brand", "sealed", "nib", "nwt", "free", "shipping", "fast", "ship", "the", "a",
    "an", "and", "or", "with", "for", "of", "in", "on", "to", "w", "rare", "great", "condition",
    "excellent", "good", "authentic", "genuine", "oem", "original", "lot", "item", "look", "wow",
    "l@@k", "mint", "vintage", "tested", "working", "works",
}


def money(obj: dict[str, Any] | None) -> float:
    if not obj:
        return 0.0
    try:
        return float(obj.get("value", 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def shipping_cost(item: dict[str, Any]) -> float | None:
    """Cheapest listed shipping cost; None when the listing gives no fixed cost (calculated)."""
    costs = [money(o.get("shippingCost")) for o in item.get("shippingOptions", []) if o.get("shippingCost")]
    return min(costs) if costs else None


def total_price(item: dict[str, Any], default_shipping: float = 0.0) -> float:
    price = money(item.get("price")) or money(item.get("lastSoldPrice"))
    ship = shipping_cost(item)
    return price + (default_shipping if ship is None else ship)


def comp_query(title: str, max_words: int = 7) -> str:
    """Turn a listing title into a short search for comparable items."""
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-\.\/]*", title.lower())
    kept = [w for w in words if w not in STOPWORDS and len(w) > 1]
    return " ".join(kept[:max_words])


def is_excluded(title: str, terms: Iterable[str]) -> bool:
    t = title.lower()
    return any(term in t for term in terms)


def trimmed_prices(prices: list[float]) -> list[float]:
    """Drop IQR outliers so a few junk or luxury listings don't skew the value."""
    prices = sorted(p for p in prices if p > 0)
    if len(prices) < 4:
        return prices
    q = statistics.quantiles(prices, n=4)
    q1, q3 = q[0], q[2]
    iqr = q3 - q1
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    return [p for p in prices if lo <= p <= hi]


@dataclass
class MarketValue:
    value: float
    comps_used: int
    source: str  # "sold" or "active"
    spread: float  # IQR / median; lower means more consistent comps


def market_value(prices: list[float], source: str, discount: float = 1.0) -> MarketValue | None:
    kept = trimmed_prices(prices)
    if not kept:
        return None
    med = statistics.median(kept)
    if len(kept) >= 4:
        q = statistics.quantiles(kept, n=4)
        spread = (q[2] - q[0]) / med if med else 1.0
    else:
        spread = 1.0
    return MarketValue(value=round(med * discount, 2), comps_used=len(kept), source=source, spread=round(spread, 3))


@dataclass
class Deal:
    item_id: str
    title: str
    url: str
    condition: str
    buy_cost: float
    resale_value: float
    fees: float
    outbound_shipping: float
    profit: float
    margin: float  # profit / resale price
    roi: float  # profit / buy cost
    comps_used: int
    comp_source: str
    comp_spread: float
    seller: str
    seller_feedback_pct: float | None


def evaluate(item: dict[str, Any], mv: MarketValue, s: Settings) -> Deal:
    buy_cost = total_price(item)
    resale = mv.value
    fees = resale * s.final_value_fee_rate + s.per_order_fee
    profit = resale - fees - s.outbound_shipping - buy_cost
    seller = item.get("seller", {}) or {}
    fb = seller.get("feedbackPercentage")
    return Deal(
        item_id=item.get("itemId", ""),
        title=item.get("title", ""),
        url=item.get("itemWebUrl", ""),
        condition=item.get("condition", ""),
        buy_cost=round(buy_cost, 2),
        resale_value=round(resale, 2),
        fees=round(fees, 2),
        outbound_shipping=round(s.outbound_shipping, 2),
        profit=round(profit, 2),
        margin=round(profit / resale, 4) if resale else 0.0,
        roi=round(profit / buy_cost, 4) if buy_cost else 0.0,
        comps_used=mv.comps_used,
        comp_source=mv.source,
        comp_spread=mv.spread,
        seller=seller.get("username", ""),
        seller_feedback_pct=float(fb) if fb not in (None, "") else None,
    )


def passes_seller_check(item: dict[str, Any], s: Settings) -> bool:
    fb = (item.get("seller") or {}).get("feedbackPercentage")
    if fb in (None, ""):
        return True
    return float(fb) >= s.min_seller_feedback_pct
