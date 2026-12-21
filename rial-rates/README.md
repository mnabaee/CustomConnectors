# Rial Rates — Iranian rial free-market exchange rates

A small, read-only command-line helper for Iranian rial exchange rates from
the Tehran **free market**, using the free
[NerkhAra API](https://nerkhara.com/en/api/): current CAD/USD/EUR (and ~75
other) rates in toman and rial, conversion with an optional exchange-shop
spread, daily history, and a free-market vs exchange-centre comparison.

Python 3, standard library only. No dependencies, no API key, no sign-up.

## Why

Google/XE-style rates track Iran's official rate, which nobody actually
transacts at — in Dec 2026 the Tehran free market ran about 42% higher.
If you are checking what an exchange shop should give you, the free-market
rate is the number that matters. This tool reports that rate, always in
**both toman and rial** (1 toman = 10 rials), with the source timestamp.

## Usage

```bash
python3 bin/rial_rates.py rate cad            # 1 CAD in toman + rial
python3 bin/rial_rates.py rate usd
python3 bin/rial_rates.py convert 1000 cad 1  # 1000 CAD, less 1% shop spread
python3 bin/rial_rates.py history cad 30      # last 30 days: min/max/change
python3 bin/rial_rates.py compare             # free-market vs exchange-centre USD
python3 bin/rial_rates.py --json rate cad     # machine-readable
```

Any currency id from the [NerkhAra API](https://nerkhara.com/en/api/) works
(`eur`, `gbp`, `aed`, `try`, `aud`, ...). Responses are cached locally for
10 minutes (`~/.cache/rial-rates/`, override with `RIAL_RATES_CACHE_DIR`),
matching the upstream rebuild cycle; `--no-cache` bypasses it.

As a Muse custom connector, see `connector.yaml`; the helper is
`bin/rial_rates.py`.

## Tests

```bash
python3 -m unittest discover -s tests
```

Mocked responses based on the live API shapes; no network needed.

## Attribution and disclaimer

Data: [NerkhAra](https://nerkhara.com) — free to use, commercially too,
with attribution and timestamps kept, per their terms.

Tehran free-market indicative rates, not the Central Bank official rate and
not quotes to trade on. Exchange shops' buy/sell rates differ. Information
only, not financial advice. This project is not affiliated with NerkhAra or
the Central Bank of Iran.

## License

MIT — see [LICENSE](LICENSE).
