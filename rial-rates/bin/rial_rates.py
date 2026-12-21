#!/usr/bin/env python3
"""Iranian rial exchange rates (Tehran free market) via the NerkhAra API.

Read-only, no API key. Data: NerkhAra (https://nerkhara.com), rebuilt every
ten minutes; this tool caches responses locally for ten minutes to match.

Commands:
  rate [cad|usd|eur|...]        current free-market rate (default cad)
  convert <amount> <from> [spread%]   e.g. convert 1000 cad 1
  history <pair> [days]         daily points, min/max/change (default 30)
  compare                       free-market USD vs exchange-centre rate

Add --json to any command for machine-readable output, --no-cache to bypass
the local cache.

Information only: Tehran free-market indicative rates, not the Central Bank
official rate and not a quote to trade on. Exchange shops' buy/sell rates
differ. Not financial advice.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API_BASE = "https://nerkhara.com/api/v1"
USER_AGENT = "rial-rates/0.1 (+https://nerkhara.com/en/api/)"
CACHE_TTL_SECONDS = 600  # upstream rebuilds every 10 minutes
ATTRIBUTION = "Source: NerkhAra (https://nerkhara.com)"
DISCLAIMER = (
    "Tehran free-market indicative rate, not the Central Bank official rate "
    "and not a quote to trade on. Exchange shops' buy/sell rates differ. "
    "Not financial advice."
)
# Currencies this tool documents; the API carries many more ids, and any
# lowercase id the API knows is accepted.
KNOWN_IDS = ["cad", "usd", "eur", "gbp", "aed", "try", "aud", "chf"]


class RialRatesError(Exception):
    pass


def cache_dir():
    override = os.environ.get("RIAL_RATES_CACHE_DIR")
    if override:
        return Path(override)
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "rial-rates"


def _cache_path(url):
    name = url.replace("https://", "").replace("/", "_")
    return cache_dir() / name


def fetch_json(url, opener=None, use_cache=True, now=None):
    """GET JSON with a 10-minute on-disk cache. opener is injectable for tests."""
    now = time.time() if now is None else now
    path = _cache_path(url)
    if use_cache and path.exists():
        try:
            if now - path.stat().st_mtime < CACHE_TTL_SECONDS:
                return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass  # corrupt cache: fall through to network
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    open_fn = opener.open if opener is not None else urllib.request.urlopen
    try:
        with open_fn(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise RialRatesError(
                f"Unknown rate id (404 from {url}). "
                f"Known ids include: {', '.join(KNOWN_IDS)}. "
                "Full list: https://nerkhara.com/en/api/"
            ) from exc
        if exc.code == 429:
            raise RialRatesError(
                "Rate limited by NerkhAra (429). Wait a minute and retry; "
                "rates only change every ten minutes."
            ) from exc
        raise RialRatesError(f"NerkhAra API error: HTTP {exc.code} for {url}") from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise RialRatesError(f"Could not reach NerkhAra API ({url}): {exc}") from exc
    if use_cache:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload), encoding="utf-8")
        except OSError:
            pass  # cache is best-effort
    return payload


def fetch_rate(rate_id, opener=None, use_cache=True):
    payload = fetch_json(
        f"{API_BASE}/latest/{rate_id}.json", opener=opener, use_cache=use_cache
    )
    item = payload.get("item")
    if not item or item.get("price") is None:
        raise RialRatesError(f"No price in NerkhAra response for '{rate_id}'.")
    return item


def fetch_history(rate_id, opener=None, use_cache=True):
    payload = fetch_json(
        f"{API_BASE}/history/{rate_id}.json", opener=opener, use_cache=use_cache
    )
    points = payload.get("points")
    if not points:
        raise RialRatesError(f"No history points for '{rate_id}'.")
    return payload


def fmt(value):
    """Thousands-separated, no trailing .0"""
    if value is None:
        return "n/a"
    if float(value) == int(value):
        return f"{int(value):,}"
    return f"{value:,.2f}"


def rate_summary(item):
    """Normalized view: price is in toman (IRT); rial = toman x 10."""
    price_toman = float(item["price"])
    return {
        "id": item["id"],
        "name_en": (item.get("name") or {}).get("en", item["id"]),
        "name_fa": (item.get("name") or {}).get("fa"),
        "price_toman": price_toman,
        "price_rial": price_toman * 10,
        "change_pct_24h": item.get("change_pct"),
        "low_24h_toman": item.get("low_24h"),
        "high_24h_toman": item.get("high_24h"),
        "method": item.get("method"),
        "sources": item.get("sources"),
        "spread_pct": item.get("spread_pct"),
        "updated_utc": item.get("updated_utc"),
        "as_of": item.get("as_of"),
        "stale": bool(item.get("stale")),
        "source": "NerkhAra (https://nerkhara.com)",
        "disclaimer": DISCLAIMER,
    }


def format_rate(summary):
    lines = [
        f"1 {summary['id'].upper()} ({summary['name_en']}) = "
        f"{fmt(summary['price_toman'])} toman "
        f"({fmt(summary['price_rial'])} rial)"
    ]
    if summary["change_pct_24h"] is not None:
        lines.append(f"24h change: {summary['change_pct_24h']:+.2f}%")
    if summary["low_24h_toman"] is not None and summary["high_24h_toman"] is not None:
        lines.append(
            f"24h range: {fmt(summary['low_24h_toman'])}–"
            f"{fmt(summary['high_24h_toman'])} toman"
        )
    lines.append(f"Updated (UTC): {summary['updated_utc']}")
    if summary["as_of"]:
        lines.append(f"Figure describes: {summary['as_of']}")
    if summary["stale"]:
        lines.append("WARNING: source flags this rate as stale — treat as old.")
    lines.append(ATTRIBUTION)
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def convert(amount, item, spread_pct=0.0):
    """amount of foreign currency -> toman/rial, optionally less a spread."""
    summary = rate_summary(item)
    effective_toman = summary["price_toman"] * (1 - spread_pct / 100.0)
    return {
        "amount": amount,
        "from": summary["id"],
        "rate_toman": summary["price_toman"],
        "spread_pct": spread_pct,
        "effective_rate_toman": effective_toman,
        "result_toman": amount * effective_toman,
        "result_rial": amount * effective_toman * 10,
        "updated_utc": summary["updated_utc"],
        "stale": summary["stale"],
        "source": summary["source"],
        "disclaimer": DISCLAIMER,
    }


def format_convert(result):
    lines = [
        f"{fmt(result['amount'])} {result['from'].upper()} = "
        f"{fmt(result['result_toman'])} toman "
        f"({fmt(result['result_rial'])} rial)"
    ]
    if result["spread_pct"]:
        lines.append(
            f"At free-market {fmt(result['rate_toman'])} toman less "
            f"{result['spread_pct']}% spread "
            f"(effective {fmt(result['effective_rate_toman'])} toman)"
        )
    else:
        lines.append(f"At free-market {fmt(result['rate_toman'])} toman, before any shop spread/fees")
    lines.append(f"Updated (UTC): {result['updated_utc']}")
    if result["stale"]:
        lines.append("WARNING: source flags this rate as stale — treat as old.")
    lines.append(ATTRIBUTION)
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def history_summary(payload, days):
    points = payload["points"][-days:] if days > 0 else payload["points"]
    values = [float(p[1]) for p in points]
    first, last = values[0], values[-1]
    return {
        "id": payload.get("id"),
        "unit": payload.get("unit", "toman"),
        "days": len(points),
        "first_date": points[0][0],
        "last_date": points[-1][0],
        "first_toman": first,
        "last_toman": last,
        "min_toman": min(values),
        "max_toman": max(values),
        "change_pct": (last / first - 1) * 100 if first else None,
        "points": points,
        "source": "NerkhAra (https://nerkhara.com)",
        "disclaimer": DISCLAIMER,
    }


def format_history(summary):
    lines = [
        f"{summary['id'].upper()} history, last {summary['days']} days "
        f"({summary['first_date']} to {summary['last_date']}), daily mean, toman:",
        f"  first {fmt(summary['first_toman'])}  last {fmt(summary['last_toman'])}  "
        f"change {summary['change_pct']:+.2f}%",
        f"  min {fmt(summary['min_toman'])}  max {fmt(summary['max_toman'])}",
    ]
    for date, value in summary["points"][-7:]:
        lines.append(f"  {date}  {fmt(value)}")
    lines.append(ATTRIBUTION)
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def compare_summary(free_item, centre_item):
    free = rate_summary(free_item)
    centre = rate_summary(centre_item)
    gap_pct = (free["price_toman"] / centre["price_toman"] - 1) * 100
    return {
        "free_market_usd": free,
        "exchange_centre_usd": centre,
        "gap_pct": gap_pct,
        "note": (
            "The exchange-centre (official-channel) rate is not what exchange "
            "shops or the free market transact at. Google/XE-style rates track "
            "official figures and understate the free-market price by roughly "
            "this gap. Always check which rate a quote uses."
        ),
        "disclaimer": DISCLAIMER,
    }


def format_compare(result):
    free = result["free_market_usd"]
    centre = result["exchange_centre_usd"]
    lines = [
        f"USD free market (Tehran): {fmt(free['price_toman'])} toman "
        f"({fmt(free['price_rial'])} rial), updated {free['updated_utc']} UTC",
        f"USD exchange-centre transfer: {fmt(centre['price_toman'])} toman "
        f"({fmt(centre['price_rial'])} rial)"
        + (f", as of {centre['as_of']}" if centre["as_of"] else ""),
        f"Gap: free market is {result['gap_pct']:+.1f}% vs exchange-centre rate",
        result["note"],
        ATTRIBUTION,
        DISCLAIMER,
    ]
    return "\n".join(lines)


def main(argv=None, opener=None):
    parser = argparse.ArgumentParser(
        prog="rial_rates.py",
        description="Iranian rial free-market rates via NerkhAra (no key needed).",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--no-cache", action="store_true", help="bypass 10-minute cache")
    sub = parser.add_subparsers(dest="command", required=True)

    p_rate = sub.add_parser("rate", help="current rate, default cad")
    p_rate.add_argument("id", nargs="?", default="cad")

    p_conv = sub.add_parser("convert", help="convert amount, e.g. convert 1000 cad 1")
    p_conv.add_argument("amount", type=float)
    p_conv.add_argument("from_id")
    p_conv.add_argument("spread_pct", nargs="?", type=float, default=0.0,
                        help="optional shop spread %% to deduct")

    p_hist = sub.add_parser("history", help="daily history, e.g. history cad 30")
    p_hist.add_argument("id")
    p_hist.add_argument("days", nargs="?", type=int, default=30)

    sub.add_parser("compare", help="free-market USD vs exchange-centre rate")

    args = parser.parse_args(argv)
    use_cache = not args.no_cache
    try:
        if args.command == "rate":
            result = rate_summary(fetch_rate(args.id.lower(), opener, use_cache))
            text = format_rate(result)
        elif args.command == "convert":
            item = fetch_rate(args.from_id.lower(), opener, use_cache)
            result = convert(args.amount, item, args.spread_pct)
            text = format_convert(result)
        elif args.command == "history":
            payload = fetch_history(args.id.lower(), opener, use_cache)
            result = history_summary(payload, args.days)
            text = format_history(result)
        elif args.command == "compare":
            free = fetch_rate("usd", opener, use_cache)
            centre = fetch_rate("usd-exchange-centre", opener, use_cache)
            result = compare_summary(free, centre)
            text = format_compare(result)
    except RialRatesError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
