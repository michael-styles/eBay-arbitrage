import random

from arbitrage import discovery
from arbitrage.valuation import Deal

TREE = {"rootCategoryNode": {"categoryTreeNodeLevel": 0, "category": {"categoryId": "0", "categoryName": "Root"},
  "childCategoryTreeNodes": [
    {"categoryTreeNodeLevel": 1, "category": {"categoryId": "1", "categoryName": "Cameras & Photo"},
     "childCategoryTreeNodes": [
        {"categoryTreeNodeLevel": 2, "leafCategoryTreeNode": True, "category": {"categoryId": "11", "categoryName": "Lenses"}},
        {"categoryTreeNodeLevel": 2, "leafCategoryTreeNode": True, "category": {"categoryId": "12", "categoryName": "Camera Batteries"}},
     ]},
    {"categoryTreeNodeLevel": 1, "category": {"categoryId": "2", "categoryName": "eBay Motors"},
     "childCategoryTreeNodes": [
        {"categoryTreeNodeLevel": 2, "leafCategoryTreeNode": True, "category": {"categoryId": "21", "categoryName": "Cars"}}]},
  ]}}


def deal(title, profit=50):
    return Deal("i", title, "u", "", 50, 150, 20, 10, profit, 0.33, 1, 8, "active", 0.1, "s", 99.0)


def test_leaf_categories_skip_accessories_and_motors():
    assert [c["id"] for c in discovery.leaf_categories(TREE)] == ["11"]


def test_misspellings_are_real_typos():
    typos = discovery.misspellings("milwaukee", 5, random.Random(1))
    assert len(typos) == 5 and "milwaukee" not in typos and all(len(t) in (8, 9) for t in typos)


def test_deals_teach_products_and_brands_and_raise_score():
    state = \
        {"categories": [{"id": "11", "name": "Lenses", "top": "Cameras"},
                        {"id": "99", "name": "Mugs", "top": "Home"}],
         "categories_fetched": 0, "targets": {}, "brands": {}}
    lens = discovery.Target("category", "11", "Cameras > Lenses")
    mugs = discovery.Target("category", "99", "Home > Mugs")
    for _ in range(5):
        discovery.record(state, lens, [deal("Sigma 85mm f/1.4 EX DG HSM Lens Canon")])
        discovery.record(state, mugs, [])
    assert any(k.startswith("product:") and "85mm" in k for k in state["targets"])
    assert state["brands"]["sigma"] == 5
    picked = discovery.plan(state, 3, random.Random(0))
    kinds = {t.kind for t in picked}
    assert {"category", "product", "misspelling"} <= kinds
    cats = [t.value for t in picked if t.kind == "category"]
    assert cats[0] == "11"


def test_popular_models_learned():
    state = {"categories": [], "categories_fetched": 0, "targets": {}, "brands": {}}
    listings = [{"title": "Nintendo Switch OLED HEG-001 White"}] * 5 + [{"title": "Random mug"}]
    discovery.learn_popular(state, listings)
    assert any("heg-001" in k for k in state["targets"])
