"""Scan searches for listings priced well below their comps."""
from __future__ import annotations

import logging
from typing import Any, Iterator

from .config import Settings
from .ebay import EbayClient
from .valuation import (
    Deal, MarketValue, comp_query, evaluate, is_excluded, market_value,
    passes_seller_check, shipping_cost, total_price,
)

log = logging.getLogger(__name__)


class Scanner:
    def __init__(self, client: EbayClient, settings: Settings):
        self.c = client
        self.s = settings
        self._cache: dict[tuple[str, str], MarketValue | None] = {}

    def candidates(self, q: str | None, category_ids: str | None, min_price: float, max_price: float,
                   pages: int) -> Iterator[dict[str, Any]]:
        filters = [
            "buyingOptions:{FIXED_PRICE}",
            f"price:[{min_price:g}..{max_price:g}]",
            "priceCurrency:USD",
            "deliveryCountry:US",
        ]
        for page in range(pages):
            items = self.c.search_active(q=q, category_ids=category_ids, filters=filters,
                                         sort="newlyListed", limit=200, offset=page * 200)
            yield from items
            if len(items) < 200:
                break

    def value_of(self, item: dict[str, Any]) -> MarketValue | None:
        epid = item.get("epid")
        query = comp_query(item.get("title", ""))
        cond = item.get("conditionId", "")
        key = (epid or query, cond)
        if key in self._cache:
            return self._cache[key]

        mv: MarketValue | None = None
        sold = self.c.search_sold(q=None if epid else query, epid=epid)
        if sold:
            same = [x for x in sold if not cond or x.get("conditionId") == cond] or sold
            prices = [total_price(x) for x in same]
            if len(prices) >= self.s.min_comps:
                mv = market_value(prices, "sold")

        if mv is None:
            filters = ["buyingOptions:{FIXED_PRICE}", "priceCurrency:USD"]
            if cond:
                filters.append(f"conditionIds:{{{cond}}}")
            comps = self.c.search_active(q=None if epid else query, epid=epid, filters=filters, limit=100)
            comps = [x for x in comps
                     if x.get("itemId") != item.get("itemId")
                     and not is_excluded(x.get("title", ""), self.s.excluded_terms)]
            prices = [total_price(x) for x in comps]
            if len(prices) >= self.s.min_comps:
                mv = market_value(prices, "active", discount=self.s.active_comp_discount)

        self._cache[key] = mv
        return mv

    def scan(self, q: str | None = None, category_ids: str | None = None, min_price: float = 10,
             max_price: float = 500, pages: int = 1, max_spread: float = 0.6) -> list[Deal]:
        deals: list[Deal] = []
        seen = 0
        for item in self.candidates(q, category_ids, min_price, max_price, pages):
            seen += 1
            title = item.get("title", "")
            if is_excluded(title, self.s.excluded_terms) or not passes_seller_check(item, self.s):
                continue
            if shipping_cost(item) is None:
                continue  # calculated shipping: true cost unknown
            mv = self.value_of(item)
            if mv is None or mv.spread > max_spread:
                continue
            deal = evaluate(item, mv, self.s)
            if deal.margin >= self.s.min_margin:
                deals.append(deal)
                log.info("DEAL %.0f%% %s", deal.margin * 100, title)
        log.info("checked %d listings, %d deals", seen, len(deals))
        return sorted(deals, key=lambda d: d.profit, reverse=True)


def is_suspicious(deal: Deal) -> bool:
    """A buy price under 25% of value is more often a wrong match than a steal."""
    return deal.buy_cost < 0.25 * deal.resale_value
