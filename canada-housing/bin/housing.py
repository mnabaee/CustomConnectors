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
- TRREB Market Watch monthly PDFs (public, trreb.ca): aggregate municipal
  sales/average/median by home type, as published by the board. Copyright
  Toronto Regional Real Estate Board; fetched at runtime for the user's own
  reference with attribution, not redistributed. Commercial republication
  would need TRREB's permission.
- Calculators are pure math (mortgage payment, stress test, CMHC premium,
  Ontario/Toronto land transfer tax, rent-vs-buy sketch).

Not financial advice. No listing/sold data is fetched; use the `links`
command to open HouseSigma/Realtor.ca searches under your own account.
"""
import argparse, io, json, math, os, re, sys, time, urllib.error, urllib.request
import zipfile, zlib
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


# ---------- TRREB Market Watch ----------
# Public monthly PDF: .../market-watch/mwYYMM.pdf. Municipal tables are
# page pairs (area page, Toronto-district page) in a fixed home-type order;
# page indices below are 0-based and verified against Sep-Nov 2026 issues.
TRREB_URL = "https://trreb.ca/wp-content/files/market-stats/market-watch/mw{yymm}.pdf"
MARKET_TYPES = {"all": 2, "detached": 6, "semi-detached": 8,
                "townhouse": 10, "condo-townhouse": 12,
                "condo-apartment": 14, "link": 16}


def _pdf_objects(d):
    objs = {}
    for m in re.finditer(rb'(?:^|[\r\n])(\d+)\s+0\s+obj\b', d):
        num, start = int(m.group(1)), m.end()
        body = d[start:d.find(b'endobj', start)]
        si = body.find(b'stream')
        if si < 0:
            objs[num] = (body, None); continue
        s = si + 6
        if body[s:s+2] == b'\r\n': s += 2
        elif body[s:s+1] in (b'\r', b'\n'): s += 1
        stream = body[s:body.rfind(b'endstream')].rstrip(b'\r\n')
        if b'FlateDecode' in body[:si]:
            try: stream = zlib.decompress(stream)
            except zlib.error: stream = None
        objs[num] = (body[:si], stream)
    extra = {}
    for dictb, stream in list(objs.values()):
        if stream and b'/ObjStm' in dictb:
            first = int(re.search(rb'/First\s+(\d+)', dictb).group(1))
            head = stream[:first].split()
            pairs = [(int(head[i]), int(head[i+1])) for i in range(0, len(head), 2)]
            for i, (onum, off) in enumerate(pairs):
                nxt = pairs[i+1][1] if i+1 < len(pairs) else len(stream) - first
                extra[onum] = (stream[first+off:first+nxt], None)
    objs.update(extra)
    return objs


def _parse_cmap(stream):
    m = {}
    if not stream:
        return m
    for block in re.findall(rb'beginbfchar(.*?)endbfchar', stream, re.S):
        for a, b in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>', block):
            m[int(a, 16)] = bytes.fromhex(b.decode()).decode('utf-16-be', 'replace')
    for block in re.findall(rb'beginbfrange(.*?)endbfrange', stream, re.S):
        for a, b, c in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>', block):
            for i in range(int(b, 16) - int(a, 16) + 1):
                m[int(a, 16) + i] = chr(int(c, 16) + i)
        for a, b, arr in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]', block, re.S):
            for i, v in enumerate(re.findall(rb'<([0-9A-Fa-f]+)>', arr)):
                m[int(a, 16) + i] = bytes.fromhex(v.decode()).decode('utf-16-be', 'replace')
    return m


def pdf_page_texts(d):
    """Extract text per page, stdlib only (FlateDecode + ToUnicode CMaps)."""
    objs = _pdf_objects(d)
    font_cmap = {}
    for num, (dictb, _) in objs.items():
        tu = re.search(rb'/ToUnicode\s+(\d+)\s+0\s+R', dictb)
        if tu and int(tu.group(1)) in objs:
            font_cmap[num] = _parse_cmap(objs[int(tu.group(1))][1])
    def walk(num):
        dictb = objs[num][0]
        if re.search(rb'/Type\s*/Page\b', dictb):
            return [num]
        k = re.search(rb'/Kids\s*\[(.*?)\]', dictb, re.S)
        out = []
        if k:
            for x in re.findall(rb'(\d+)\s+0\s+R', k.group(1)):
                out += walk(int(x))
        return out
    root = None
    for dictb, _ in objs.values():
        if re.search(rb'/Type\s*/Catalog\b', dictb):
            mm = re.search(rb'/Pages\s+(\d+)\s+0\s+R', dictb)
            if mm: root = int(mm.group(1))
    if root is None:
        raise RuntimeError("PDF has no page tree; layout may have changed")
    pages = []
    for pnum in walk(root):
        dictb = objs[pnum][0]
        res = dictb
        rm = re.search(rb'/Resources\s+(\d+)\s+0\s+R', dictb)
        if rm: res = objs[int(rm.group(1))][0]
        fonts = {n.decode(): int(r) for n, r in
                 re.findall(rb'/([A-Za-z0-9_]+)\s+(\d+)\s+0\s+R', res)
                 if int(r) in font_cmap}
        streams = []
        cont = re.search(rb'/Contents\s+(\d+)\s+0\s+R', dictb)
        if cont:
            streams = [objs[int(cont.group(1))][1]]
        else:
            cm = re.search(rb'/Contents\s*\[(.*?)\]', dictb, re.S)
            if cm:
                streams = [objs[int(x)][1] for x in re.findall(rb'(\d+)\s+0\s+R', cm.group(1))]
        parts, cur = [], None
        for st in streams:
            if not st: continue
            for tok in re.finditer(
                    rb'/([A-Za-z0-9_]+)\s+[\d.]+\s+Tf|\[(.*?)\]\s*TJ|<([0-9A-Fa-f]+)>\s*Tj',
                    st, re.S):
                g = tok.groups()
                if g[0]:
                    cur = g[0].decode()
                else:
                    cmap = font_cmap.get(fonts.get(cur), {})
                    hexes = (re.findall(rb'<([0-9A-Fa-f]+)>', g[1])
                             if g[1] is not None else [g[2]])
                    for hx in hexes:
                        b = bytes.fromhex(hx.decode())
                        for i in range(0, len(b) - 1, 2):
                            parts.append(cmap.get(int.from_bytes(b[i:i+2], 'big'), ''))
        pages.append(''.join(parts))
    return pages


def parse_market_row(page_text, municipality):
    """'Markham87$121,711,623$1,398,984$1,300,000173...' -> dict or None."""
    name = re.escape(municipality)
    money_re = r'(\d{1,3}(?:,\d{3})+)'
    m = re.search(name + r'([\d,]+)\$' + money_re + r'\$' + money_re +
                  r'\$' + money_re, page_text)
    if m:
        sales, vol, avg, med = (int(x.replace(',', '')) for x in m.groups())
        return {"sales": sales, "dollar_volume": vol,
                "average_price": avg, "median_price": med}
    if re.search(name + r'0{2,}', page_text):
        return {"sales": 0, "dollar_volume": 0,
                "average_price": None, "median_price": None}
    return None


def _month_shift(y, m, delta):
    t = y * 12 + (m - 1) + delta
    return t // 12, t % 12 + 1


def market_watch_pdf(year, month):
    """Download (cached permanently; monthly issue) one Market Watch PDF."""
    yymm = f"{year % 100:02d}{month:02d}"
    cache = CACHE / "trreb"
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"mw{yymm}.pdf"
    if f.exists() and f.stat().st_size > 100_000:
        return f.read_bytes(), TRREB_URL.format(yymm=yymm)
    url = TRREB_URL.format(yymm=yymm)
    try:
        data = fetch(url, timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None, url
        raise
    if not data.startswith(b'%PDF'):
        return None, url
    f.write_bytes(data)
    return data, url


def market(municipality, home_type="detached", months=3, today=None):
    """Recent-month municipal stats from TRREB Market Watch PDFs."""
    if home_type not in MARKET_TYPES:
        raise ValueError(f"type must be one of {', '.join(MARKET_TYPES)}")
    today = today or date.today()
    # Latest issue is for last month, published early this month; probe back.
    y, m = _month_shift(today.year, today.month, -1)
    found = []
    for _ in range(months + 3):
        if len(found) >= months:
            break
        data, url = market_watch_pdf(y, m)
        if data:
            found.append((y, m, data, url))
        y, m = _month_shift(y, m, -1)
    if not found:
        raise RuntimeError("no TRREB Market Watch PDF found for recent months; "
                           "URL pattern may have changed")
    rows = []
    for y, m, data, url in reversed(found):
        pages = pdf_page_texts(data)
        idx = MARKET_TYPES[home_type]
        row = None
        for pi in (idx, idx + 1):  # area page, then Toronto-district page
            if pi < len(pages) and 'Sales Dollar Volume' in pages[pi]:
                row = parse_market_row(pages[pi], municipality)
                if row:
                    break
        if row is None:
            raise RuntimeError(
                f"{municipality!r} not found in {y}-{m:02d} Market Watch "
                f"{home_type} table; check spelling (e.g. Markham, "
                f"Richmond Hill, Toronto W01) or PDF layout changed")
        rows.append({"month": f"{y}-{m:02d}", **row, "source_url": url})
    tot_sales = sum(r["sales"] for r in rows)
    weighted = (sum(r["sales"] * r["average_price"] for r in rows
                    if r["average_price"]) / tot_sales) if tot_sales else None
    return {"municipality": municipality, "type": home_type, "months": rows,
            "total_sales": tot_sales, "weighted_average_price": weighted,
            "source": "TRREB Market Watch (copyright Toronto Regional Real "
                      "Estate Board; aggregate stats as published)"}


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
    mk = sub.add_parser("market"); mk.add_argument("municipality")
    mk.add_argument("type", nargs="?", default="detached", choices=list(MARKET_TYPES))
    mk.add_argument("months", type=int, nargs="?", default=3)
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
    elif a.cmd == "market":
        result = market(a.municipality, a.type, a.months)

    if a.json:
        print(json.dumps(result, indent=2))
    elif a.cmd == "market":
        print(f"{result['municipality']} — {result['type']}")
        for r in result["months"]:
            avg = money(r["average_price"]) if r["average_price"] else "n/a"
            med = money(r["median_price"]) if r["median_price"] else "n/a"
            print(f"{r['month']}: {r['sales']} sales, average {avg}, median {med}")
        if result["weighted_average_price"]:
            print(f"weighted average ({result['total_sales']} sales): "
                  f"{money(result['weighted_average_price'])}")
        print(result["source"])
        print(DISCLAIMER)
    else:
        for k, v in result.items():
            if isinstance(v, float):
                v = money(v) if v > 1000 else f"{v:,.2f}"
            print(f"{k}: {v}")
        print(DISCLAIMER)
    return 0


if __name__ == "__main__":
    sys.exit(main())
