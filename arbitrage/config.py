"""Settings, read from environment variables (or a local .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(path: Path = Path(".env")) -> None:
    """Minimal .env loader so the project needs no extra dependency."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclass
class Settings:
    client_id: str
    client_secret: str
    environment: str = "production"  # or "sandbox"
    marketplace: str = "EBAY_US"
    # Fees: eBay final value fee on the total sale (item + shipping charged) plus a per-order fee.
    final_value_fee_rate: float = 0.136
    per_order_fee: float = 0.40
    # What it costs you to ship the item on when you resell it (you offer free shipping).
    outbound_shipping: float = 10.0
    # Active listings are asking prices, not sale prices; discount them to be conservative.
    active_comp_discount: float = 0.90
    min_margin: float = 0.30
    min_comps: int = 6
    # With fewer than this many comps, require extra margin on top of min_margin.
    thin_comps: int = 15
    thin_comps_extra_margin: float = 0.10
    # Comps whose middle half spans more than this share of the median are "wide": the item is
    # valued at the low end (25th percentile) instead of the median. Above wide_comp_limit, skip.
    max_comp_spread: float = 0.5
    wide_comp_limit: float = 1.0
    # Your ZIP code lets eBay quote calculated shipping; otherwise this estimate is used.
    buyer_zip: str = ""
    est_inbound_shipping: float = 15.0
    min_seller_feedback_pct: float = 97.0
    excluded_terms: list[str] = field(default_factory=lambda: [
        "for parts", "parts only", "not working", "broken", "as is", "as-is",
        "box only", "empty box", "case only", "read description", "please read",
        "replica", "reproduction", "fake", "custom", "lot of", "bundle",
        "untested", "cracked", "damaged", "locked", "icloud", "blacklisted",
        "manual only", "no power", "repair", "fungus", "haze", "as found",
        "see description", "read full", "see photos", "unauthorized", "inspired",
        "1:1", "unbranded", "bootleg", "knockoff", "knock off",
        # One-of-a-kind items: comps don't tell you what they're worth.
        "antique", "handmade", "hand made", "hand-made", "one of a kind", "ooak", "hand painted",
        "original painting", "original art", "folk art", "artisan",
    ])
    # Parts and accessories: excluded unless the search itself asks for them.
    accessory_terms: list[str] = field(default_factory=lambda: [
        "fan", "fans", "battery", "batteries", "charger", "charging cable", "cable", "adapter",
        "case", "cover", "skin", "screen protector", "strap", "band", "mount", "filter", "filters",
        "remote", "housing", "shell", "insole", "insoles", "laces", "keychain", "sticker", "decal",
        "dock", "pouch", "sleeve", "bracket", "heatsink", "power supply", "cord", "attachment",
        "nozzle", "ear tips", "ear pads", "earpads", "cushions", "dust bag", "lens cap",
        "replacement part", "parts",
    ])
    # Brands where a price far below market usually means a fake.
    hyped_terms: list[str] = field(default_factory=lambda: [
        "jordan", "yeezy", "travis scott", "off-white", "off white", "dunk", "supreme",
        "rolex", "omega", "cartier", "louis vuitton", "gucci", "chanel", "hermes", "prada",
        "dior", "balenciaga", "moncler", "canada goose", "airpods", "beats", "pokemon",
        "psa", "ray-ban", "oakley", "stone island", "bape", "chrome hearts",
        # Collectible figures and toys are heavily bootlegged.
        "figma", "nendoroid", "hot toys", "figuarts", "s.h.figuarts", "bandai", "banpresto",
        "good smile", "kotobukiya", "max factory", "megahouse", "funko", "amiibo", "hasbro pulse",
        "neca", "mezco", "lego", "beyblade", "labubu", "pop mart",
    ])
    # Sellers in these countries selling hyped items are treated as likely fakes.
    hyped_risky_countries: list[str] = field(default_factory=lambda: ["CN", "HK"])
    # A hyped item priced under this share of market value is dropped as a likely fake.
    hyped_min_price_ratio: float = 0.45
    hyped_min_seller_feedback_score: int = 100

    @property
    def api_base(self) -> str:
        return "https://api.sandbox.ebay.com" if self.environment == "sandbox" else "https://api.ebay.com"


def load_settings() -> Settings:
    _load_dotenv()
    client_id = os.environ.get("EBAY_CLIENT_ID", "")
    client_secret = os.environ.get("EBAY_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        raise SystemExit(
            "Missing eBay keys. Copy .env.example to .env and fill in EBAY_CLIENT_ID and EBAY_CLIENT_SECRET."
        )
    return Settings(
        client_id=client_id,
        client_secret=client_secret,
        environment=os.environ.get("EBAY_ENV", "production"),
        marketplace=os.environ.get("EBAY_MARKETPLACE", "EBAY_US"),
        final_value_fee_rate=_f("FEE_RATE", 0.136),
        per_order_fee=_f("PER_ORDER_FEE", 0.40),
        outbound_shipping=_f("OUTBOUND_SHIPPING", 10.0),
        active_comp_discount=_f("ACTIVE_COMP_DISCOUNT", 0.90),
        min_margin=_f("MIN_MARGIN", 0.30),
        min_comps=int(_f("MIN_COMPS", 6)),
        buyer_zip=os.environ.get("BUYER_ZIP", ""),
        est_inbound_shipping=_f("EST_SHIPPING", 15.0),
        wide_comp_limit=_f("WIDE_COMP_LIMIT", 1.0),
        thin_comps=int(_f("THIN_COMPS", 15)),
        thin_comps_extra_margin=_f("THIN_COMPS_EXTRA_MARGIN", 0.10),
        max_comp_spread=_f("MAX_COMP_SPREAD", 0.5),
        min_seller_feedback_pct=_f("MIN_SELLER_FEEDBACK_PCT", 97.0),
    )
