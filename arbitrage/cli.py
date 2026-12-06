"""Command line entry point: python -m arbitrage ..."""
from __future__ import annotations

import argparse
import csv
import dataclasses
import logging
import sys
from datetime import datetime
from pathlib import Path

from .config import load_settings
from .ebay import EbayClient
from .scanner import Scanner

DEFAULT_SEEDS = Path(__file__).resolve().parent.parent / "seeds.txt"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Find eBay listings priced well below resale value.")
    p.add_argument("-q", "--query", action="append", help="Search term (repeatable). Default: seeds.txt")
    p.add_argument("--seeds", type=Path, default=DEFAULT_SEEDS, help="File with one search term per line")
    p.add_argument("-c", "--category", help="eBay category id(s), comma separated")
    p.add_argument("--min-price", type=float, default=10)
    p.add_argument("--max-price", type=float, default=500)
    p.add_argument("--pages", type=int, default=1, help="Pages of 200 newest listings per search")
    p.add_argument("--min-margin", type=float, help="Override MIN_MARGIN, e.g. 0.3")
    p.add_argument("--out", type=Path, help="CSV output path (default: deals-<time>.csv)")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(message)s")
    s = load_settings()
    if a.min_margin is not None:
        s.min_margin = a.min_margin

    if a.query:
        queries = a.query
    elif a.category:
        queries = [None]
    else:
        queries = [l.strip() for l in a.seeds.read_text().splitlines() if l.strip() and not l.startswith("#")]

    client = EbayClient(s)
    scanner = Scanner(client, s)
    deals = {}
    for q in queries:
        print(f"Scanning: {q or 'category ' + a.category}", file=sys.stderr)
        try:
            for d in scanner.scan(q=q, category_ids=a.category, min_price=a.min_price,
                                  max_price=a.max_price, pages=a.pages):
                deals[d.item_id] = d
        except Exception as e:  # keep going on one bad search
            print(f"  error: {e}", file=sys.stderr)

    if client.insights_available is False:
        print("Note: no Marketplace Insights access, so values come from active listings (less accurate).",
              file=sys.stderr)

    rows = sorted(deals.values(), key=lambda d: d.profit, reverse=True)
    out = a.out or Path(f"deals-{datetime.now():%Y%m%d-%H%M}.csv")
    with out.open("w", newline="") as f:
        fields = [f.name for f in dataclasses.fields(rows[0])] if rows else ["item_id"]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for d in rows:
            w.writerow(dataclasses.asdict(d))

    print(f"\n{len(rows)} deals at {s.min_margin:.0%}+ margin -> {out}")
    if scanner.skipped:
        print("Skipped: " + ", ".join(f"{n} {r}" for r, n in sorted(scanner.skipped.items(), key=lambda x: -x[1])))
    for d in rows[:20]:
        flag = f" (check: {d.risk})" if d.risk else ""
        print(f"  ${d.profit:>7.2f} profit  {d.margin:5.0%}  buy ${d.buy_cost:.2f} -> sell ~${d.resale_value:.2f}"
              f"  [{d.comps_used} {d.comp_source} comps]  {d.title[:70]}{flag}\n      {d.url}")
    return 0
