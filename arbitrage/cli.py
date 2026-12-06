"""Command line entry point: python -m arbitrage ..."""
from __future__ import annotations

import argparse
import csv
import dataclasses
import logging
import sys
from datetime import datetime
from pathlib import Path

from . import discovery, notify
from .config import load_settings
from .ebay import EbayClient, QuotaExceeded
from .scanner import Scanner



def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Find eBay listings priced well below resale value.")
    p.add_argument("-q", "--query", action="append",
                   help="Search term (repeatable). Default: pick targets automatically")
    p.add_argument("--seeds", type=Path, help="File with one search term per line (e.g. seeds.txt)")
    p.add_argument("--targets", type=int, default=40, help="Automatic mode: categories/products to scan")
    p.add_argument("--budget", type=int, default=1500,
                   help="Stop after this many eBay API calls (Browse default quota: 5,000/day)")
    p.add_argument("--state", type=Path, default=Path("state.json"),
                   help="Where automatic mode remembers what has paid off")
    p.add_argument("-c", "--category", help="eBay category id(s), comma separated")
    p.add_argument("--min-price", type=float, default=10)
    p.add_argument("--max-price", type=float, default=500)
    p.add_argument("--pages", type=int, default=1, help="Pages of 200 newest listings per search")
    p.add_argument("--min-margin", type=float, help="Override MIN_MARGIN, e.g. 0.3")
    p.add_argument("--out", type=Path, help="CSV output path (default: deals-<time>.csv)")
    p.add_argument("--history", type=Path, help="CSV that collects every deal ever found (new ones appended)")
    p.add_argument("--report", type=Path, help="Markdown page listing this run's deals")
    p.add_argument("--notify", action="store_true",
                   help="Push new deals to your phone via ntfy (needs NTFY_TOPIC; best with --history)")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(message)s")
    s = load_settings()
    if a.min_margin is not None:
        s.min_margin = a.min_margin

    client = EbayClient(s)
    scanner = Scanner(client, s)
    scanner.budget = a.budget
    left = client.browse_calls_remaining()
    if left is not None:
        remaining, reset = left
        print(f"eBay Browse calls left today: {remaining} (resets {reset})", file=sys.stderr)
        if remaining < 50:
            print("Not enough calls left today to scan; try again after the reset.", file=sys.stderr)
            return 0
        scanner.budget = min(a.budget, remaining - 25)  # keep a small reserve
    deals = {}

    def run(label, q=None, cat=None):
        print(f"Scanning: {label}", file=sys.stderr)
        try:
            found = scanner.scan(q=q, category_ids=cat, min_price=a.min_price,
                                 max_price=a.max_price, pages=a.pages)
        except Exception as e:  # keep going on one bad search
            print(f"  error: {e}", file=sys.stderr)
            return None
        for d in found:
            deals[d.item_id] = d
        if scanner.quota_hit:
            print("eBay's daily call limit is reached. Stopping and saving what was found so far.",
                  file=sys.stderr)
        return found

    manual = a.query or (a.seeds and [l.strip() for l in a.seeds.read_text().splitlines()
                                      if l.strip() and not l.startswith("#")])
    if manual or a.category:
        for q in manual or [None]:
            if scanner.out_of_budget():
                break
            run(q or f"category {a.category}", q=q, cat=a.category)
    else:
        state = discovery.load_state(a.state)
        try:
            discovery.refresh_categories(client, state)
        except QuotaExceeded:
            print("eBay's daily call limit is reached; try again after it resets.", file=sys.stderr)
            return 0
        for t in discovery.plan(state, a.targets):
            if scanner.out_of_budget():
                if not scanner.quota_hit:
                    print("API call budget for this run reached; stopping.", file=sys.stderr)
                break
            if t.kind == "category":
                found = run(t.label, cat=t.value)
            elif t.kind == "misspelling":
                scanner.spelling_fix = (t.value, t.correct)
                found = run(f"{t.label}: {t.value}", q=t.value)
                scanner.spelling_fix = None
            else:
                found = run(t.label, q=t.value)
            # A target cut off by the quota with nothing found wasn't really scanned; don't score it.
            if found is not None and (found or not scanner.quota_hit):
                discovery.record(state, t, found)
                discovery.learn_popular(state, scanner.last_listings)
            discovery.save_state(a.state, state)
        known = sum(1 for k in state["targets"] if k.startswith("product:"))
        print(f"Learned {known} products to watch; state saved to {a.state}", file=sys.stderr)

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

    print(f"\n{len(rows)} deals at {s.min_margin:.0%}+ margin -> {out}  ({client.calls} API calls)")
    if scanner.skipped:
        print("Skipped: " + ", ".join(f"{n} {r}" for r, n in sorted(scanner.skipped.items(), key=lambda x: -x[1])))
    for d in rows[:20]:
        flag = f" (check: {d.risk})" if d.risk else ""
        print(f"  ${d.profit:>7.2f} profit  {d.margin:5.0%}  buy ${d.buy_cost:.2f} -> sell ~${d.resale_value:.2f}"
              f"  [{d.comps_used} {d.comp_source} comps]  {d.title[:70]}{flag}\n      {d.url}")
    new_deals = rows
    if a.history:
        new_deals = append_history(a.history, rows)
        print(f"{len(new_deals)} new deals added to {a.history}")
    if a.notify:
        sent = notify.send_ntfy(new_deals)
        print(f"Sent {sent} phone alerts" if sent or not new_deals else
              "Phone alerts not sent: set NTFY_TOPIC", file=sys.stderr)
    if a.report:
        write_report(a.report, rows, scanner.skipped, client.calls)
    return 0


def append_history(path: Path, rows) -> list:
    """Append deals not already in the history file; returns the new ones."""
    seen: set[str] = set()
    if path.exists():
        with path.open(newline="") as f:
            seen = {r["item_id"] for r in csv.DictReader(f)}
    fresh = [d for d in rows if d.item_id not in seen]
    if not fresh:
        return []
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists()
    fields = ["found_at"] + [f.name for f in dataclasses.fields(fresh[0])]
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if write_header:
            w.writeheader()
        stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
        for d in fresh:
            w.writerow({"found_at": stamp, **dataclasses.asdict(d)})
    return fresh


def write_report(path: Path, rows, skipped: dict[str, int], calls: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
    lines = [f"# Latest deals ({stamp})", "",
             f"{len(rows)} deals, {calls} API calls. Full history: `deals_history.csv`.", ""]
    if rows:
        lines += ["| Profit | Margin | Buy | Resell ~ | Comps | Item | Check |",
                  "|---:|---:|---:|---:|---:|---|---|"]
        for d in rows:
            title = d.title.replace("|", "/")[:80]
            lines.append(f"| ${d.profit:.2f} | {d.margin:.0%} | ${d.buy_cost:.2f} | ${d.resale_value:.2f} | "
                         f"{d.comps_used} {d.comp_source} | [{title}]({d.url}) | {d.risk} |")
    if skipped:
        lines += ["", "Skipped: " + ", ".join(f"{n} {r}" for r, n in
                                             sorted(skipped.items(), key=lambda x: -x[1]))]
    path.write_text("\n".join(lines) + "\n")
