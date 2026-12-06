"""Thin client for the eBay Browse and Marketplace Insights APIs (application token)."""
from __future__ import annotations

import base64
import time
from typing import Any

import requests

from .config import Settings

BASE_SCOPE = "https://api.ebay.com/oauth/api_scope"
INSIGHTS_SCOPE = "https://api.ebay.com/oauth/api_scope/buy.marketplace.insights"


class QuotaExceeded(Exception):
    """eBay answered 429: the app's daily call limit is used up (or calls are coming too fast)."""


class EbayClient:
    def __init__(self, settings: Settings, session: requests.Session | None = None):
        self.s = settings
        self.http = session or requests.Session()
        self._tokens: dict[str, tuple[str, float]] = {}
        self.insights_available: bool | None = None  # unknown until first try
        self.calls = 0  # API calls made this run (Browse quota is 5,000/day by default)

    # ---- auth -------------------------------------------------------------
    def _token(self, scope: str) -> str:
        cached = self._tokens.get(scope)
        if cached and cached[1] > time.time() + 60:
            return cached[0]
        creds = base64.b64encode(f"{self.s.client_id}:{self.s.client_secret}".encode()).decode()
        resp = self.http.post(
            f"{self.s.api_base}/identity/v1/oauth2/token",
            headers={"Authorization": f"Basic {creds}", "Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials", "scope": scope},
            timeout=30,
        )
        resp.raise_for_status()
        body = resp.json()
        self._tokens[scope] = (body["access_token"], time.time() + int(body.get("expires_in", 7200)))
        return body["access_token"]

    def _get(self, path: str, params: dict[str, Any], scope: str = BASE_SCOPE) -> requests.Response:
        headers = {
            "Authorization": f"Bearer {self._token(scope)}",
            "X-EBAY-C-MARKETPLACE-ID": self.s.marketplace,
        }
        if self.s.buyer_zip:
            # Lets eBay return calculated shipping costs to your address.
            headers["X-EBAY-C-ENDUSERCTX"] = f"contextualLocation=country%3DUS%2Czip%3D{self.s.buyer_zip}"
        throttled = 0
        for attempt in range(4):
            self.calls += 1
            resp = self.http.get(f"{self.s.api_base}{path}", headers=headers, params=params, timeout=30)
            if resp.status_code == 429:
                # One short retry in case it was a burst; a second 429 means the quota is gone.
                throttled += 1
                if throttled >= 2:
                    raise QuotaExceeded("eBay says too many requests (daily call limit reached)")
                time.sleep(3)
                continue
            if resp.status_code >= 500:
                time.sleep(2 ** attempt)
                continue
            return resp
        return resp

    # ---- Browse API -------------------------------------------------------
    def search_active(
        self,
        q: str | None = None,
        category_ids: str | None = None,
        epid: str | None = None,
        filters: list[str] | None = None,
        sort: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": min(limit, 200), "offset": offset}
        if q:
            params["q"] = q
        if category_ids:
            params["category_ids"] = category_ids
        if epid:
            params["epid"] = epid
        if filters:
            params["filter"] = ",".join(filters)
        if sort:
            params["sort"] = sort
        resp = self._get("/buy/browse/v1/item_summary/search", params)
        resp.raise_for_status()
        return resp.json().get("itemSummaries", [])

    # ---- Marketplace Insights (sold items; limited-release access) ---------
    def search_sold(self, q: str | None = None, epid: str | None = None, limit: int = 100) -> list[dict[str, Any]] | None:
        """Return sold items, or None when these keys lack Marketplace Insights access."""
        if self.insights_available is False:
            return None
        params: dict[str, Any] = {"limit": min(limit, 200)}
        if q:
            params["q"] = q
        if epid:
            params["epid"] = epid
        try:
            resp = self._get("/buy/marketplace_insights/v1_beta/item_sales/search", params, scope=INSIGHTS_SCOPE)
        except requests.HTTPError:
            # Token request for the insights scope is refused when access isn't granted.
            self.insights_available = False
            return None
        if resp.status_code in (401, 403, 404):
            self.insights_available = False
            return None
        resp.raise_for_status()
        self.insights_available = True
        return resp.json().get("itemSales", [])

    # ---- Analytics API: how many calls are left today ---------------------
    def browse_calls_remaining(self) -> tuple[int, str] | None:
        """(remaining, reset time) for the Browse API's daily quota, or None if unavailable."""
        try:
            resp = self._get("/developer/analytics/v1_beta/rate_limit/",
                             {"api_context": "buy", "api_name": "browse"})
            if resp.status_code != 200:
                return None
            best: tuple[int, str] | None = None
            for api in resp.json().get("rateLimits", []):
                for res in api.get("resources", []):
                    for rate in res.get("rates", []):
                        if "remaining" in rate and (best is None or rate["remaining"] < best[0]):
                            best = (int(rate["remaining"]), rate.get("reset", ""))
            return best
        except (requests.RequestException, ValueError, QuotaExceeded):
            return None
        finally:
            self.calls -= 1  # the Analytics call doesn't count against the Browse quota

    # ---- Taxonomy API -----------------------------------------------------
    def category_tree(self) -> dict[str, Any]:
        resp = self._get("/commerce/taxonomy/v1/get_default_category_tree_id",
                         {"marketplace_id": self.s.marketplace})
        resp.raise_for_status()
        tree_id = resp.json()["categoryTreeId"]
        resp = self._get(f"/commerce/taxonomy/v1/category_tree/{tree_id}", {})
        resp.raise_for_status()
        return resp.json()
