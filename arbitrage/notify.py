"""Send new deals to your phone with ntfy (https://ntfy.sh), a free push notification service."""
from __future__ import annotations

import os

import requests

from .valuation import Deal

MAX_ALERTS = 5  # one push per deal, best first; the rest are summed up in a final push


def send_ntfy(deals: list[Deal], topic: str | None = None, server: str | None = None) -> int:
    """Push each new deal to the ntfy topic. Returns how many pushes were sent."""
    topic = topic or os.environ.get("NTFY_TOPIC", "")
    server = (server or os.environ.get("NTFY_SERVER") or "https://ntfy.sh").rstrip("/")
    if not topic or not deals:
        return 0
    sent = 0
    ranked = sorted(deals, key=lambda d: d.profit, reverse=True)
    for d in ranked[:MAX_ALERTS]:
        body = (f"Buy ${d.buy_cost:.2f} -> sell ~${d.resale_value:.2f} "
                f"({d.comps_used} {d.comp_source} comps)")
        if d.risk:
            body += f"\nCheck: {d.risk}"
        headers = {
            # HTTP headers must be plain ASCII; emoji and accents in titles are dropped.
            "Title": f"${d.profit:.0f} profit ({d.margin:.0%}): {d.title[:80]}".encode("ascii", "ignore").decode(),
            "Click": d.url,
            "Tags": "moneybag" if not d.risk else "moneybag,warning",
            "Priority": "high" if d.profit >= 100 and not d.risk else "default",
        }
        if _post(f"{server}/{topic}", body, headers):
            sent += 1
    if len(ranked) > MAX_ALERTS:
        extra = len(ranked) - MAX_ALERTS
        if _post(f"{server}/{topic}", f"{extra} more new deals in data/LATEST.md",
                 {"Title": f"+{extra} more deals", "Tags": "moneybag"}):
            sent += 1
    return sent


def _post(url: str, body: str, headers: dict) -> bool:
    try:
        return requests.post(url, data=body.encode("utf-8"), headers=headers, timeout=15).ok
    except requests.RequestException:
        return False
