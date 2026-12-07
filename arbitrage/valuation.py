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


def _has_word(text: str, term: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None


FOR_WORDS = re.compile(r"\b(for|fits|fit for|to fit)\b")
ALWAYS_ACCESSORY = re.compile(r"\b(compatible|replacement|replaces|aftermarket|generic)\b")
# An accessory word right after these is something included with the item, not the item itself.
INCLUDED_PREFIX = re.compile(r"(w/|with|\+|&|and|incl\.?|includes?|including|in|original|oem)$")


def is_accessory(title: str, query: str | None, terms: Iterable[str]) -> bool:
    """True when the listing looks like a part or accessory rather than the item searched for."""
    t = title.lower()
    q = (query or "").lower()
    if ALWAYS_ACCESSORY.search(t) and not ALWAYS_ACCESSORY.search(q):
        return True
    # "Battery for Dyson V10" when searching "dyson": the searched item only shows up after "for".
    qwords = [w for w in re.findall(r"[a-z0-9]+", q) if len(w) > 1]
    m = FOR_WORDS.search(t)
    if m and qwords:
        before, after = t[: m.start()], t[m.end():]
        if not any(_has_word(before, w) for w in qwords) and any(_has_word(after, w) for w in qwords):
            return True
    # The product noun usually comes early ("Apple Watch Band ..."); later mentions are often
    # part of the item ("... Aluminum Case with Sport Band"), so only the first words count.
    head = " ".join(re.findall(r"\S+", t)[:5])
    for term in terms:
        if term in q:
            continue
        for hit in re.finditer(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", head):
            if not INCLUDED_PREFIX.search(head[: hit.start()].rstrip()):
                return True
    return False


# Measurements that describe size or quantity, not which model it is.
_UNIT = re.compile(r"^\d+(\.\d+)?(l|ml|oz|in|inch|ft|lb|lbs|v|w|mah|ah|cm|m|g|kg|pcs|pc|pk|ct|x|qt|gal|"
                   r"cent|k|mph|hz|a|ga|awg|yd|ea)$")
_YEAR = re.compile(r"^(19|20)\d\d$")
_FRACTION = re.compile(r"^\d+([\-/]\d+)*(/\d+)$|^\d+(\.\d+)?$")


def model_tokens(title: str) -> set[str]:
    """Model numbers and SKUs: tokens that mix letters and digits, or long digit SKUs.

    e.g. DM7866-001, gtx1650, 85mm, f/1.4, v10, 408452-400, 75192. Not years, sizes like 1-1/4 or
    10.5, or measurements like 5l and 25.2v.
    """
    toks = re.findall(r"[a-z0-9][a-z0-9\-\./]*[a-z0-9]|[a-z0-9]", title.lower())
    out = set()
    for tok in toks:
        if not any(c.isdigit() for c in tok) or _YEAR.match(tok) or _UNIT.match(tok):
            continue
        has_alpha = any(c.isalpha() for c in tok)
        digits = sum(c.isdigit() for c in tok)
        if has_alpha and len(tok) >= 2:
            out.add(tok)  # gtx1650, 85mm, v10, ml562g75
        elif "-" in tok and digits >= 6 and not _FRACTION.match(tok):
            out.add(tok)  # dm7866-001 style SKUs, 408452-400
        elif tok.isdigit() and len(tok) >= 5:
            out.add(tok)  # 75192 (LEGO set numbers and the like)
    return out


def same_model(candidate_title: str, comp_title: str) -> bool:
    """Comp must contain the candidate's model/SKU tokens (most of them, when there are many)."""
    need = model_tokens(candidate_title)
    if not need:
        return True
    have = model_tokens(comp_title) | set(re.findall(r"[a-z0-9\-\./]+", comp_title.lower()))
    return len(need & have) >= min(len(need), 2)


def is_hyped(title: str, terms: Iterable[str]) -> bool:
    t = title.lower()
    return any(_has_word(t, term) for term in terms)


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
    basis: str = "median"


def market_value(prices: list[float], source: str, discount: float = 1.0,
                 wide_spread: float = 99.0) -> MarketValue | None:
    """Median of the comps; the 25th percentile instead when comps vary more than wide_spread."""
    kept = trimmed_prices(prices)
    if not kept:
        return None
    med = statistics.median(kept)
    if len(kept) >= 4:
        q = statistics.quantiles(kept, n=4)
        spread = (q[2] - q[0]) / med if med else 1.0
    else:
        q, spread = None, 1.0
    value, basis = med, "median"
    if spread > wide_spread and q:
        value, basis = q[0], "low end"
    return MarketValue(value=round(value * discount, 2), comps_used=len(kept), source=source,
                       spread=round(spread, 3), basis=basis)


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
    required_margin: float = 0.0
    risk: str = ""  # why to double-check this one, if anything


def evaluate(item: dict[str, Any], mv: MarketValue, s: Settings) -> Deal:
    buy_cost = total_price(item, default_shipping=s.est_inbound_shipping)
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
