from arbitrage.config import Settings
from arbitrage.scanner import Scanner
from arbitrage.valuation import comp_query, evaluate, is_excluded, market_value, total_price, trimmed_prices


def S(**kw):
    return Settings(client_id="x", client_secret="y", **kw)


def item(price, ship=0.0, title="Sony WH-1000XM4 Headphones", cond="3000", iid="1", fb="99.5"):
    return {"itemId": iid, "title": title, "price": {"value": str(price)}, "conditionId": cond,
            "shippingOptions": [{"shippingCost": {"value": str(ship)}}],
            "seller": {"username": "s", "feedbackPercentage": fb}, "itemWebUrl": "u"}


def test_total_price_includes_shipping():
    assert total_price(item(50, 7.5)) == 57.5


def test_outliers_trimmed():
    assert 1000 not in trimmed_prices([100, 105, 110, 98, 102, 1000])


def test_market_value_discount():
    mv = market_value([100, 100, 100, 100, 100], "active", discount=0.9)
    assert mv.value == 90 and mv.comps_used == 5


def test_profit_math():
    mv = market_value([200] * 6, "sold")
    d = evaluate(item(80, 0), mv, S())
    fees = 200 * 0.136 + 0.40
    assert d.profit == round(200 - fees - 10 - 80, 2)
    assert d.margin >= 0.30


def test_exclusions_and_query():
    assert is_excluded("iPhone 12 FOR PARTS cracked", S().excluded_terms)
    assert comp_query("NEW Sealed Apple AirPods Pro 2nd Gen FREE SHIPPING") == "apple airpods pro 2nd gen"


class FakeClient:
    insights_available = False

    def __init__(self, listings, comps):
        self.listings, self.comps = listings, comps

    def search_active(self, q=None, category_ids=None, epid=None, filters=None, sort=None, limit=200, offset=0):
        return self.listings if sort == "newlyListed" and offset == 0 else self.comps if sort is None else []

    def search_sold(self, q=None, epid=None, limit=100):
        return None


def test_scanner_flags_only_good_deals():
    comps = [item(p, 0, iid=f"c{i}") for i, p in enumerate([220, 230, 225, 240, 235, 228])]
    listings = [
        item(90, 5, iid="cheap"),                       # deal
        item(200, 0, iid="fair"),                       # no margin
        item(40, 0, iid="parts", title="Sony WH-1000XM4 for parts"),  # excluded
        item(60, 0, iid="badseller", fb="80.0"),        # low feedback
    ]
    deals = Scanner(FakeClient(listings, comps), S()).scan(q="sony")
    assert [d.item_id for d in deals] == ["cheap"]
