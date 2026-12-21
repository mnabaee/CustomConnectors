#!/usr/bin/env python3
"""Tests for rial_rates.py with mocked NerkhAra responses (shapes captured
from the live API, Dec 2026)."""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import rial_rates as rr

CAD_ITEM = {
    "id": "cad", "family": "currency",
    "name": {"en": "Canadian dollar", "fa": "دلار کانادا"},
    "unit": "IRT", "price": 200503.0, "price_irt": None,
    "change_pct": 0.3, "low_24h": None, "high_24h": None,
    "spread_pct": None, "sources": None, "method": "derived",
    "as_of": None, "updated_utc": "2026-12-21T01:01:48", "stale": False,
}
USD_ITEM = dict(CAD_ITEM, id="usd", price=289045.0, change_pct=0.24,
                low_24h=286500.0, high_24h=290700.0, method="average")
CENTRE_ITEM = dict(CAD_ITEM, id="usd-exchange-centre", price=203958.0,
                   change_pct=None, method="published", as_of="2026-12-20")
HISTORY = {
    "id": "cad", "unit": "toman",
    "points": [["2026-12-18", 198000.0], ["2026-12-19", 199500.0],
               ["2026-12-20", 200503.0]],
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FakeOpener:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def open(self, request, timeout=None):
        url = request.full_url
        self.calls.append(url)
        for suffix, payload in self.routes.items():
            if url.endswith(suffix):
                if isinstance(payload, Exception):
                    raise payload
                return FakeResponse(json.dumps(payload).encode())
        raise urllib.error.HTTPError(url, 404, "not found", None, None)


def opener():
    return FakeOpener({
        "latest/cad.json": {"item": CAD_ITEM},
        "latest/usd.json": {"item": USD_ITEM},
        "latest/usd-exchange-centre.json": {"item": CENTRE_ITEM},
        "history/cad.json": HISTORY,
    })


class TestRates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["RIAL_RATES_CACHE_DIR"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("RIAL_RATES_CACHE_DIR", None)
        self.tmp.cleanup()

    def test_rate_toman_and_rial(self):
        item = rr.fetch_rate("cad", opener=opener(), use_cache=False)
        s = rr.rate_summary(item)
        self.assertEqual(s["price_toman"], 200503.0)
        self.assertEqual(s["price_rial"], 2005030.0)
        text = rr.format_rate(s)
        self.assertIn("200,503 toman", text)
        self.assertIn("2,005,030 rial", text)
        self.assertIn("NerkhAra", text)
        self.assertIn("Not financial advice", text)

    def test_convert_with_spread(self):
        result = rr.convert(1000, CAD_ITEM, spread_pct=1.0)
        self.assertAlmostEqual(result["result_toman"], 1000 * 200503 * 0.99)
        self.assertAlmostEqual(result["result_rial"], result["result_toman"] * 10)
        self.assertIn("spread", rr.format_convert(result))

    def test_history_summary(self):
        s = rr.history_summary(HISTORY, days=2)
        self.assertEqual(s["days"], 2)
        self.assertEqual(s["min_toman"], 199500.0)
        self.assertAlmostEqual(s["change_pct"], (200503 / 199500 - 1) * 100)

    def test_compare_gap(self):
        result = rr.compare_summary(USD_ITEM, CENTRE_ITEM)
        self.assertAlmostEqual(result["gap_pct"], (289045 / 203958 - 1) * 100)
        self.assertGreater(result["gap_pct"], 40)
        self.assertIn("not what exchange", rr.format_compare(result))

    def test_stale_warning(self):
        s = rr.rate_summary(dict(CAD_ITEM, stale=True))
        self.assertIn("stale", rr.format_rate(s))

    def test_unknown_id_404(self):
        with self.assertRaises(rr.RialRatesError):
            rr.fetch_rate("zzz", opener=opener(), use_cache=False)

    def test_cache_avoids_second_call(self):
        op = opener()
        rr.fetch_rate("cad", opener=op, use_cache=True)
        rr.fetch_rate("cad", opener=op, use_cache=True)
        self.assertEqual(len(op.calls), 1)

    def test_main_rate_json(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = rr.main(["--json", "--no-cache", "rate", "cad"], opener=opener())
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["price_toman"], 200503.0)

    def test_main_compare(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = rr.main(["--no-cache", "compare"], opener=opener())
        self.assertEqual(code, 0)
        self.assertIn("Gap:", out.getvalue())


if __name__ == "__main__":
    unittest.main()
