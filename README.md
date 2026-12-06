# eBay arbitrage scanner

Finds Buy It Now listings on eBay priced well below what the same item resells for, after eBay
fees and shipping. Default target: 30%+ margin.

## How it works

1. **Find listings**: searches the newest Buy It Now listings (eBay Browse API) for each term in
   `seeds.txt`, or for the terms/categories you pass.
2. **Estimate resale value**: uses recent *sold* prices from the Marketplace Insights API if your
   keys have access (eBay grants it on request). Otherwise uses the median of comparable active
   listings in the same condition, minus 10% because asking prices run above sale prices.
   Outliers are trimmed, and items with fewer than 5 comps or very inconsistent comps are skipped.
3. **Work out profit**: `resale - (resale x 13.6% + $0.40) - $10 outbound shipping - (buy price + buy shipping)`.
4. **Filter**: keeps listings with `profit / resale >= 30%`, skipping "for parts", "box only",
   replicas, low-feedback sellers (<97%) and calculated shipping.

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

Results print to the screen and save to `deals-<time>.csv`. Rows marked `suspicious` are priced
under 25% of value, which usually means a wrong match (an accessory or part), so check them first.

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
