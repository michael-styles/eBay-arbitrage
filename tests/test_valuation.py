from arbitrage.config import Settings
from arbitrage.scanner import Scanner
from arbitrage.valuation import comp_query, evaluate, is_excluded, market_value, total_price, trimmed_prices


def S(**kw):
    return Settings(client_id="x", client_secret="y", **kw)


def item(price, ship=0.0, title="Sony WH-1000XM4 Headphones", cond="3000", iid="1", fb="99.5", score=500):
    return {"itemId": iid, "title": title, "price": {"value": str(price)}, "conditionId": cond,
            "shippingOptions": [{"shippingCost": {"value": str(ship)}}],
            "seller": {"username": "s", "feedbackPercentage": fb, "feedbackScore": score}, "itemWebUrl": "u"}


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
    comps = [item(p, 0, iid=f"c{i}") for i, p in enumerate([220, 230, 225, 240, 235, 228] * 3)]
    listings = [
        item(90, 5, iid="cheap"),                       # deal
        item(200, 0, iid="fair"),                       # no margin
        item(40, 0, iid="parts", title="Sony WH-1000XM4 for parts"),  # excluded
        item(60, 0, iid="badseller", fb="80.0"),        # low feedback
    ]
    deals = Scanner(FakeClient(listings, comps), S()).scan(q="sony")
    assert [d.item_id for d in deals] == ["cheap"]


def run(listings, comps, q="x", **settings):
    return [d.item_id for d in Scanner(FakeClient(listings, comps), S(**settings)).scan(q=q)]


def test_accessories_dropped_and_comps_model_matched():
    from arbitrage.valuation import is_accessory
    terms = S().accessory_terms
    assert is_accessory("2Pin For GTX1650 1650S VENTUS XS Graphics Card Cooling Fan 75mm", "graphics card", terms)
    assert is_accessory("NEW Battery for Dyson Cyclone V10 SV12 25.2V 5000mAh", "dyson", terms)
    assert not is_accessory("Sigma 85mm f/1.4 EX DG HSM Lens for Canon EF", "canon lens", terms)
    assert not is_accessory("Apple Watch Series 9 45mm Aluminum Case with Sport Band", "apple watch", terms)
    # Searching for the accessory itself is allowed.
    assert not is_accessory("Milwaukee M18 Battery 5.0Ah", "milwaukee battery", terms)


def test_comps_of_other_models_ignored():
    # Only 3 comps share the WH-1000XM4 model; the XM5 ones must not count.
    comps = [item(p, iid=f"a{i}") for i, p in enumerate([220, 225, 230])]
    comps += [item(350, iid=f"b{i}", title="Sony WH-1000XM5 Headphones") for i in range(10)]
    assert run([item(90, 5, iid="cheap")], comps) == []


def test_thin_comps_need_extra_margin():
    comps = [item(200, iid=f"c{i}") for i in range(10)]  # 10 comps: needs 40%
    # margin = (200 - 27.6 - 10 - 95) / 200 = 33.7%: enough normally, not with thin comps
    assert run([item(95, iid="m")], comps) == []
    assert run([item(70, iid="m")], comps) == ["m"]


def test_hyped_items_far_below_market_dropped():
    t = "Travis Scott x Air Jordan 1 Low OG SP Black Phantom DM7866-001"
    comps = [item(p, title=t, iid=f"c{i}") for i, p in enumerate([1000, 1050, 1100, 1080] * 5)]
    assert run([item(239, title=t, iid="fake")], comps, q="jordan sneakers") == []
    # At 20% target margin a $400 buy (about 42% of the $954 value) is still too cheap to trust...
    assert run([item(400, title=t, iid="fake")], comps, q="jordan sneakers", min_margin=0.2) == []
    # ...but $560 (59%) passes, unless the seller is brand new.
    assert run([item(560, title=t, iid="ok")], comps, q="jordan sneakers", min_margin=0.2) == ["ok"]
    assert run([item(560, title=t, iid="new", score=3)], comps, q="jordan sneakers", min_margin=0.2) == []


def test_calculated_shipping_is_estimated_not_skipped():
    comps = [item(p, iid=f"c{i}") for i, p in enumerate([220, 230, 225, 240, 235, 228] * 3)]
    listing = item(60, iid="calc")
    listing["shippingOptions"] = [{"shippingCostType": "CALCULATED"}]
    deals = Scanner(FakeClient([listing], comps), S()).scan(q="sony")
    assert [d.item_id for d in deals] == ["calc"]
    assert deals[0].buy_cost == 60 + 15 and "shipping estimated" in deals[0].risk


def test_figures_from_overseas_dropped():
    t = "Figma 624 Elden Ring White Wolf War Ghost Action Figure"
    comps = [item(p, title=t, iid=f"c{i}") for i, p in enumerate([200, 210, 205, 215] * 5)]
    listing = item(90, title=t, iid="fig")
    listing["itemLocation"] = {"country": "CN"}
    assert run([listing], comps, q="figure") == []
    listing["itemLocation"] = {"country": "US"}
    assert run([listing], comps, q="figure") == ["fig"]


def test_one_of_a_kind_items_skipped():
    t = "ANTIQUE TLINGIT INDIAN ALASKA RATTLE TOP BASKET"
    comps = [item(1200, title=t, iid=f"c{i}") for i in range(20)]
    assert run([item(400, title=t, iid="a")], comps) == []


def test_wide_comps_valued_at_low_end():
    mv = market_value([100, 120, 150, 200, 260, 300, 340, 400], "sold", wide_spread=0.5)
    assert mv.basis == "low end" and mv.value < 200


def test_quota_stops_scan_and_keeps_deals():
    from arbitrage.ebay import QuotaExceeded

    comps = [item(p, iid=f"c{i}") for i, p in enumerate([220, 230, 225, 240, 235, 228] * 3)]

    class Quota(FakeClient):
        n = 0

        def search_active(self, *a, **k):
            if k.get("sort") is None:
                self.n += 1
                if self.n > 1:
                    raise QuotaExceeded()
            return super().search_active(*a, **k)

    listings = [item(60, iid="first"), item(61, iid="second", title="Bose QC45 Headphones")]
    sc = Scanner(Quota(listings, comps), S())
    assert [d.item_id for d in sc.scan(q="x")] == ["first"]
    assert sc.quota_hit and sc.out_of_budget()


def test_short_comp_search_retries_broader():
    t = "Sony WH-1000XM4 Wireless Noise Canceling Headphones Black"
    comps = [item(p, title=t, iid=f"c{i}") for i, p in enumerate([220, 230, 225, 240] * 4)]

    class Picky(FakeClient):
        queries = []

        def search_active(self, q=None, **k):
            if k.get("sort") is None:
                self.queries.append(q)
                return comps[:2] if len(q.split()) > 2 else comps
            return super().search_active(q=q, **k)

    c = Picky([item(70, title=t, iid="d")], comps)
    assert [d.item_id for d in Scanner(c, S()).scan(q="sony")] == ["d"]
    assert len(c.queries) == 2 and c.queries[1] == "wh-1000xm4"
