import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "bin"))
import metrolinx as m

# Fixtures follow the official API help sample shapes
# (api.openmetrolinx.com/OpenDataAPI/Help), with realistic values.
NEXT = {"Metadata": {"ErrorCode": "0"}, "NextService": {"Lines": [
    {"StopCode": "MR", "LineCode": "ST", "LineName": "Stouffville",
     "DirectionName": "Southbound", "ScheduledDepartureTime": "2026-12-21 08:23:00",
     "ComputedDepartureTime": "2026-12-21 08:27:00", "DepartureStatus": "Delayed",
     "ScheduledPlatform": "1", "ActualPlatform": "1", "TripNumber": "7428"}]}}
ALERTS = {"Messages": {"Message": [
    {"PostedDateTime": "2026-12-21 07:00:00", "SubjectEnglish": "Stouffville delay",
     "BodyEnglish": "Signal issue at Kennedy.", "Lines": [{"Code": "ST"}]},
    {"PostedDateTime": "2026-12-21 07:05:00", "SubjectEnglish": "Lakeshore notice",
     "BodyEnglish": "Planned work.", "Lines": [{"Code": "LE"}]}]}}
EXC = {"Trip": [{"TripNumber": "7428", "TripName": "Markham to Union",
                 "IsCancelled": "false",
                 "Stop": [{"Name": "Kennedy", "Code": "KE", "IsCancelled": "true"}]}]}
UNION = {"AllDepartures": {"Trip": [
    {"Time": "17:15", "Service": "Stouffville", "TripNumber": "7428", "Platform": "13"},
    {"Time": "17:20", "Service": "Lakeshore East", "TripNumber": "901", "Platform": "5"}]}}
STOPS = {"Stops": {"Stop": [{"Code": "MR", "StopName": "Markham GO"},
                            {"Code": "MK", "StopName": "Milliken GO"},
                            {"Code": "UN", "StopName": "Union Station GO"}]}}

class TestFormatters(unittest.TestCase):
    def test_next_service_prefers_computed(self):
        out = m.fmt_next_service(NEXT)
        self.assertIn("08:27", out); self.assertIn("Stouffville", out)
        self.assertIn("platform 1", out)
    def test_next_service_empty(self):
        self.assertIn("No upcoming", m.fmt_next_service({"NextService": {"Lines": []}}))
    def test_alerts_filter_by_line(self):
        out = m.fmt_alerts(ALERTS, line="ST")
        self.assertIn("Stouffville delay", out); self.assertNotIn("Lakeshore", out)
    def test_exceptions_cancelled_stop(self):
        self.assertIn("Kennedy", m.fmt_exceptions(EXC))
    def test_union_filter(self):
        out = m.fmt_union(UNION, service="Stouffville")
        self.assertIn("7428", out); self.assertNotIn("901", out)
    def test_stop_search_name_and_code(self):
        self.assertEqual(m.search_stops(STOPS, "markham")[0]["Code"], "MR")
        self.assertEqual(m.search_stops(STOPS, "un")[0]["StopName"], "Union Station GO")
    def test_single_object_not_list(self):
        # API sometimes returns a lone object instead of a 1-element list
        data = {"NextService": {"Lines": NEXT["NextService"]["Lines"][0]}}
        self.assertIn("Stouffville", m.fmt_next_service(data))
    def test_known_markham_code(self):
        self.assertEqual(m.KNOWN_STOPS["MR"], "Markham GO")
        self.assertEqual(m.KNOWN_STOPS["MK"], "Milliken GO")  # not Markham

class TestFetch(unittest.TestCase):
    def test_cache_and_error_code(self):
        import tempfile, os
        m.CACHE_DIR = Path(tempfile.mkdtemp())
        calls = []
        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self): return json.dumps(NEXT).encode()
        os.environ["METROLINX_API_KEY"] = "test-key-not-real"
        try:
            opener = lambda req, timeout=30: (calls.append(req.full_url), Resp())[1]
            d1 = m.fetch("api/V1/Stop/NextService/MR", 60, opener=opener)
            d2 = m.fetch("api/V1/Stop/NextService/MR", 60, opener=opener)
            self.assertEqual(len(calls), 1)  # second served from cache
            self.assertIn("key=test-key-not-real", calls[0])
            self.assertEqual(d1, d2)
        finally:
            del os.environ["METROLINX_API_KEY"]

if __name__ == "__main__":
    unittest.main()
