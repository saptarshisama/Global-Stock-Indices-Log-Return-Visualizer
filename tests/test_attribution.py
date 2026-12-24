from datetime import date
from unittest import TestCase
from unittest.mock import patch

import pandas as pd

import sectors
import webapp


class AttributionTests(TestCase):
    def test_currency_components_share_the_first_convertible_close(self):
        dates = pd.date_range("2026-01-05", periods=3)
        close = pd.Series([50.0, 100.0, 110.0], index=dates)
        fx = pd.Series([1.0, 0.9], index=dates[1:])
        market = {"Example": ("example", "Europe", "EUR", 1)}
        with patch.object(webapp.data, "_close_series", return_value=(close, None)):
            series, failures = webapp._fetch_parallel(market, "2026-01-05", "2026-01-08", {"EUR": fx})
        self.assertFalse(failures)
        result = series[0]
        breakdown = result.currency_breakdown
        self.assertEqual(result.index[0], dates[1])
        self.assertAlmostEqual(breakdown["local_return_pct"], 10)
        self.assertAlmostEqual(breakdown["fx_effect_pp"], -11)
        self.assertAlmostEqual(result.pct, -1)

    def test_sector_estimates_use_only_weights_dated_by_the_period_start(self):
        market = "S&P 500 (USA)"
        later_date = sectors.LATER_WEIGHTS[market][0]
        with patch.object(sectors, "_move", return_value=2.0):
            historical = sectors._sector_data(market, date(2024, 1, 3), date(2024, 6, 3))
            earlier = sectors._sector_data(market, date(2026, 1, 5), later_date)
            later = sectors._sector_data(market, later_date, date(2026, 12, 1))
        self.assertIsNone(historical["modeled"])
        self.assertTrue(all(row["impact"] is None for row in historical["rows"]))
        self.assertEqual(earlier["weight_date"], "2025-12-31")
        self.assertEqual(later["weight_date"], later_date.isoformat())
        self.assertAlmostEqual(later["coverage"], 100)

    def test_missing_sector_stays_unexplained(self):
        def move(symbol, start, end):
            if symbol == "XLK":
                return None
            return 5.0 if symbol == "^GSPC" else 2.0

        with patch.object(sectors, "_move", side_effect=move):
            result = sectors._sector_data("S&P 500 (USA)", date(2026, 1, 5), date(2026, 3, 5))
        missing = next(row for row in result["rows"] if row["proxy"] == "XLK")
        self.assertIsNone(missing["impact"])
        covered = sum(row["weight"] for row in result["rows"] if row["change"] is not None)
        total_weight = sum(row["weight"] for row in result["rows"])
        self.assertAlmostEqual(result["coverage"], 100 * covered / total_weight)
        self.assertAlmostEqual(result["modeled"] + result["residual"], result["local"])
