# GO Transit / Metrolinx Open Data connector

A small, read-only command-line helper for GO Transit and UP Express data
from the [Metrolinx Open Data API](https://api.openmetrolinx.com/OpenDataAPI/Help):
next departures from a stop, service alerts, schedule exceptions
(cancelled trips/stops), Union Station departures, and stop-code lookup.

Python 3, standard library only. No dependencies to install.

> **Unofficial.** Not affiliated with, endorsed by, or sponsored by
> Metrolinx or GO Transit. Contains information licensed under the
> Open Government Licence – Ontario – Metrolinx.

> **Status:** formatters and caching are unit-tested against fixtures
> shaped like the official API help samples. Live API behaviour is not
> yet verified end-to-end (pending access-key approval); see
> Limitations.

## Setup

1. Register for a free API access key at
   <https://api.openmetrolinx.com/OpenDataAPI>. Approval is manual and
   can take up to 10 business days. The key does not expire, but
   Metrolinx disables keys that make extensive calls. When registering,
   describe your intended use and request the data topics you need
   (e.g. Stop, ServiceUpdate, Schedule, Fares).
2. Set the key in your environment — never commit it:

   ```bash
   export METROLINX_API_KEY="your-access-key"
   ```

3. Optionally set a default stop for `next-service`:

   ```bash
   export METROLINX_DEFAULT_STOP="MR"   # example: Markham GO
   ```

## Usage

```bash
python3 bin/metrolinx.py next-service MR          # departures from a stop
python3 bin/metrolinx.py next-service             # uses $METROLINX_DEFAULT_STOP (or MR)
python3 bin/metrolinx.py alerts --line ST         # alerts filtered by line code
python3 bin/metrolinx.py exceptions --kind Train  # cancellations (Train|Bus|All)
python3 bin/metrolinx.py union-departures --service Stouffville
python3 bin/metrolinx.py stops Markham            # find a stop code
python3 bin/metrolinx.py stop-details MR          # stop details (raw JSON)
python3 bin/metrolinx.py --json next-service UN   # raw JSON output
```

Example stop codes: `MR` Markham GO, `UN` Union Station GO, `UI`
Unionville GO, `MK` Milliken GO, `MJ` Mount Joy GO, `KE` Kennedy GO,
`AG` Agincourt GO. Use the `stops` command to look up others.

Responses are cached locally under `~/.cache/metrolinx-connector/`
(override with `METROLINX_CACHE_DIR`): 60 s for departures, 300 s for
alerts and exceptions, 24 h for the stop list. Metrolinx publishes no
numeric quota and disables keys for extensive calling, so do not poll
faster than the cache TTLs. Use `--no-cache` sparingly.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Tests run against fixtures shaped like the official API help samples,
so no key is needed.

## Limitations

- Read-only; no fares, journey planning, GTFS-realtime, or occupancy yet.
- Live API responses are not yet verified; the `Stop/All` response
  shape is undocumented and the parser is best-effort. Verify on first
  live use and please report mismatches.
- Timestamps are passed through as the API returns them (local time).
- Per the Metrolinx API Access and Use Agreement: do not redistribute
  the data in your own API or feed, do not sell/lease the data, and do
  not use GO Transit / Metrolinx branding or imply this is an official
  product. Attribute the Open Government Licence – Ontario – Metrolinx
  when publishing derived work.

## Licence

Code: MIT — see [LICENSE](LICENSE).
Transit data: Open Government Licence – Ontario – Metrolinx.
