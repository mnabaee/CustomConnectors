import io, sys, unittest, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "bin"))
import housing as h

class Calculators(unittest.TestCase):
    def test_ltt_ontario_1m(self):
        self.assertEqual(h.land_transfer_tax(1_000_000)["total"], 16475)
    def test_ltt_toronto_first_time(self):
        r = h.land_transfer_tax(1_000_000, toronto=True, first_time=True)
        self.assertEqual((r["first_time_rebate"], r["total"]), (8475, 24475))
    def test_ltt_small(self):
        self.assertAlmostEqual(h.land_transfer_tax(400_000)["total"], 4475)
    def test_min_down(self):
        self.assertEqual(h.min_down_payment(500_000), 25_000)
        self.assertEqual(h.min_down_payment(1_000_000), 75_000)
        self.assertEqual(h.min_down_payment(2_000_000), 400_000)
    def test_cmhc(self):
        self.assertEqual(h.cmhc_premium_rate(5), 4.00)
        self.assertEqual(h.cmhc_premium_rate(19.9), 2.80)
        self.assertEqual(h.cmhc_premium_rate(20), 0.0)
    def test_payment_known(self):
        # $800k, 4.5%, 25y, semi-annual compounding -> ~$4,428/mo
        self.assertAlmostEqual(h.mortgage_payment(800_000, 4.5, 25), 4428, delta=2)
    def test_stress_floor(self):
        self.assertEqual(h.mortgage(500_000, 20, 3.0)["stress_rate_pct"], 5.25)
        self.assertEqual(h.mortgage(500_000, 20, 4.5)["stress_rate_pct"], 6.5)

def fixture_xlsx():
    shared = ('<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/'
              'spreadsheetml/2006/main"><si><t>Date</t></si>'
              '<si><t>Composite_HPI</t></si><si><t>Composite_Benchmark</t></si></sst>')
    wb = ('<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/'
          'spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/'
          'officeDocument/2006/relationships"><sheets>'
          '<sheet name="TESTVILLE" sheetId="1" r:id="rId1"/></sheets></workbook>')
    rels = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
            'package/2006/relationships"><Relationship Id="rId1" '
            'Type="x" Target="worksheets/sheet1.xml"/></Relationships>')
    rows = "".join(
        f'<row><c r="A{i}" ><v>{45658 + 30*i}</v></c>'
        f'<c r="B{i}"><v>{200+i}</v></c><c r="C{i}"><v>{500000+1000*i}</v></c></row>'
        for i in range(2, 16))
    sheet = ('<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/'
             'spreadsheetml/2006/main"><sheetData>'
             '<row><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
             f'<c r="C1" t="s"><v>2</v></c></row>{rows}</sheetData></worksheet>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", shared)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()

class Parser(unittest.TestCase):
    def test_sheet_and_series(self):
        data = fixture_xlsx()
        self.assertEqual(h.sheet_names(data), ["TESTVILLE"])
        series = h.benchmark_series(h.parse_xlsx_sheet(data, "testville"))
        self.assertEqual(len(series), 14)
        self.assertEqual(series[-1][1], 515000.0)
        self.assertRegex(series[0][0], r"^\d{4}-\d{2}$")
    def test_zip_url(self):
        html = '<a href="https://www.crea.ca/files/MLS_HPI_DEC15-EN.zip">x</a>'
        self.assertTrue(h.find_hpi_zip_url(html).endswith(".zip"))

class MarketWatch(unittest.TestCase):
    # Fixture text as extracted from the real Nov 2026 Market Watch PDF
    # detached table (Markham row), verified Dec 20, 2026.
    PAGE = ("AreaDerivedSales Dollar Volume Average Price Median Price New "
            "Listings Active Listings Avg. SP/LP Avg. LDOM York Region"
            "Markham87$121,711,623$1,398,984$1,300,00017340197%29"
            "Newmarket35$37,186,365$1,062,468$1,040,0008516697%25"
            "King000")
    def test_parse_row(self):
        r = h.parse_market_row(self.PAGE, "Markham")
        self.assertEqual(r, {"sales": 87, "dollar_volume": 121711623,
                             "average_price": 1398984, "median_price": 1300000})
    def test_parse_zero_and_missing(self):
        self.assertEqual(h.parse_market_row(self.PAGE, "King")["sales"], 0)
        self.assertIsNone(h.parse_market_row(self.PAGE, "Nowhere"))
    def test_cmap(self):
        cmap = h._parse_cmap(b"1 beginbfchar\n<0003> <0020>\nendbfchar\n"
                             b"1 beginbfrange\n<0013> <0015> <0030>\nendbfrange")
        self.assertEqual(cmap[3], " ")
        self.assertEqual(cmap[0x14], "1")
    def test_month_shift(self):
        self.assertEqual(h._month_shift(2026, 1, -1), (2025, 12))
        self.assertEqual(h._month_shift(2026, 11, -2), (2026, 9))

if __name__ == "__main__":
    unittest.main()
