"""Decide what to scan, without a hand-made list.

Targets come from three places:
  * every eBay leaf category (Taxonomy API), scanned by its newest Buy It Now listings
  * products learned from past runs: items that produced deals, and models that get listed
    often (lots of listings means lots of buyers, so easier to resell)
  * misspellings of brands that show up in deals, since misspelled listings get fewer bids and views

Each target keeps a score in a local state file. Targets that produce deals get scanned more,
untried ones get a fair chance, and stale ones come back around.
"""
from __future__ import annotations

import json
import math
import random
import re
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .valuation import Deal, comp_query, model_tokens

# Top-level categories that don't fit buy-and-resell, or (Motors) are mostly parts.
SKIP_TOP_LEVEL = {
    "Real Estate", "Specialty Services", "Tickets & Experiences", "Gift Cards & Coupons",
    "Everything Else", "Travel", "eBay Motors",
    # One-of-a-kind items: comps can't value them.
    "Antiques", "Art",
}
# Leaf categories that are parts or accessories; the accessory filter would drop their listings anyway.
SKIP_LEAF_WORDS = re.compile(
    r"\b(parts?|accessories|cases?|covers?|batter(y|ies)|chargers?|cables?|adapters?|replacement|"
    r"manuals?|screen protectors?|bands?|straps?|skins?|decals?|stickers?|mounts?|filters?|"
    r"wholesale|lots?|other)\b", re.I)

CATEGORY_TTL = 30 * 86400  # refresh the category list monthly


@dataclass
class Target:
    kind: str  # "category", "product" or "misspelling"
    value: str  # category id, or search text
    label: str
    correct: str = ""  # for misspellings: the real spelling, used to find comps


def load_state(path: Path) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text())
    return {"categories": [], "categories_fetched": 0, "targets": {}, "brands": {}}


def save_state(path: Path, state: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(path)


def leaf_categories(tree: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []

    def walk(node: dict[str, Any], top: str | None) -> None:
        cat = node.get("category", {})
        name = cat.get("categoryName", "")
        level = node.get("categoryTreeNodeLevel", 0)
        if level == 1:
            top = name
            if name in SKIP_TOP_LEVEL:
                return
        if node.get("leafCategoryTreeNode"):
            if level > 0 and not SKIP_LEAF_WORDS.search(name):
                out.append({"id": cat["categoryId"], "name": name, "top": top or ""})
            return
        for child in node.get("childCategoryTreeNodes", []):
            walk(child, top)

    walk(tree["rootCategoryNode"], None)
    return out


def refresh_categories(client, state: dict[str, Any]) -> None:
    if state["categories"] and time.time() - state["categories_fetched"] < CATEGORY_TTL:
        return
    state["categories"] = leaf_categories(client.category_tree())
    state["categories_fetched"] = time.time()


def misspellings(word: str, n: int = 3, rng: random.Random | None = None) -> list[str]:
    """A few plausible typos: dropped letter, swapped neighbours, doubled letter."""
    rng = rng or random
    w = word.lower()
    if len(w) < 5:
        return []
    variants = set()
    for i in range(1, len(w) - 1):
        variants.add(w[:i] + w[i + 1:])  # drop
        variants.add(w[:i] + w[i + 1] + w[i] + w[i + 2:])  # swap
    variants.discard(w)
    return rng.sample(sorted(variants), min(n, len(variants)))


def _stats(state: dict[str, Any], key: str) -> dict[str, Any]:
    return state["targets"].setdefault(key, {"scans": 0, "deals": 0, "profit": 0.0, "last": 0})


def score(st: dict[str, Any], total_scans: int, now: float, rng: random.Random) -> float:
    """Upper-confidence score: proven targets first, with room for untried and stale ones."""
    mean = (st["deals"] + 0.1) / (st["scans"] + 1)
    explore = math.sqrt(2 * math.log(total_scans + 2) / (st["scans"] + 1))
    days_idle = (now - st["last"]) / 86400 if st["last"] else 30
    freshness = min(days_idle, 30) / 30 * 0.2  # new listings keep arriving; revisit over time
    return mean + 0.3 * explore + freshness + rng.random() * 0.05


def plan(state: dict[str, Any], n: int, rng: random.Random | None = None) -> list[Target]:
    """Pick about n targets: ~60% categories, ~30% learned products, ~10% misspellings."""
    rng = rng or random.Random()
    now = time.time()
    total = sum(t["scans"] for t in state["targets"].values())

    def top(cands: list[Target], k: int) -> list[Target]:
        ranked = sorted(cands, key=lambda t: score(_stats(state, f"{t.kind}:{t.value}"), total, now, rng),
                        reverse=True)
        return ranked[:k]

    cats = [Target("category", c["id"], f"{c['top']} > {c['name']}") for c in state["categories"]]
    # Score every category only among a random sample, so 15k categories stay cheap to rank.
    cats = rng.sample(cats, min(len(cats), 600)) + [
        Target("category", k.split(":", 1)[1], state["targets"][k].get("label", k))
        for k, v in state["targets"].items() if k.startswith("category:") and v["deals"] > 0]
    cats = list({t.value: t for t in cats}.values())
    products = [Target("product", k.split(":", 1)[1], k.split(":", 1)[1])
                for k in state["targets"] if k.startswith("product:")]
    brands = [b for b, c in Counter(state["brands"]).most_common(20)]
    typos = [Target("misspelling", m, f"typo of {b}", correct=b) for b in brands for m in misspellings(b, 2, rng)]

    n_prod = min(len(products), max(1, n * 3 // 10)) if products else 0
    n_typo = min(len(typos), max(1, n // 10)) if typos else 0
    chosen = top(products, n_prod) + top(typos, n_typo)
    seen = {t.value for t in chosen}
    chosen += [t for t in top(cats, n) if t.value not in seen][: n - len(chosen)]
    return chosen


def _query(model: str | None, title: str, words: int) -> str:
    parts = ([model] if model else []) + comp_query(title, words).split()
    return " ".join(dict.fromkeys(parts))


def record(state: dict[str, Any], target: Target, deals: list[Deal]) -> None:
    st = _stats(state, f"{target.kind}:{target.value}")
    st["scans"] += 1
    st["deals"] += len(deals)
    st["profit"] = round(st["profit"] + sum(d.profit for d in deals), 2)
    st["last"] = time.time()
    st["label"] = target.label
    for d in deals:
        # A deal's product becomes its own search target, and its brand a typo source.
        models = sorted(model_tokens(d.title))
        q = _query(models[0] if models else None, d.title, 4)
        _stats(state, f"product:{q}")
        brand = comp_query(d.title, 1)
        if brand.isalpha():
            state["brands"][brand] = state["brands"].get(brand, 0) + 1


def learn_popular(state: dict[str, Any], listings: list[dict[str, Any]], min_count: int = 4,
                  max_products: int = 300) -> None:
    """Models listed several times in one batch of new listings are liquid: add them as products."""
    counts: Counter[str] = Counter()
    for it in listings:
        models = sorted(model_tokens(it.get("title", "")))
        if models:
            counts[_query(models[0], it.get("title", ""), 3)] += 1
    existing = sum(1 for k in state["targets"] if k.startswith("product:"))
    for q, c in counts.most_common():
        if c < min_count or existing >= max_products:
            break
        if f"product:{q}" not in state["targets"]:
            _stats(state, f"product:{q}")
            existing += 1
