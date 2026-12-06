# eBay arbitrage scanner

Finds Buy It Now listings on eBay priced well below what the same item resells for, after eBay
fees and shipping. Default target: 30%+ margin.

## How it works

1. **Find listings**: searches the newest Buy It Now listings (eBay Browse API) for each term in
   `seeds.txt`, or for the terms/categories you pass.
2. **Estimate resale value**: uses recent *sold* prices from the Marketplace Insights API if your
   keys have access (eBay grants it on request). Otherwise uses the median of comparable active
   listings in the same condition, minus 10% because asking prices run above sale prices.
   Comps must share the listing's model numbers or SKU (e.g. `DM7866-001`, `GTX1650`, `85mm`)
   and can't be parts or accessories. Outliers are trimmed. Items with fewer than 8 matching comps,
   or very inconsistent comps, are skipped.
3. **Work out profit**: `resale - (resale x 13.6% + $0.40) - $10 outbound shipping - (buy price + buy shipping)`.
4. **Filter**: keeps listings with `profit / resale >= 30%` (40% when there are fewer than 15
   comps), skipping:
   - "for parts", "box only", "read description", replicas, low-feedback sellers (<97%) and calculated shipping
   - parts and accessories (battery, fan, case, charger, "battery for Dyson", "compatible", "replacement"...)
     unless your search term asks for them
   - hyped brands (Jordan, Yeezy, Rolex, AirPods...) priced under 55% of market or sold by
     sellers with under 100 feedback, as likely fakes
   - anything under 25% of market value, as a likely wrong match

Margin here is profit as a share of the resale price. The CSV also has `roi` (profit / buy cost).

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then put your eBay App ID and Cert ID in .env
```

Your keys stay in `.env`, which git ignores.

## Run

```bash
python -m arbitrage                       # all terms in seeds.txt
python -m arbitrage -q "airpods pro" -q "lego 75192" --max-price 300
python -m arbitrage -c 139971 --pages 3   # a category id, 600 newest listings
python -m arbitrage --min-margin 0.4 -v
```

Results print to the screen and save to `deals-<time>.csv`, with a count of what was skipped and
why. The `risk` column notes deals worth a closer look (hyped brand, few comps).

## Tuning

All fee and threshold settings are in `.env` (see `.env.example`). eBay fees vary by category and
store level; set `FEE_RATE` to match yours.

## Limits

- Active-listing comps are an estimate; always eyeball the listing and recent sold prices before buying.
- Browse API default quota is 5,000 calls/day. Each search costs 1 call plus about 1 per distinct item checked.

## Tests

```bash
pip install pytest && pytest
```
