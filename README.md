# eBay arbitrage scanner

Finds Buy It Now listings on eBay priced well below what the same item resells for, after eBay
fees and shipping. Default target: 30%+ margin.

## How it works

1. **Decide what to scan** (automatic, no list needed). Each run picks about 40 targets:
   - **Categories**: every eBay leaf category from the Taxonomy API (minus parts, accessories,
     Motors, tickets, gift cards), scanning each one's newest Buy It Now listings.
   - **Products**: models that produced deals before, plus models that show up many times in new
     listings (lots of listings means lots of buyers).
   - **Misspellings**: typos of brands that produced deals (e.g. "milwakee"), since misspelled
     listings get fewer views. Comps are still looked up under the right spelling.

   Results are kept in `state.json`. Targets that produce deals get scanned more often, untried
   categories still get a turn, and anything not checked lately comes back around. The more you
   run it, the better it gets at picking.
2. **Estimate resale value**: uses recent *sold* prices from the Marketplace Insights API if your
   keys have access (eBay grants it on request). Otherwise uses the median of comparable active
   listings in the same condition, minus 10% because asking prices run above sale prices.
   Comps must share the listing's model numbers or SKU (e.g. `DM7866-001`, `GTX1650`, `85mm`)
   and can't be parts or accessories. Outliers are trimmed. Comps are searched in the same leaf category. Items with fewer than 6 matching comps are
   skipped. When comp prices vary a lot, the item is valued at the low end (25th percentile)
   instead of the median; when they vary wildly, it's skipped.
3. **Work out profit** (calculated shipping is quoted to `BUYER_ZIP` if set, else estimated at $15): `resale - (resale x 13.6% + $0.40) - $10 outbound shipping - (buy price + buy shipping)`.
4. **Filter**: keeps listings with `profit / resale >= 30%` (40% when there are fewer than 15
   comps), skipping:
   - "for parts", "box only", "read description", replicas and low-feedback sellers (<97%)
   - antiques, art and handmade one-offs, which comps can't value
   - parts and accessories (battery, fan, case, charger, "battery for Dyson", "compatible", "replacement"...)
     unless your search term asks for them
   - hyped brands and collectibles (Jordan, Rolex, AirPods, Figma, Funko, LEGO...) priced under 45% of market, shipped from China/Hong Kong, or sold by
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
python -m arbitrage                       # automatic: pick categories/products/typos itself
python -m arbitrage --targets 80 --budget 3000
python -m arbitrage -q "airpods pro" -q "lego 75192" --max-price 300   # your own searches
python -m arbitrage --seeds seeds.txt     # a list of your own searches
python -m arbitrage -c 139971 --pages 3   # one category id, 600 newest listings
python -m arbitrage --min-margin 0.4 -v
```

`--budget` stops the run after that many API calls (default 1,500). At the start of each run the
scanner asks eBay how many calls are left today and shrinks the run to fit. If eBay still says
"too many requests", it stops, saves the deals and learning so far, and exits cleanly. eBay's Browse API allows
5,000 calls a day by default, so about three default runs a day fit. Running it every few hours
catches new listings before other buyers do.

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

## Run on a schedule (GitHub Actions)

`.github/workflows/scan.yml` runs the scanner three times a day on GitHub's servers, so your
computer doesn't need to be on. After each run it commits the results to `data/`:
`LATEST.md` (this run's deals as a table with links), `deals_history.csv` (every deal found)
and `state.json` (what it has learned).

One-time setup: in the repo on GitHub, go to **Settings > Secrets and variables > Actions >
New repository secret** and add `EBAY_CLIENT_ID` and `EBAY_CLIENT_SECRET` (and optionally `BUYER_ZIP`). To run it right away,
open **Actions > Scan eBay > Run workflow**. To change the times, edit the `cron` lines (UTC).

### Phone alerts

Each scheduled run pushes new deals (best 5, then a "+N more") to your phone with
[ntfy](https://ntfy.sh), free and with no account:

1. Install the **ntfy** app (iPhone or Android).
2. Make up a long, hard-to-guess topic name, e.g. `deals-` plus random letters and numbers. Anyone who
   knows the name can read the alerts, so treat it like a password.
3. In the app tap **+** and subscribe to that topic name.
4. Add it as a repository secret named `NTFY_TOPIC`.

Tapping an alert opens the eBay listing. Locally, `python -m arbitrage --notify` does the same
when `NTFY_TOPIC` is set in `.env`.

Before running locally after a scheduled run, `git pull` so you get the latest `data/`.
