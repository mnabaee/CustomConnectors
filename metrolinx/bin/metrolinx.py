#!/usr/bin/env python3
"""Metrolinx (GO Transit / UP Express) Open Data API command-line helper.

Read-only. Set METROLINX_API_KEY to your own Metrolinx access key.
Never commit a key.

Contains information licensed under the Open Government Licence -
Ontario - Metrolinx. Not affiliated with Metrolinx or GO Transit.
"""
from __future__ import annotations
import argparse, hashlib, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

BASE = "https://api.openmetrolinx.com/OpenDataAPI"
HOST = "api.openmetrolinx.com"
CACHE_DIR = Path(os.environ.get("METROLINX_CACHE_DIR", Path.home() / ".cache" / "metrolinx-connector"))
# Metrolinx publishes no numeric quota and disables keys for extensive
# calls, so cache aggressively and never poll faster than these TTLs.
TTL = {"next-service": 60, "alerts": 300, "exceptions": 300,
       "union-departures": 60, "stops": 86400, "stop-details": 86400}
ENDPOINTS = {
    "next-service": "api/V1/Stop/NextService/{stop}",
    "alerts": "api/V1/ServiceUpdate/ServiceAlert/All",
    "exceptions": "api/V1/ServiceUpdate/Exceptions/{kind}",
    "union-departures": "api/V1/ServiceUpdate/UnionDepartures/All",
    "stops": "api/V1/Stop/All",
    "stop-details": "api/V1/Stop/Details/{stop}",
}
# Verified GO station codes (Wikipedia/GO station pages, Dec 2026).
KNOWN_STOPS = {"MR": "Markham GO", "UN": "Union Station GO",
               "UI": "Unionville GO", "MK": "Milliken GO",
               "MJ": "Mount Joy GO", "KE": "Kennedy GO", "AG": "Agincourt GO"}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")

def build_url(path: str) -> str:
    env_key = os.environ.get("METROLINX_API_KEY", "").strip()
    if not env_key:
        raise SystemExit("No METROLINX_API_KEY set. Register for a free key at "
                         "https://api.openmetrolinx.com/OpenDataAPI (manual approval, "
                         "up to 10 business days), then set METROLINX_API_KEY.")
    return f"{BASE}/{path}?" + urllib.parse.urlencode({"key": env_key})

def fetch(path: str, ttl: int, no_cache: bool = False, opener=None) -> dict:
    cache_file = CACHE_DIR / (hashlib.sha256(path.encode()).hexdigest()[:24] + ".json")
    if not no_cache and cache_file.exists() and time.time() - cache_file.stat().st_mtime < ttl:
        return json.loads(cache_file.read_text())
    req = urllib.request.Request(build_url(path), headers={"Accept": "application/json"})
    open_fn = opener or urllib.request.build_opener(NoRedirect()).open
    try:
        with open_fn(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        hint = {401: "key rejected or not yet approved", 403: "key lacks this capability or was disabled for extensive calls",
                429: "rate limited, wait before retrying"}.get(e.code, "")
        raise SystemExit(f"Metrolinx API HTTP {e.code} for {path}. {hint}".strip()) from e
    except urllib.error.URLError as e:
        raise SystemExit(f"Network error calling Metrolinx API: {e.reason}") from e
    meta = data.get("Metadata") or {}
    if str(meta.get("ErrorCode", "0")) not in ("0", "", "None"):
        raise SystemExit(f"Metrolinx API error {meta.get('ErrorCode')}: {meta.get('ErrorMessage')}")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(data))
    return data

def as_list(v):
    if v is None: return []
    return v if isinstance(v, list) else [v]

# --- formatters (pure, unit-tested against API help samples) ---
def fmt_next_service(data: dict) -> str:
    lines = as_list((data.get("NextService") or {}).get("Lines"))
    if not lines: return "No upcoming service returned for this stop."
    out = []
    for l in lines:
        when = l.get("ComputedDepartureTime") or l.get("ScheduledDepartureTime") or "?"
        plat = l.get("ActualPlatform") or l.get("ScheduledPlatform") or "TBA"
        out.append(f"{when}  {l.get('LineName','')} {l.get('DirectionName','')} "
                   f"trip {l.get('TripNumber','')} platform {plat} status {l.get('DepartureStatus','')}".rstrip())
    return "\n".join(out)

def fmt_alerts(data: dict, line: str | None = None) -> str:
    msgs = as_list((data.get("Messages") or {}).get("Message"))
    if line:
        msgs = [m for m in msgs if line.upper() in
                [str(x.get("Code", "")).upper() for x in as_list(m.get("Lines"))]]
    if not msgs: return "No service alerts."
    return "\n\n".join(f"[{m.get('PostedDateTime','')}] {m.get('SubjectEnglish','')}\n{m.get('BodyEnglish','')}".strip()
                       for m in msgs)

def fmt_exceptions(data: dict) -> str:
    trips = as_list(data.get("Trip"))
    if not trips: return "No schedule exceptions."
    out = []
    for t in trips:
        cancelled = [s.get("Name", s.get("Code", "?")) for s in as_list(t.get("Stop"))
                     if str(s.get("IsCancelled", "")).lower() in ("true", "1", "y")]
        out.append(f"Trip {t.get('TripNumber','')} {t.get('TripName','')} "
                   f"cancelled={t.get('IsCancelled','')}" +
                   (f" stops not served: {', '.join(cancelled)}" if cancelled else ""))
    return "\n".join(out)

def fmt_union(data: dict, service: str | None = None) -> str:
    trips = as_list((data.get("AllDepartures") or {}).get("Trip"))
    if service:
        trips = [t for t in trips if service.lower() in str(t.get("Service", "")).lower()]
    if not trips: return "No Union departures returned."
    return "\n".join(f"{t.get('Time','?')}  {t.get('Service','')} trip {t.get('TripNumber','')} "
                     f"platform {t.get('Platform','TBA')} {t.get('Info','')}".rstrip() for t in trips)

def search_stops(data: dict, query: str) -> list[dict]:
    stops = as_list((data.get("Stops") or {}).get("Stop") or data.get("Stop"))
    q = query.lower()
    return [s for s in stops if q in str(s.get("StopName", s.get("Name", ""))).lower()
            or q == str(s.get("Code", "")).lower()]

def fmt_stops(stops: list[dict]) -> str:
    if not stops: return "No stops matched."
    return "\n".join(f"{s.get('Code','?')}  {s.get('StopName', s.get('Name',''))}" for s in stops)

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="GO Transit / Metrolinx Open Data (read-only)")
    p.add_argument("--json", action="store_true", help="raw JSON output")
    p.add_argument("--no-cache", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    ns = sub.add_parser("next-service"); ns.add_argument("stop", nargs="?", default=os.environ.get("METROLINX_DEFAULT_STOP", "MR"),
                        help="stop code (default: $METROLINX_DEFAULT_STOP or MR, Markham GO)")
    al = sub.add_parser("alerts"); al.add_argument("--line", help="filter by line code, e.g. ST")
    ex = sub.add_parser("exceptions"); ex.add_argument("--kind", default="Train",
                        choices=["Train", "Bus", "All"])
    ud = sub.add_parser("union-departures"); ud.add_argument("--service", help="filter, e.g. Stouffville")
    st = sub.add_parser("stops"); st.add_argument("query", help="name fragment or code")
    sd = sub.add_parser("stop-details"); sd.add_argument("stop")
    a = p.parse_args(argv)
    if a.cmd == "next-service":
        data = fetch(ENDPOINTS[a.cmd].format(stop=a.stop.upper()), TTL[a.cmd], a.no_cache)
        print(json.dumps(data, indent=2) if a.json else fmt_next_service(data))
    elif a.cmd == "alerts":
        data = fetch(ENDPOINTS[a.cmd], TTL[a.cmd], a.no_cache)
        print(json.dumps(data, indent=2) if a.json else fmt_alerts(data, a.line))
    elif a.cmd == "exceptions":
        data = fetch(ENDPOINTS[a.cmd].format(kind=a.kind), TTL[a.cmd], a.no_cache)
        print(json.dumps(data, indent=2) if a.json else fmt_exceptions(data))
    elif a.cmd == "union-departures":
        data = fetch(ENDPOINTS[a.cmd], TTL[a.cmd], a.no_cache)
        print(json.dumps(data, indent=2) if a.json else fmt_union(data, a.service))
    elif a.cmd == "stops":
        data = fetch(ENDPOINTS[a.cmd], TTL[a.cmd], a.no_cache)
        found = search_stops(data, a.query)
        print(json.dumps(found, indent=2) if a.json else fmt_stops(found))
    elif a.cmd == "stop-details":
        data = fetch(ENDPOINTS[a.cmd].format(stop=a.stop.upper()), TTL[a.cmd], a.no_cache)
        print(json.dumps(data, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
