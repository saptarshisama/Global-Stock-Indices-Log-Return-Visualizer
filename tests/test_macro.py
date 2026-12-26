from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

import macro
import macro_sources as sources
import webapp


class MacroTests(TestCase):
    def test_feeds_preserve_the_published_basis_and_direction(self):
        self.assertEqual(sources.quarter("GDP, 3rd Quarter 2026"), "2026 Q3")
        self.assertEqual(sources.quarter("GDP (Advance Estimate), 4th Quarter and Year 2025"), "2025 Q4")
        self.assertEqual(sources.quarter("GDP: Advance Estimate of 2026Q3"), "2026 Q3")
        self.assertEqual(sources.bea_actual(
            "Real gross domestic product (GDP) decreased at an annual rate of 0.3 percent."), -0.3)
        self.assertEqual(sources.taiwan_actual(
            "Taiwan’s real gross domestic product (GDP) grew by 12.93% from the same period of previous "
            "year. Furthermore annual GDP is forecast to grow by 13%."), 12.93)
        self.assertIsNone(sources.taiwan_actual(
            "Real GDP grew by 5.70% on a quarter-on-quarter basis. It is expected to grow next year."))
        self.assertEqual(sources.euro_release_value("GDP decreased by 0.4% in the euro area and by 0.5% in the EU."), -0.4)

    def test_taiwan_open_series_uses_original_real_growth(self):
        xml = """<DataSet>
          <Obs><Item>經濟成長率(%)</Item><TYPE>原始值</TYPE><TIME_PERIOD>2026Q3</TIME_PERIOD><Item_VALUE>14.39</Item_VALUE></Obs>
          <Obs><Item>經濟成長率(%)</Item><TYPE>年增率(%)</TYPE><TIME_PERIOD>2026Q3</TIME_PERIOD><Item_VALUE>99</Item_VALUE></Obs>
          <Obs><Item>國內生產毛額GDP(名目值，百萬元)</Item><TYPE>原始值</TYPE><TIME_PERIOD>2026Q3</TIME_PERIOD><Item_VALUE>8901397</Item_VALUE></Obs>
        </DataSet>"""
        latest = sources.taiwan_gdp_latest(xml)
        self.assertEqual((latest["period"], latest["value"]), ("2026 Q3", 14.39))

    def test_close_window_accounts_for_publication_after_market_close(self):
        prices = {"2026-11-26": 100, "2026-11-27": 101, "2026-11-30": 103.02}
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        late = {"date": "2026-11-27", "published_at": "2026-11-27T16:00:00+08:00"}
        early = {**late, "published_at": "2026-11-27T08:00:00+08:00"}
        self.assertEqual(macro.reaction_window("tw", late, prices, now), {
            "start": "2026-11-27", "end": "2026-11-30", "change": 2.0,
        })
        self.assertEqual(macro.reaction_window("tw", early, prices, now), {
            "start": "2026-11-26", "end": "2026-11-27", "change": 1.0,
        })
        self.assertEqual(macro.reaction_window("tw", {**late, "published_at": None}, prices, now),
                         macro.reaction_window("tw", late, prices, now))
        pending = datetime(2026, 11, 30, 1, tzinfo=timezone.utc)
        self.assertIsNone(macro.reaction_window("tw", late, prices, pending))

    def test_yields_use_basis_points_and_market_prices_use_relative_changes(self):
        points = {"2026-12-23": 4.84, "2026-12-24": 4.85}
        rate = macro.daily_observation("10-year", points, "%", "Treasury", "", "bp")
        self.assertEqual((rate["change"], rate["change_unit"]), (1.0, "bp"))
        equity = macro.daily_observation("TAIEX", {"2026-12-23": 100, "2026-12-24": 102},
                                         "pts", "TWSE", "", "relative")
        self.assertEqual((equity["change"], equity["change_unit"]), (2.0, "%"))

    def test_refresh_publishes_the_new_print_and_retains_last_good_on_failure(self):
        first = sources.release("2026 Q3", 14.36, "Advance estimate", "", "2026-10-30")
        later = sources.release("2026 Q3", 14.39, "Preliminary estimate", "", "2026-11-27")
        with patch.object(macro, "_cache", {}), patch.dict(macro.RELEASE_READERS, {
            "tw": lambda: ([first], None, None),
        }):
            self.assertEqual(macro.release_panel("tw")["releases"][0]["value"], 14.36)
            with patch.object(macro, "monotonic", return_value=10**12), patch.dict(macro.RELEASE_READERS, {
                "tw": lambda: ([later, first], None, None),
            }):
                updated = macro.release_panel("tw")["releases"][0]
            self.assertEqual((updated["value"], updated["prior_print"]), (14.39, 14.36))
            with patch.object(macro, "monotonic", return_value=10**12 + 1000), patch.dict(macro.RELEASE_READERS, {
                "tw": lambda: None,
            }), self.assertLogs(macro.logger, level="WARNING"):
                stale = macro.release_panel("tw")
            self.assertTrue(stale["stale"])
            self.assertEqual(stale["releases"][0]["value"], 14.39)

    def test_reaction_rejects_an_unknown_economy(self):
        response = webapp.app.test_client().get("/api/macro/reaction?area=unknown&date=2026-12-23")
        self.assertEqual(response.status_code, 400)
