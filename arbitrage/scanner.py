"""Scan searches for listings priced well below their comps."""
from __future__ import annotations

import logging
import re
from typing import Any, Iterator

from .config import Settings
from .ebay import EbayClient, QuotaExceeded
from .valuation import (
    Deal, MarketValue, comp_query, evaluate, is_accessory, is_excluded, is_hyped, market_value,
    model_tokens, passes_seller_check, same_model, shipping_cost, total_price,
)

log = logging.getLogger(__name__)


class Scanner:
    def __init__(self, client: EbayClient, settings: Settings):
        self.c = client
        self.s = settings
        self._cache: dict[tuple[str, str], MarketValue | None] = {}
        self.skipped: dict[str, int] = {}
        self.budget: int | None = None  # stop once the client has made this many API calls
        self.last_listings: list[dict[str, Any]] = []
        self.quota_hit = False  # set when eBay's daily limit is reached; the run should stop
        self.spelling_fix: tuple[str, str] | None = None  # (typo, correct) while scanning a misspelling

    def out_of_budget(self) -> bool:
        return self.quota_hit or (self.budget is not None and self.c.calls >= self.budget)

    def _skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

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

    def _comp_ok(self, item: dict[str, Any], comp: dict[str, Any], query: str | None) -> bool:
        title = comp.get("title", "")
        return (comp.get("itemId") != item.get("itemId")
                and not is_excluded(title, self.s.excluded_terms)
                and not is_accessory(title, query, self.s.accessory_terms)
                and same_model(item.get("title", ""), title))

    def value_of(self, item: dict[str, Any], query: str | None = None) -> MarketValue | None:
        epid = item.get("epid")
        title = item.get("title", "")
        cq = comp_query(title)
        # Put model numbers first so the comp search finds the same model, not the whole family.
        models = sorted(model_tokens(title))
        if models:
            # Model numbers plus a few leading words (usually the brand): specific but not so
            # long that eBay's all-words match finds nothing.
            cq = " ".join(models[:2] + [w for w in cq.split() if w not in models][:3])[:100]
        else:
            cq = comp_query(title, 5)
        if self.spelling_fix:
            typo, correct = self.spelling_fix
            cq = re.sub(rf"\b{re.escape(typo)}\b", correct, cq)
        cond = item.get("conditionId", "")
        key = (epid or cq, cond)
        if key in self._cache:
            return self._cache[key]

        mv: MarketValue | None = None
        sold = self.c.search_sold(q=None if epid else cq, epid=epid)
        if sold:
            same = [x for x in sold if self._comp_ok(item, x, query)]
            same_cond = [x for x in same if not cond or x.get("conditionId") == cond]
            same = same_cond if len(same_cond) >= self.s.min_comps else same
            prices = [total_price(x) for x in same]
            if len(prices) >= self.s.min_comps:
                mv = market_value(prices, "sold", wide_spread=self.s.max_comp_spread)

        if mv is None:
            filters = ["buyingOptions:{FIXED_PRICE}", "priceCurrency:USD"]
            if cond:
                filters.append(f"conditionIds:{{{cond}}}")
            # Same leaf category keeps comps to the same kind of thing.
            cat = (item.get("leafCategoryIds") or [None])[0]
            comps = self.c.search_active(q=None if epid else cq, epid=epid, category_ids=cat,
                                         filters=filters, limit=100)
            prices = [total_price(x) for x in comps if self._comp_ok(item, x, query)]
            broad = " ".join(models[:2]) if models else comp_query(title, 3)
            if len(prices) < self.s.min_comps and not epid and broad and broad != cq:
                # Too specific: eBay needs every word to match. Retry with just the model
                # number (or the first few words); same_model still guards the matches.
                comps = self.c.search_active(q=broad, category_ids=cat, filters=filters, limit=100)
                prices = [total_price(x) for x in comps if self._comp_ok(item, x, query)]
            if len(prices) >= self.s.min_comps:
                mv = market_value(prices, "active", discount=self.s.active_comp_discount,
                                  wide_spread=self.s.max_comp_spread)

        self._cache[key] = mv
        return mv

    def check_risk(self, item: dict[str, Any], deal: Deal) -> str | None:
        """Return a reason to drop the deal, or set deal.risk for ones worth a closer look."""
        ratio = deal.buy_cost / deal.resale_value if deal.resale_value else 1
        if is_hyped(deal.title, self.s.hyped_terms):
            score = (item.get("seller") or {}).get("feedbackScore")
            if ratio < self.s.hyped_min_price_ratio:
                return "likely fake (hyped brand far below market)"
            country = (item.get("itemLocation") or {}).get("country", "")
            if country in self.s.hyped_risky_countries:
                return "likely fake (hyped brand shipped from overseas)"
            if score is not None and int(score) < self.s.hyped_min_seller_feedback_score:
                return "likely fake (hyped brand, new seller)"
            deal.risk = "hyped brand: check authenticity"
        if ratio < 0.25:
            return "likely mismatch (under 25% of value)"
        if deal.comps_used < self.s.thin_comps:
            deal.risk = (deal.risk + "; " if deal.risk else "") + f"only {deal.comps_used} comps"
        return None

    def scan(self, *args, **kwargs) -> list[Deal]:
        """Scan one search or category; on eBay's quota limit, return the deals found so far."""
        self._partial: list[Deal] = []
        try:
            return self._scan(*args, **kwargs)
        except QuotaExceeded:
            self.quota_hit = True
            return sorted(self._partial, key=lambda d: d.profit, reverse=True)

    def _scan(self, q: str | None = None, category_ids: str | None = None, min_price: float = 10,
             max_price: float = 500, pages: int = 1) -> list[Deal]:
        deals: list[Deal] = self._partial
        seen = 0
        self.last_listings = []
        for item in self.candidates(q, category_ids, min_price, max_price, pages):
            if self.out_of_budget():
                break
            seen += 1
            self.last_listings.append(item)
            title = item.get("title", "")
            if is_excluded(title, self.s.excluded_terms):
                self._skip("excluded wording"); continue
            if is_accessory(title, q, self.s.accessory_terms):
                self._skip("part or accessory"); continue
            if not passes_seller_check(item, self.s):
                self._skip("low seller feedback"); continue
            mv = self.value_of(item, q)
            if mv is None:
                self._skip("too few matching comps"); continue
            if mv.spread > self.s.wide_comp_limit:
                self._skip("comps too inconsistent"); continue
            deal = evaluate(item, mv, self.s)
            notes = []
            if shipping_cost(item) is None:
                notes.append(f"shipping estimated at ${self.s.est_inbound_shipping:.0f}")
            if mv.basis == "low end":
                notes.append("prices vary, valued at low end")
            deal.required_margin = self.s.min_margin + (
                self.s.thin_comps_extra_margin if mv.comps_used < self.s.thin_comps else 0)
            if deal.margin < deal.required_margin:
                continue
            reason = self.check_risk(item, deal)
            if reason:
                self._skip(reason); log.info("SKIP %s: %s", reason, title); continue
            deal.risk = "; ".join([r for r in [deal.risk] + notes if r])
            deals.append(deal)
            log.info("DEAL %.0f%% %s", deal.margin * 100, title)
        log.info("checked %d listings, %d deals", seen, len(deals))
        return sorted(deals, key=lambda d: d.profit, reverse=True)
