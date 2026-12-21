#!/usr/bin/env python3
"""Canada housing-stats helper. Open data only, stdlib only, no API keys.

Sources:
- CREA MLS Home Price Index monthly Excel package (benchmark prices).
  CREA terms: download for reference/analysis; publishing/displaying content
  in whole or part requires CREA's prior written consent, with attribution.
  This tool fetches at runtime for the user's own reference and does not
  redistribute the data.
- Bank of Canada Valet API (chartered-bank posted mortgage rates, prime,
  bond yields). Free, no key. Attribution: Bank of Canada.
- Calculators are pure math (mortgage payment, stress test, CMHC premium,
  Ontario/Toronto land transfer tax, rent-vs-buy sketch).

Not financial advice. No listing/sold data is fetched; use the `links`
command to open HouseSigma/Realtor.ca searches under your own account.
"""
import argparse, io, json, math, os, re, sys, time, urllib.request
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

HPI_PAGE = "https://www.crea.ca/housing-market-stats/mls-home-price-index/hpi-tool/"
BOC = "https://www.bankofcanada.ca/valet/observations/group/chartered_bank_interest/json?recent=1"
BOC_BONDS = "https://www.bankofcanada.ca/valet/observations/group/bond_yields_benchmark/json?recent=1"
CACHE = Path(os.environ.get("CANADA_HOUSING_CACHE",
             Path.home() / ".cache" / "canada-housing"))
UA = {"User-Agent": "canada-housing-connector/1.0 (open-data reference tool)"}
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
TYPES = {"composite": "Composite", "single-family": "Single_Family",
         "one-storey": "One_Storey", "two-storey": "Two_Storey",
         "townhouse": "Townhouse", "apartment": "Apartment"}
DISCLAIMER = ("Reference only, not financial advice. Benchmark prices: CREA MLS HPI "
              "(attributed; republication needs CREA consent). Rates: Bank of Canada.")


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------- CREA HPI ----------
def find_hpi_zip_url(page_html):
    links = re.findall(r'href="([^"]*MLS_HPI[^"]*\.zip)"', page_html, re.I)
    if not links:
        raise RuntimeError("no MLS_HPI zip link found on CREA HPI tool page")
    return links[0]


def hpi_workbook(force=False):
    """Download (cached 7 days) the not-seasonally-adjusted monthly workbook."""
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / "hpi-nsa-monthly.xlsx"
    meta = CACHE / "hpi-meta.json"
    if cached.exists() and not force and time.time() - cached.stat().st_mtime < 7 * 86400:
        return cached.read_bytes(), json.loads(meta.read_text()) if meta.exists() else {}
    url = find_hpi_zip_url(fetch(HPI_PAGE).decode("utf-8", "replace"))
    blob = fetch(url, timeout=60)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = [n for n in z.namelist() if "Not Seasonally Adjusted (M)" in n][0]
        data = z.read(name)
    cached.write_bytes(data)
    info = {"source_url": url, "fetched": date.today().isoformat()}
    meta.write_text(json.dumps(info))
    return data, info


def _col(ref):
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def parse_xlsx_sheet(xlsx_bytes, sheet_name):
    """Return list of row lists for one sheet, stdlib only."""
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter(
                    "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rid2target = {r.get("Id"): r.get("Target") for r in rels}
        target = None
        sheets = []
        for s in wb.find("m:sheets", NS):
            sheets.append(s.get("name"))
            if s.get("name").upper() == sheet_name.upper():
                target = rid2target[s.get(
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")]
        if target is None:
            raise KeyError(f"sheet {sheet_name!r} not found; available: {', '.join(sheets)}")
        path = target if target.startswith("xl/") else "xl/" + target.lstrip("/")
        root = ET.fromstring(z.read(path))
    rows = []
    for row in root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row"):
        cells = {}
        for c in row.findall("m:c", NS):
            v = c.find("m:v", NS)
            if v is None:
                continue
            val = shared[int(v.text)] if c.get("t") == "s" else v.text
            cells[_col(c.get("r"))] = val
        if cells:
            rows.append([cells.get(i) for i in range(max(cells) + 1)])
    return rows


def sheet_names(xlsx_bytes):
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
    return [s.get("name") for s in wb.find("m:sheets", NS)]


def excel_date(v):
    """CREA Date cells: Excel serial or ISO string -> 'YYYY-MM'."""
    try:
        return (date(1899, 12, 30) + timedelta(days=float(v))).strftime("%Y-%m")
    except (TypeError, ValueError):
        return str(v)[:7]


def benchmark_series(rows, prop_type="composite"):
    """rows -> [(month, benchmark_price, hpi)] sorted ascending."""
    header = [str(h or "") for h in rows[0]]
    prefix = TYPES[prop_type]
    try:
        bi = header.index(f"{prefix}_Benchmark")
        hi = header.index(f"{prefix}_HPI")
    except ValueError:
        raise KeyError(f"columns for {prop_type} not in sheet header {header}")
    out = []
    for r in rows[1:]:
        if len(r) > max(bi, hi) and r[bi] not in (None, ""):
            out.append((excel_date(r[0]), float(r[bi]),
                        float(r[hi]) if r[hi] not in (None, "") else None))
    return sorted(out)


def pct(new, old):
    return None if not old else (new / old - 1) * 100


# ---------- Bank of Canada ----------
def boc_rates():
    out = {}
    for url in (BOC, BOC_BONDS):
        d = json.loads(fetch(url))
        obs = d["observations"][-1]
        out["date"] = obs["d"]
        for code, detail in d["seriesDetail"].items():
            if code in obs:
                out[detail["label"]] = float(obs[code]["v"])
    return out


# ---------- Calculators ----------
def cmhc_premium_rate(down_pct):
    """CMHC premium % of loan by down payment (owner-occupied, <=25y amort)."""
    if down_pct >= 20:
        return 0.0
    if down_pct >= 15:
        return 2.80
    if down_pct >= 10:
        return 3.10
    if down_pct >= 5:
        return 4.00
    raise ValueError("minimum down payment is 5% (insured) / 20% (uninsured)")


def min_down_payment(price):
    if price >= 1_500_000:
        return price * 0.20
    return min(price, 500_000) * 0.05 + max(0, price - 500_000) * 0.10


def mortgage_payment(principal, annual_rate_pct, amort_years):
    """Canadian mortgage: nominal rate, semi-annual compounding, monthly pay."""
    r = (1 + annual_rate_pct / 200) ** (1 / 6) - 1
    n = int(amort_years * 12)
    return principal * r / (1 - (1 + r) ** -n) if r else principal / n


def mortgage(price, down_pct, rate, amort=25):
    down = price * down_pct / 100
    loan = price - down
    prem_rate = cmhc_premium_rate(down_pct)
    premium = loan * prem_rate / 100
    principal = loan + premium
    pay = mortgage_payment(principal, rate, amort)
    stress_rate = max(rate + 2, 5.25)
    stress_pay = mortgage_payment(principal, stress_rate, amort)
    return {"price": price, "down": down, "loan": loan,
            "cmhc_premium": premium, "cmhc_rate_pct": prem_rate,
            "principal": principal, "monthly_payment": pay,
            "stress_rate_pct": stress_rate, "stress_monthly_payment": stress_pay,
            "min_down_payment": min_down_payment(price)}


def _ltt(price):
    brackets = [(55_000, 0.005), (250_000, 0.01), (400_000, 0.015),
                (2_000_000, 0.02), (float("inf"), 0.025)]
    tax, prev = 0.0, 0
    for cap, rate in brackets:
        tax += max(0, min(price, cap) - prev) * rate
        prev = cap
    return tax


def land_transfer_tax(price, toronto=False, first_time=False):
    ont = _ltt(price)
    tor = _ltt(price) if toronto else 0.0
    rebate = 0.0
    if first_time:
        rebate = min(ont, 4000) + (min(tor, 4475) if toronto else 0)
    return {"ontario": ont, "toronto": tor, "first_time_rebate": rebate,
            "total": ont + tor - rebate}


def rent_vs_buy(price, down_pct, rate, monthly_rent, years=5, amort=25,
                appreciation_pct=3.0, invest_return_pct=5.0):
    m = mortgage(price, down_pct, rate, amort)
    r = (1 + rate / 200) ** (1 / 6) - 1
    n = years * 12
    balance = m["principal"] * (1 + r) ** n - m["monthly_payment"] * (((1 + r) ** n - 1) / r)
    home_value = price * (1 + appreciation_pct / 100) ** years
    equity = home_value - balance
    rent_total = monthly_rent * 12 * years
    invested = m["down"] * (1 + invest_return_pct / 100) ** years
    return {"years": years, "home_value": home_value, "mortgage_balance": balance,
            "equity_if_sold_before_costs": equity, "rent_paid_total": rent_total,
            "down_payment_invested_value": invested,
            "note": "Sketch only: excludes property tax, insurance, maintenance, "
                    "selling costs, rent increases and tax treatment."}


def listing_links(query):
    q = urllib.request.quote(query)
    return {"housesigma": f"https://housesigma.com/web/en/search?query={q}",
            "realtor_ca": f"https://www.realtor.ca/map#view=list&query={q}"}


# ---------- CLI ----------
def money(v):
    return f"${v:,.0f}"


def main(argv=None):
    p = argparse.ArgumentParser(prog="housing", description=__doc__.splitlines()[0])
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("benchmark"); b.add_argument("board")
    b.add_argument("type", nargs="?", default="composite", choices=list(TYPES))
    b.add_argument("--force", action="store_true")
    sub.add_parser("boards")
    sub.add_parser("rates")
    mo = sub.add_parser("mortgage"); mo.add_argument("price", type=float)
    mo.add_argument("down_pct", type=float); mo.add_argument("rate", type=float)
    mo.add_argument("amort", type=float, nargs="?", default=25)
    lt = sub.add_parser("land-transfer-tax"); lt.add_argument("price", type=float)
    lt.add_argument("--toronto", action="store_true")
    lt.add_argument("--first-time", action="store_true")
    rv = sub.add_parser("rent-vs-buy"); rv.add_argument("price", type=float)
    rv.add_argument("down_pct", type=float); rv.add_argument("rate", type=float)
    rv.add_argument("monthly_rent", type=float); rv.add_argument("years", type=int, nargs="?", default=5)
    li = sub.add_parser("links"); li.add_argument("query")
    a = p.parse_args(argv)

    if a.cmd in ("benchmark", "boards"):
        data, info = hpi_workbook(force=getattr(a, "force", False))
        if a.cmd == "boards":
            result = {"boards": sheet_names(data), **info}
        else:
            series = benchmark_series(parse_xlsx_sheet(data, a.board), a.type)
            month, price, hpi = series[-1]
            result = {"board": a.board.upper(), "type": a.type, "month": month,
                      "benchmark_price": price, "hpi": hpi,
                      "mom_pct": pct(price, series[-2][1]) if len(series) > 1 else None,
                      "yoy_pct": pct(price, series[-13][1]) if len(series) > 12 else None,
                      **info}
    elif a.cmd == "rates":
        result = boc_rates()
    elif a.cmd == "mortgage":
        result = mortgage(a.price, a.down_pct, a.rate, a.amort)
    elif a.cmd == "land-transfer-tax":
        result = land_transfer_tax(a.price, a.toronto, a.first_time)
    elif a.cmd == "rent-vs-buy":
        result = rent_vs_buy(a.price, a.down_pct, a.rate, a.monthly_rent, a.years)
    elif a.cmd == "links":
        result = listing_links(a.query)

    if a.json:
        print(json.dumps(result, indent=2))
    else:
        for k, v in result.items():
            if isinstance(v, float):
                v = money(v) if v > 1000 else f"{v:,.2f}"
            print(f"{k}: {v}")
        print(DISCLAIMER)
    return 0


if __name__ == "__main__":
    sys.exit(main())
