# Canada Housing Stats connector

Canadian housing statistics from open data, as a small read-only CLI
(Python 3, standard library only, no API keys):

- **Municipal market stats** (GTA): sales count, average and median sold
  price by municipality and home type for recent months, with weighted
  average (TRREB Market Watch monthly PDFs, parsed with a stdlib PDF
  text extractor).
- **Benchmark prices** by real-estate board and property type, with
  month-over-month and year-over-year change (CREA MLS Home Price Index).
- **Mortgage and bond rates** (Bank of Canada Valet API: chartered-bank
  posted rates, prime, benchmark bond yields).
- **Calculators**: mortgage payment with Canadian semi-annual compounding,
  stress test and CMHC premium; Ontario and Toronto land transfer tax with
  first-time-buyer rebates; a simple rent-vs-buy sketch.
- **Listing links**: builds HouseSigma / Realtor.ca search URLs to open
  under your own account. This tool does not fetch listing or sold-price
  data — that data is board-licensed and scraping it is prohibited.

## Usage

```bash
python3 bin/housing.py market Markham detached 3
python3 bin/housing.py boards
python3 bin/housing.py benchmark GREATER_TORONTO
python3 bin/housing.py benchmark CALGARY apartment
python3 bin/housing.py rates
python3 bin/housing.py mortgage 1000000 20 4.5
python3 bin/housing.py land-transfer-tax 1000000 --toronto --first-time
python3 bin/housing.py rent-vs-buy 900000 20 4.5 2800 5
python3 bin/housing.py links "Markham detached"
```

Add `--json` before the subcommand for machine-readable output. The CREA HPI Excel package is cached for 7 days and TRREB Market Watch
PDFs are cached per monthly issue in
`~/.cache/canada-housing/` (override with `CANADA_HOUSING_CACHE`).

## Data sources and licences

- **CREA MLS Home Price Index** — monthly Excel package from
  https://www.crea.ca/housing-market-stats/mls-home-price-index/hpi-tool/.
  CREA's terms allow downloading for reference and analysis; publishing or
  displaying the content in whole or in part requires CREA's prior written
  consent, and CREA must be attributed as the source. This tool fetches the
  data at runtime for your own reference and does not redistribute it. If
  you build a public or commercial product on it, get CREA's consent first.
- **TRREB Market Watch** — public monthly PDFs at
  https://trreb.ca/wp-content/files/market-stats/market-watch/ (mwYYMM.pdf).
  Copyright Toronto Regional Real Estate Board. This tool fetches the
  board's published aggregate statistics at runtime for your own
  reference, with attribution, and does not redistribute them. Commercial
  republication would need TRREB's permission.
- **Bank of Canada Valet API** — https://www.bankofcanada.ca/valet/.
  Free, no key; attribute the Bank of Canada.
- Calculators are original math based on published Canadian rules
  (CMHC premium table, federal stress test, Ontario/Toronto land transfer
  tax brackets). Rules change; verify before relying on them.

## Disclaimer

Reference only, not financial, tax, or real-estate advice. Benchmark
prices are board-level monthly figures and lag the market; posted bank
rates are higher than discounted contract rates. Verify figures with a
licensed professional before making decisions.

## Tests

```bash
python3 -m unittest discover -s tests
```

## Licence

MIT — see [LICENSE](LICENSE). The licence covers this code only, not the
CREA, TRREB, or Bank of Canada data it fetches.
