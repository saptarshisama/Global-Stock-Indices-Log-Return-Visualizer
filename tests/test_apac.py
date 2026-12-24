import json
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import apac_sectors
import webapp


class ApacTests(TestCase):
    def test_taiwan_profile_survives_world_bank_outage_and_respects_region(self):
        client = webapp.app.test_client()
        with patch.object(webapp, "_fetch_wdi_indicator", return_value=({}, False)):
            apac = client.get("/api/economy?region=apac&part=annual&refresh=1").json["economy"]
            emea = client.get("/api/economy?region=emea&part=annual&refresh=1").json["economy"]
        countries = {row["code"]: row for row in apac["countries"]}
        taiwan = countries["TWN"]
        self.assertEqual(taiwan["indicator_status"], "official_snapshot")
        self.assertEqual(taiwan["gdp_usd"], 924_172_000_000)
        self.assertEqual(taiwan["trade_balance_usd"], 178_450_000_000)
        self.assertEqual(taiwan["export_growth_pct"], 31.99)
        self.assertTrue(taiwan["sources"])
        self.assertIsNotNone(countries["NZL"]["gdp_usd"])
        self.assertNotIn("TWN", [row["code"] for row in emea["countries"]])

    def test_twse_uses_price_table_and_keeps_missing_industries_visible(self):
        index = "發行量加權股價指數"
        sector = apac_sectors.TWSE_INDUSTRIES[0][1]
        first = apac_sectors._parse_twse({"tables": [
            {"title": "報酬指數(臺灣證券交易所)", "data": [[index, "900"]]},
            {"title": "價格指數(臺灣證券交易所)", "data": [[index, "1,000"], [sector, "100"]]},
        ]})
        with patch.object(apac_sectors, "_twse_day", side_effect=lambda day:
                          first if day.day == 5 else {index: 1100, sector: 120}):
            report = apac_sectors.taiwan_report(date(2026, 1, 5), date(2026, 1, 6))
        self.assertAlmostEqual(report["local"], 10)
        self.assertAlmostEqual(report["rows"][0]["change"], 20)
        self.assertIsNone(report["rows"][1]["impact"])
        self.assertAlmostEqual(report["modeled"] + report["residual"], report["local"])

    def test_nzx_requires_both_session_dates_and_uses_gross_returns(self):
        history = {"NZ50": [
            {"id": "NZ50", "time": 1767571200, "value": 100},
            {"id": "NZ50", "time": 1767657600, "value": 105},
        ]}
        history["G35"] = [{"id": "G35", "time": 1767571200, "value": 100}]
        page_data = {"props": {"pageProps": {"indicesHistoricalData": history}}}
        page = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(page_data) + "</script>"
        with patch.object(apac_sectors, "_nzx_history", return_value=apac_sectors._parse_nzx(page)):
            report = apac_sectors.new_zealand_report(date(2026, 1, 5), date(2026, 1, 6))
        self.assertAlmostEqual(report["local"], 5)
        self.assertFalse(report["weighted"])
        self.assertTrue(all(row["change"] is None for row in report["rows"]))
