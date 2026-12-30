from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

import macro
import macro_calendars
import macro_events
import macro_national
import macro_world
from market_countries import COUNTRY_BENCHMARKS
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
        with patch.object(macro, "_cache", {}), patch.object(macro_calendars, "calendar_entries", return_value=[]), patch.dict(macro.RELEASE_READERS, {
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

    def test_fed_fractional_range_and_announced_changes(self):
        statement = ("The Committee decided to raise the target range for the federal funds rate "
                     "by 1/4 percentage point to 4 to 4-1/4 percent, in support of its mandate.")
        self.assertEqual(macro_events.fed_range(statement), (4.0, 4.25))
        self.assertEqual(macro_events.announced_move(statement), 25)
        text = ("The Board decided to raise the discount rate, the rate on refinancing of secured loans, "
                "and the rate on temporary accommodations by 0.125 percentage points from 2%, 2.375%, "
                "and 4.25% to 2.125%, 2.5%, and 4.375%, respectively.")
        self.assertEqual(macro_events.cbc_rate(text), 2.125)
        self.assertEqual(macro_events.announced_move(text), 12.5)

    def test_inflation_adapters_do_not_confuse_yoy_with_mom(self):
        taiwan = ("The CPI in November 2026 increased 0.03% from the preceding month, "
                  "and increased 2.53% compared with the same month of 2025.")
        self.assertEqual(macro_events.taiwan_monthly_value("inflation", taiwan), 2.53)
        jobs = ("The unemployment rate declined by 0.04 percentage points to 3.31% in November; "
                "the seasonally adjusted unemployment rate remained at 3.33%.")
        self.assertEqual(macro_events.taiwan_monthly_value("jobs", jobs), 3.33)

    def test_us_jobs_uses_fred_when_direct_bls_is_unavailable(self):
        csv = {
            "PAYEMS": "observation_date,PAYEMS\n2026-10-01,159215\n2026-11-01,159209\n",
            "UNRATE": "observation_date,UNRATE\n2026-10-01,4.1\n2026-11-01,4.0\n",
        }
        event = macro_calendars.scheduled("2026-12-04", "", "08:30", "America/New_York")
        with patch.object(macro_events, "bls_series", side_effect=OSError("Unavailable")), patch.object(
            macro_events, "download", side_effect=lambda url, *, headers: csv[url.rsplit("=", 1)[-1]],
        ), patch.object(macro_calendars, "bls_schedule", return_value={"2026-11": event}):
            releases, _, latest = macro_events.us_statistics("jobs")
        self.assertEqual(latest["value"], -6)
        self.assertEqual(releases[0]["secondary"]["value"], 4)
        self.assertEqual(releases[0]["publisher"], "U.S. Bureau of Labor Statistics via FRED")
        self.assertEqual(releases[0]["date"], "2026-12-04")

    def test_calendar_preserves_date_only_and_exact_local_times(self):
        events = list(macro_calendars.ical_items(
            "BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20270106\r\nSUMMARY:Flash estimate inflation euro area\r\n"
            "END:VEVENT\r\nBEGIN:VEVENT\r\nDTSTART;TZID=America/New_York:20270108T083000\r\n"
            "SUMMARY:Employment Situation for December 2026\r\nEND:VEVENT"))
        euro = macro_calendars.ical_schedule(events[0][0], "")
        self.assertEqual(euro["date"], "2027-01-06")
        self.assertIsNone(euro["scheduled_at"])
        us = macro_calendars.ical_schedule(events[1][0], "")
        self.assertEqual(us["scheduled_at"], "2027-01-08T08:30:00-05:00")

    def test_all_dashboard_countries_appear_in_grouped_release_selector(self):
        countries = {name for _, name, _, _ in COUNTRY_BENCHMARKS}
        self.assertEqual({area["name"] for area in macro.AREAS.values()}, countries | {"Eurozone"})
        page = webapp.app.test_client().get("/")
        self.assertEqual(page.status_code, 200)
        for key in ("chn", "jpn", "ind", "gbr"):
            self.assertIn(f'<option value="{key}">', page.get_data(as_text=True))
        self.assertIn('<optgroup label="Asia Pacific">', page.get_data(as_text=True))

    def test_imf_schedule_keeps_month_boundary_and_nonexact_dates(self):
        months = [None] * 13
        months[12] = {"Day": "1, 25", "Period": "Oct/26, Nov/26"}
        months[1] = {"Day": "28-29", "Period": "Dec/26"}
        months[2] = {"Day": "NLT 25", "Period": "Jan/27"}
        rows = [{"CategoryCode": "UEM00", "MonthValues": months}]
        result = macro_national.imf_events(rows, "https://dsbb.imf.org/", "2026-12")["jobs"]
        self.assertEqual([(entry["date"], entry["period"]) for entry in result],
                         [("2026-12-01", "2026-10"), ("2026-12-25", "2026-11"),
                          ("2027-01-28", "2026-12"), ("2027-02-25", "2027-01")])
        self.assertEqual(result[-2]["date_basis"], "range")
        self.assertEqual(result[-2]["end_date"], "2027-01-29")
        self.assertEqual(result[-1]["date_basis"], "deadline")

    def test_market_reaction_requires_release_date_for_the_same_period(self):
        points = {"2026-11": 4.2, "2026-10": 4.1, "2026-09": 4.3}
        invalid = {**macro_calendars.scheduled("2026-12-01", "", period="2026-11"),
                   "date_basis": "deadline"}
        valid = macro_calendars.scheduled("2026-11-20", "", period="2026-10")
        records, _, latest = macro_world.series_from_calendar(points, [invalid, valid], "", "OECD")
        self.assertEqual([(event["period"], event["date"]) for event in records], [("2026-10", "2026-11-20")])
        self.assertEqual(latest["period"], "2026-11")

    def test_china_lpr_survives_history_feed_failure(self):
        latest = (
            '{"data":{"showDateEN":"21/12/2026 9:00"},'
            '"records":[{"termCode":"1Y","shibor":"3.00"},{"termCode":"5Y","shibor":"3.50"}]}'
        )
        with patch.object(macro_national, "download", side_effect=[OSError("Unavailable"), latest]):
            records, upcoming, _ = macro_national.china_lpr()
        self.assertEqual((records[0]["value"], records[0]["secondary"]["value"]), (3.0, 3.5))
        self.assertEqual(upcoming, "2027-01-20")
        with patch.object(macro_national, "download", side_effect=OSError("Unavailable")):
            records, _, _ = macro_national.china_lpr()
        self.assertEqual(records[0]["stage"], "Saved official release")
        self.assertEqual(records[0]["date"], "2026-12-21")

    def test_japan_gdp_archive_preserves_quarter_and_units(self):
        points = macro_national.japan_gdp_numbers("Quarter,Real GDP\n2026/ 1- 3.,0.5\n4- 6.,0.6\n7- 9.,-0.2\n")
        self.assertEqual(points, {"2026 Q1": 0.5, "2026 Q2": 0.6, "2026 Q3": -0.2})

    def test_effective_policy_date_uses_the_first_close_on_that_date(self):
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        event = {"date": "2026-12-18", "window_basis": "effective"}
        moves = macro.reaction_window("gbr", event, {"2026-12-17": 100, "2026-12-18": 101, "2026-12-21": 108}, now)
        self.assertEqual(moves, {"start": "2026-12-17", "end": "2026-12-18", "change": 1.0})

    def test_euro_member_rate_uses_ecb_and_preserves_own_equity_benchmark(self):
        release = sources.release("2026-12-17", 2.75, "Policy decision", "", "2026-12-17")
        with patch.object(macro, "_cache", {}), patch.object(macro_calendars, "calendar_entries", return_value=[]), patch.object(
            macro_events, "rate_releases", return_value=([release], None, None),
        ) as reader:
            data = macro.release_panel("deu", "rates")
        reader.assert_called_once_with("euro")
        self.assertEqual(data["publisher"], "European Central Bank")
        self.assertEqual(data["benchmark"], "DAX 40")
        self.assertEqual(data["releases"][0]["value"], 2.75)

    def test_unsupported_release_type_is_rejected(self):
        result = webapp.app.test_client().get("/api/macro/releases?area=us&kind=forecast")
        self.assertEqual(result.status_code, 400)

    def test_short_change_compares_the_sixth_latest_observation(self):
        days = {f"2026-12-{i:02d}": value for i, value in enumerate([100, 101, 102, 103, 104, 110], 1)}
        row = macro.daily_observation("Gold futures", days, "USD", "Yahoo Finance", "", "relative")
        self.assertEqual((row["five_change"], row["five_date"]), (10.0, "2026-12-01"))

class ReleaseCoverageTests(TestCase):
    def test_eurostat_tables_distinguish_quarterly_growth_from_annual_growth(self):
        from bs4 import BeautifulSoup
        from macro_eurostat import comparison_table

        page = BeautifulSoup("""
            <table>
              <tr><th colspan="5">Growth rates of GDP in volume</th></tr>
              <tr><th></th><th colspan="2">Compared with the previous quarter</th>
                  <th colspan="2">Compared with the same quarter of the previous year</th></tr>
              <tr><th></th><th>2026Q2</th><th>2026Q3</th><th>2026Q2</th><th>2026Q3</th></tr>
              <tr><th>Germany *</th><td>0.3</td><td>−0.1</td><td>1.5</td><td>1.0</td></tr>
              <tr><th>Switzerland</th><td>0.4</td><td>:</td><td>2.1</td><td>2.0</td></tr>
            </table>
        """, "html.parser")
        self.assertEqual(comparison_table(page, "gdp", "2026 Q3"), ("2026 Q3", {"Germany": (-0.1, 0.3)}))
        self.assertEqual(comparison_table(page, "gdp", "2026 Q4"), (None, {}))

    def test_eurostat_unemployment_uses_rates_instead_of_headcounts(self):
        from bs4 import BeautifulSoup
        from macro_eurostat import comparison_table

        page = BeautifulSoup("""
            <table>
              <tr><th colspan="5">Seasonally adjusted unemployment, totals</th></tr>
              <tr><th rowspan="2"></th><th colspan="2">Rates (%)</th><th colspan="2">Thousands</th></tr>
              <tr><th>Sept-26</th><th>Oct-26</th><th>Sept-26</th><th>Oct-26</th></tr>
              <tr><th>Norway</th><td>4.8</td><td>4.7 p</td><td>140</td><td>137</td></tr>
            </table>
        """, "html.parser")
        self.assertEqual(comparison_table(page, "jobs", "2026-10"), ("2026-10", {"Norway": (4.7, 4.8)}))

    def test_archive_preserves_the_national_print_until_a_newer_period_is_released(self):
        import macro_gap_sources as gap

        with patch.object(gap, "date", wraps=macro.date) as today:
            today.today.return_value = macro.date(2026, 12, 31)
            compared = sources.release("2026 Q3", -0.1, "Eurostat country comparison", "https://example.org",
                                       "2026-12-07")
            new_reading = {"period": "2026 Q4", "value": 0.8}
            rows, _, latest = gap.with_archive("CHE", "gdp", ([compared], None, new_reading))
            self.assertEqual((rows[0]["date"], rows[0]["value"]), ("2026-11-30", 0.2))
            self.assertEqual(latest, new_reading)
            released = [sources.release("2026 Q4", 0.8, "Eurostat country comparison", "https://example.org",
                                        "2027-01-15")]
            self.assertEqual(gap.with_archive("CHE", "gdp", (released, None, new_reading))[0], released)

    def test_sidra_unemployment_is_joined_to_the_survey_end_month(self):
        import macro_gap_sources as gap

        payload = '[{}, {"D3C": "202611", "V": "5.0"}, {"D3C": "202610", "V": "5.1"}]'
        date = macro_calendars.scheduled("2026-12-29", gap.IBGE_BULLETINS, period="2026-11")
        with patch.object(gap, "download", return_value=payload), patch.object(macro_world, "date", wraps=macro.date) as today:
            today.today.return_value = macro.date(2026, 12, 31)
            events, _, latest = gap.brazil_releases("jobs", [date])
        self.assertEqual((events[0]["date"], events[0]["value"], latest["period"]), ("2026-12-29", 5.0, "2026-11"))

    def test_official_calendars_preserve_known_time_and_deadline(self):
        import macro_gap_sources as gap

        china = gap.official_schedule("CHN", "gdp")[0]
        singapore = gap.official_schedule("SGP", "rates")[0]
        self.assertEqual(china["scheduled_at"], "2027-01-18T10:00:00+08:00")
        self.assertEqual((singapore["date_basis"], singapore["date"]), ("deadline", "2027-01-29"))
        self.assertIsNone(singapore["scheduled_at"])
        self.assertEqual(macro.release_reader("arg", "rates", []), ([], None, None))

    def test_eurostat_bulletin_backfills_jobs_when_the_feed_is_throttled(self):
        import macro_eurostat as comparison

        with (
            patch.object(macro, "_cache", {}),
            patch.object(comparison, "date", wraps=macro.date) as today,
            patch.object(comparison, "feed_entries", side_effect=OSError("429")),
            patch.object(macro.events, "euro_statistics", side_effect=OSError("429")),
            patch.object(macro.world, "euro_country_series", side_effect=OSError("429")),
        ):
            today.today.return_value = macro.date(2026, 12, 31)
            euro, _, _ = macro.release_reader("euro", "jobs", [])
            germany, calendar, _ = macro.release_reader("deu", "jobs", [])
        self.assertEqual((euro[0]["value"], germany[0]["value"]), (6.6, 4.1))
        self.assertEqual((germany[0]["date"], calendar["date"]), ("2026-12-02", "2027-01-07"))
        self.assertIsNone(germany[0]["published_at"])
