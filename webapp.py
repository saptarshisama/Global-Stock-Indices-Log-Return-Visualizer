"""Small Flask API and web frontend for the global index visualizer."""

from datetime import date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import monotonic
import json
import os
from urllib.request import Request, urlopen

from flask import Flask, jsonify, render_template, request

import index_comparison as data

app = Flask(__name__)
_cache = {}
_cache_lock = Lock()
_economy_cache = {}
_world_bank_cache = {}

# One representative national equity benchmark per country. Regional and
# multi-country composites are excluded from the country leaderboard.
COUNTRY_BENCHMARKS = [
    ("USA", "United States", "namer", "S&P 500 (USA)"),
    ("CAN", "Canada", "namer", "TSX Composite (Canada)"),
    ("BRA", "Brazil", "latam", "Bovespa (Brazil)"),
    ("MEX", "Mexico", "latam", "IPC (Mexico)"),
    ("DEU", "Germany", "emea", "DAX 40 (Germany)"),
    ("GBR", "United Kingdom", "emea", "FTSE 100 (UK)"),
    ("FRA", "France", "emea", "CAC 40 (France)"),
    ("CHE", "Switzerland", "emea", "SMI (Switzerland)"),
    ("ESP", "Spain", "emea", "IBEX 35 (Spain)"),
    ("ITA", "Italy", "emea", "FTSE MIB (Italy)"),
    ("NLD", "Netherlands", "emea", "AEX (Netherlands)"),
    ("BEL", "Belgium", "emea", "BEL 20 (Belgium)"),
    ("SWE", "Sweden", "emea", "OMX Stockholm 30 (Sweden)"),
    ("DNK", "Denmark", "emea", "OMX Copenhagen 25 (Denmark)"),
    ("FIN", "Finland", "emea", "OMX Helsinki 25 (Finland)"),
    ("AUT", "Austria", "emea", "ATX (Austria)"),
    ("PRT", "Portugal", "emea", "PSI (Portugal)"),
    ("GRC", "Greece", "emea", "Athex Composite (Greece)"),
    ("TUR", "Türkiye", "emea", "BIST 100 (Turkey)"),
    ("ISR", "Israel", "emea", "TA-125 (Israel)"),
    ("ZAF", "South Africa", "emea", "JSE Top 40 (South Africa)"),
    ("JPN", "Japan", "apac", "Nikkei 225 (Japan)"),
    ("CHN", "China", "apac", "SSE Composite (China)"),
    ("HKG", "Hong Kong", "apac", "Hang Seng (Hong Kong)"),
    ("IND", "India", "apac", "Nifty 50 (India)"),
    ("KOR", "South Korea", "apac", "KOSPI (South Korea)"),
    ("TWN", "Taiwan", "apac", "TAIEX (Taiwan)"),
    ("SGP", "Singapore", "apac", "STI (Singapore)"),
    ("IDN", "Indonesia", "apac", "Jakarta Composite (Indonesia)"),
    ("MYS", "Malaysia", "apac", "FTSE Bursa KLCI (Malaysia)"),
    ("AUS", "Australia", "apac", "ASX 200 (Australia)"),
    ("NZL", "New Zealand", "apac", "NZX 50 (New Zealand)"),
]

WB_INDICATORS = (
    "NY.GDP.MKTP.CD",       # GDP, current US$
    "NY.GDP.MKTP.KD.ZG",    # GDP growth, annual %
    "NY.GDP.PCAP.CD",       # GDP per capita, current US$
    "FP.CPI.TOTL.ZG",       # Inflation, consumer prices, annual %
    "SP.POP.TOTL",          # Population
    "PA.NUS.FCRF",          # Official exchange rate, local currency per US$
    "NE.EXP.GNFS.CD",       # Exports of goods and services, current US$
    "NE.IMP.GNFS.CD",       # Imports of goods and services, current US$
    "NE.EXP.GNFS.KD.ZG",    # Export growth, annual % (constant prices)
    "NE.IMP.GNFS.KD.ZG",    # Import growth, annual % (constant prices)
    "NE.TRD.GNFS.ZS",       # Trade (% of GDP)
)

COUNTRY_CURRENCIES = {
    "USA": ("USD", "US dollar"), "CAN": ("CAD", "Canadian dollar"),
    "BRA": ("BRL", "Brazilian real"), "MEX": ("MXN", "Mexican peso"),
    "DEU": ("EUR", "Euro"), "GBR": ("GBP", "Pound sterling"),
    "FRA": ("EUR", "Euro"), "CHE": ("CHF", "Swiss franc"),
    "ESP": ("EUR", "Euro"), "ITA": ("EUR", "Euro"),
    "NLD": ("EUR", "Euro"), "BEL": ("EUR", "Euro"),
    "SWE": ("SEK", "Swedish krona"), "DNK": ("DKK", "Danish krone"),
    "FIN": ("EUR", "Euro"), "AUT": ("EUR", "Euro"),
    "PRT": ("EUR", "Euro"), "GRC": ("EUR", "Euro"),
    "TUR": ("TRY", "Turkish lira"), "ISR": ("ILS", "Israeli new shekel"),
    "ZAF": ("ZAR", "South African rand"), "JPN": ("JPY", "Japanese yen"),
    "CHN": ("CNY", "Chinese yuan"), "HKG": ("HKD", "Hong Kong dollar"),
    "IND": ("INR", "Indian rupee"), "KOR": ("KRW", "South Korean won"),
    "TWN": ("TWD", "New Taiwan dollar"), "SGP": ("SGD", "Singapore dollar"),
    "IDN": ("IDR", "Indonesian rupiah"), "MYS": ("MYR", "Malaysian ringgit"),
    "AUS": ("AUD", "Australian dollar"), "NZL": ("NZD", "New Zealand dollar"),
}

REGION_NAMES = {
    "world": "All markets", "apac": "APAC", "emea": "EMEA",
    "namer": "NAMER", "latam": "LATAM",
}


def _world_bank_data():
    """Fetch and briefly cache latest non-empty indicators for tracked countries."""
    cached = _world_bank_cache.get("tracked-countries")
    if cached and cached[0] > monotonic():
        return cached[1]

    codes = [item[0] for item in COUNTRY_BENCHMARKS]
    chunks = [codes[start:start + 8] for start in range(0, len(codes), 8)]

    def fetch_chunk(country_codes):
        country_path = ";".join(country_codes)
        indicator_path = ";".join(WB_INDICATORS)
        url = ("https://api.worldbank.org/v2/country/" + country_path +
               "/indicator/" + indicator_path +
               "?source=2&format=json&per_page=1000&mrnev=1")
        req = Request(url, headers={"User-Agent": "MarketReturnsDashboard/1.0"})
        try:
            with urlopen(req, timeout=20) as response:
                body = json.loads(response.read().decode("utf-8"))
            if (not isinstance(body, list) or len(body) < 2 or
                    not isinstance(body[1], list)):
                return []
            return [row for row in body[1] if row.get("value") is not None]
        except Exception:
            return []

    results = {indicator: [] for indicator in WB_INDICATORS}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for rows in pool.map(fetch_chunk, chunks):
            for row in rows:
                indicator = (row.get("indicator") or {}).get("id")
                if indicator in results:
                    results[indicator].append(row)
    if any(results.values()):
        _world_bank_cache["tracked-countries"] = (monotonic() + 86400, results)
    return results


def _month_ends(today):
    """Return the two most recent completed calendar month ends."""
    first_this_month = today.replace(day=1)
    last_month_end = first_this_month - timedelta(days=1)
    previous_month_end = last_month_end.replace(day=1) - timedelta(days=1)
    return previous_month_end, last_month_end


def _country_month_returns(region):
    countries = [item for item in COUNTRY_BENCHMARKS
                 if region == "world" or item[2] == region]
    today = date.today()
    prior_end, latest_end = _month_ends(today)
    fetch_start = (prior_end - timedelta(days=12)).isoformat()
    fetch_end = (latest_end + timedelta(days=2)).isoformat()
    indexes = data.INDICES

    index_items = [(item, indexes.get(item[3])) for item in countries]
    currencies = sorted({configured[2] for _item, configured in index_items
                         if configured and configured[2] != "USD"})
    def fetch_fx(currency):
        return currency, data._close_series(f"{currency}{data.FX_SUFFIX}",
                                             fetch_start, fetch_end)[0]
    with ThreadPoolExecutor(max_workers=8) as pool:
        fx = dict(pool.map(fetch_fx, currencies))

    def fetch(item):
        code, country, _region, market = item
        configured = indexes.get(market)
        if configured is None:
            return None
        ticker, _market_region, currency, _tier = configured
        prices, _reason = data._close_series(ticker, fetch_start, fetch_end)
        if prices is None or prices.empty:
            return None
        if currency != "USD":
            rate = fx.get(currency)
            if rate is None or rate.empty:
                return None
            aligned = rate.reindex(prices.index.union(rate.index)).sort_index().ffill()
            prices = (prices * aligned.reindex(prices.index)).dropna()
        before = prices.loc[:prior_end.isoformat()]
        after = prices.loc[:latest_end.isoformat()]
        if before.empty or after.empty:
            return None
        p0, p1 = float(before.iloc[-1]), float(after.iloc[-1])
        if p0 <= 0:
            return None
        return {"country": country, "market": market,
                "return": round((p1 / p0 - 1) * 100, 2)}

    with ThreadPoolExecutor(max_workers=8) as pool:
        values = [value for value in pool.map(fetch, countries) if value]
    values.sort(key=lambda item: item["return"], reverse=True)
    return {
        "month": latest_end.strftime("%B %Y"),
        "start_month": prior_end.strftime("%B %Y"),
        "available": len(values), "configured": len(countries),
        "average_return": round(sum(item["return"] for item in values) / len(values), 2)
            if values else None,
        "top": values[:5], "bottom": list(reversed(values[-5:])),
    }


def _economic_summary(region):
    countries = [item for item in COUNTRY_BENCHMARKS
                 if region == "world" or item[2] == region]
    if not countries:
        return {"available": False, "message": "Economic data is not applicable to crypto."}
    names = {item[0]: item[1] for item in countries}
    observations = {}
    try:
        fetched = _world_bank_data()
    except Exception:
        fetched = {}
    for indicator in WB_INDICATORS:
        by_country = {}
        for row in fetched.get(indicator, []):
            iso = row.get("countryiso3code")
            if iso not in names:
                continue
            year = row.get("date")
            value = row.get("value")
            if year and value is not None:
                current = by_country.get(iso)
                if current is None or int(year) > int(current[0]):
                    by_country[iso] = (year, float(value))
        observations[indicator] = by_country

    gdp_rows = observations.get("NY.GDP.MKTP.CD", {})
    growth_rows = observations.get("NY.GDP.MKTP.KD.ZG", {})
    pc_rows = observations.get("NY.GDP.PCAP.CD", {})
    inflation_rows = observations.get("FP.CPI.TOTL.ZG", {})
    population_rows = observations.get("SP.POP.TOTL", {})
    exchange_rows = observations.get("PA.NUS.FCRF", {})
    exports_rows = observations.get("NE.EXP.GNFS.CD", {})
    imports_rows = observations.get("NE.IMP.GNFS.CD", {})
    export_growth_rows = observations.get("NE.EXP.GNFS.KD.ZG", {})
    import_growth_rows = observations.get("NE.IMP.GNFS.KD.ZG", {})
    trade_gdp_rows = observations.get("NE.TRD.GNFS.ZS", {})
    gdp_sum = sum(value for _year, value in gdp_rows.values())
    population_sum = sum(population_rows[code][1] for code in gdp_rows
                         if code in population_rows)
    weighted = lambda rows: (
        sum(value * gdp_rows[code][1] for code, (_year, value) in rows.items()
            if code in gdp_rows and gdp_rows[code][1] > 0) /
        sum(gdp_rows[code][1] for code in rows
            if code in gdp_rows and gdp_rows[code][1] > 0)
        if any(code in gdp_rows and gdp_rows[code][1] > 0 for code in rows)
        else None
    )
    year_values = [int(year) for rows in (gdp_rows, growth_rows, pc_rows, inflation_rows,
                                          exchange_rows, exports_rows, imports_rows,
                                          export_growth_rows, import_growth_rows, trade_gdp_rows)
                   for year, _value in rows.values()]
    country_rows = []
    for code, country in names.items():
        gdp = gdp_rows.get(code)
        growth = growth_rows.get(code)
        per_capita = pc_rows.get(code)
        inflation = inflation_rows.get(code)
        exchange = exchange_rows.get(code)
        exports = exports_rows.get(code)
        imports = imports_rows.get(code)
        export_growth = export_growth_rows.get(code)
        import_growth = import_growth_rows.get(code)
        trade_gdp = trade_gdp_rows.get(code)
        currency_code, currency_name = COUNTRY_CURRENCIES.get(code, ("—", "Unavailable"))
        trade_year = (int(exports[0]) if exports and imports and
                      exports[0] == imports[0] else None)
        trade_balance = exports[1] - imports[1] if trade_year else None
        balance_gdp = (trade_balance / gdp[1] * 100
                       if trade_year and gdp and int(gdp[0]) == trade_year and gdp[1] else None)
        country_rows.append({
            "code": code, "country": country,
            "currency_code": currency_code, "currency_name": currency_name,
            "gdp_usd": round(gdp[1]) if gdp else None,
            "gdp_year": int(gdp[0]) if gdp else None,
            "gdp_growth_pct": round(growth[1], 2) if growth else None,
            "gdp_per_capita_usd": round(per_capita[1]) if per_capita else None,
            "inflation_pct": round(inflation[1], 2) if inflation else None,
            "usd_exchange_rate": round(exchange[1], 4) if exchange else (1.0 if currency_code == "USD" else None),
            "exchange_year": int(exchange[0]) if exchange else (int(gdp[0]) if currency_code == "USD" and gdp else None),
            "exports_usd": round(exports[1]) if exports else None,
            "exports_year": int(exports[0]) if exports else None,
            "export_growth_pct": round(export_growth[1], 2) if export_growth else None,
            "export_growth_year": int(export_growth[0]) if export_growth else None,
            "imports_usd": round(imports[1]) if imports else None,
            "imports_year": int(imports[0]) if imports else None,
            "import_growth_pct": round(import_growth[1], 2) if import_growth else None,
            "import_growth_year": int(import_growth[0]) if import_growth else None,
            "trade_balance_usd": round(trade_balance) if trade_balance is not None else None,
            "trade_year": trade_year,
            "trade_balance_gdp_pct": round(balance_gdp, 2) if balance_gdp is not None else None,
            "trade_to_gdp_pct": round(trade_gdp[1], 2) if trade_gdp else None,
            "trade_to_gdp_year": int(trade_gdp[0]) if trade_gdp else None,
        })
    country_rows.sort(key=lambda item: item["gdp_usd"] or 0, reverse=True)
    growth_value = weighted(growth_rows)
    inflation_value = weighted(inflation_rows)
    summary = {
        "available": True,
        "gdp_usd": round(gdp_sum) if gdp_rows else None,
        "gdp_growth_pct": round(growth_value, 2) if growth_value is not None else None,
        "gdp_per_capita_usd": round(gdp_sum / population_sum)
            if gdp_sum and population_sum else None,
        "inflation_pct": round(inflation_value, 2) if inflation_value is not None else None,
        "year_from": min(year_values) if year_values else None,
        "year_to": max(year_values) if year_values else None,
        "coverage": {"markets": len(countries), "gdp": len(gdp_rows),
                     "growth": len(growth_rows), "per_capita": len(gdp_rows.keys() & population_rows.keys()),
                     "inflation": len(inflation_rows), "exchange_rate": len(exchange_rows),
                     "exports": len(exports_rows), "imports": len(imports_rows),
                     "export_growth": len(export_growth_rows),
                     "import_growth": len(import_growth_rows), "trade_to_gdp": len(trade_gdp_rows)},
        "source": "World Bank World Development Indicators",
        "countries": country_rows,
    }
    if not any((summary["gdp_usd"], summary["gdp_growth_pct"],
                summary["gdp_per_capita_usd"], summary["inflation_pct"])):
        summary.update(available=False, message="Economic indicators are temporarily unavailable.")
    return summary


@app.get("/api/economy")
def economy():
    region = request.args.get("region", "world").lower()
    if region == "crypto":
        return jsonify(region=region, economy=_economic_summary(region),
                       leaderboard={"available": False,
                                    "message": "Monthly index returns do not apply to crypto."})
    if region not in REGION_NAMES:
        return jsonify(error="Choose a supported region."), 400
    force_refresh = request.args.get("refresh") == "1"
    key = region
    cached = _economy_cache.get(key)
    if not force_refresh and cached and cached[0] > monotonic():
        return jsonify(cached[1])
    economy_data = _economic_summary(region)
    leaderboard = _country_month_returns(region)
    body = {"region": region, "economy": economy_data,
            "leaderboard": {"available": True, **leaderboard}}
    if economy_data.get("available"):
        _economy_cache[key] = (monotonic() + 86400, body)
    return jsonify(body)


def _fetch_parallel(universe, start, end, fx):
    """Fetch selected histories concurrently and retain the CLI quality checks."""
    def one(item):
        name, (ticker, region, currency, _tier) = item
        close, reason = data._close_series(ticker, start, end)
        if close is None:
            return None, (name, ticker, reason)
        measured = currency
        if currency != "USD":
            rate = fx.get(currency)
            if rate is None:
                return None, (name, ticker, f"no {currency}->USD rate")
            aligned = rate.reindex(close.index.union(rate.index)).ffill()
            close = (close * aligned.reindex(close.index)).dropna()
            if len(close) < 2:
                return None, (name, ticker, f"no overlap with {currency} rate")
            measured = "USD"
        cumulative = data.np.log(close / close.shift(1)).fillna(0.0).cumsum()
        return data.Series(name=name, ticker=ticker, region=region,
                           index=cumulative.index,
                           cum_log=cumulative.to_numpy(dtype=float),
                           currency=measured), None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(one, universe.items()))
    return ([series for series, _failure in results if series is not None],
            [failure for _series, failure in results if failure is not None])


def _window(args):
    """Resolve the browser's date selection using the CLI's validation."""
    if args.get("start") or args.get("end"):
        args.setdefault("end", date.today().isoformat())
        args.setdefault("start", "")
        args["period"] = "ytd"
    from argparse import Namespace
    return data.resolve_window(Namespace(**args))


def _markets(region):
    chosen = data.select_universe("all", None)
    if region == "namer":
        return {n: v for n, v in chosen.items()
                if "(USA)" in n or "(Canada)" in n}
    if region == "latam":
        return {n: v for n, v in chosen.items()
                if "(Brazil)" in n or "(Mexico)" in n}
    if region == "emea":
        return {n: v for n, v in chosen.items()
                if v[1] in {"Europe", "Africa"} or "(Israel)" in n}
    if region == "apac":
        return {n: v for n, v in chosen.items()
                if v[1] in {"Asia", "Oceania"} and "(Israel)" not in n}
    region_set = data.REGION_GROUPS.get(region)
    if region_set is None:
        return chosen
    return {n: v for n, v in chosen.items() if v[1] in region_set}


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/api/returns")
def returns():
    region = request.args.get("region", "world").lower()
    period = request.args.get("period", "ytd")
    if region not in ("world", "emea", "namer", "latam", "apac", "crypto"):
        return jsonify(error="Choose All markets, EMEA, NAMER, LATAM, APAC, or Crypto."), 400
    if period not in ("1m", "3m", "6m", "1y", "ytd"):
        return jsonify(error="Choose a supported date range."), 400
    try:
        start, end = _window({"start": request.args.get("start", ""),
                              "end": request.args.get("end", ""),
                              "period": period})
    except SystemExit as exc:
        return jsonify(error=str(exc)), 400
    universe = _markets(region)
    if not universe:
        return jsonify(error="No indexes are configured for this region yet."), 404

    # Yahoo's end date is exclusive; add a day so the selected end date is
    # included whenever a market or FX pair traded.
    fetch_end = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    key = (region, start, fetch_end)
    now = monotonic()
    force_refresh = request.args.get("refresh") == "1"
    if not force_refresh:
        with _cache_lock:
            cached = _cache.get(key)
            if cached and cached[0] > now:
                return jsonify(cached[1])
    fx = {}
    fx_failed = []
    currencies = [value[2] for value in universe.values()]
    needed_fx = sorted(set(c for c in currencies if c != "USD"))
    def get_fx(currency):
        return currency, data._close_series(f"{currency}{data.FX_SUFFIX}",
                                            start, fetch_end)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for currency, (rate, reason) in pool.map(get_fx, needed_fx):
            if rate is None:
                fx_failed.append((currency, reason))
            else:
                fx[currency] = rate
    series, failed = _fetch_parallel(universe, start, fetch_end, fx)
    items = []
    for s in series:
        values = (data.np.exp(s.cum_log) - 1.0) * 100.0
        if s.region == "Crypto":
            business_region = "Crypto"
        elif "(USA)" in s.name or "(Canada)" in s.name:
            business_region = "NAMER"
        elif "(Brazil)" in s.name or "(Mexico)" in s.name:
            business_region = "LATAM"
        elif s.region in {"Europe", "Africa"} or "(Israel)" in s.name:
            business_region = "EMEA"
        else:
            business_region = "APAC"
        items.append({
            "name": s.name, "region": business_region,
            "dates": [d.strftime("%Y-%m-%d") for d in s.index],
            "returns": [round(float(v), 4) for v in values],
            "return": round(s.pct, 2), "volatility": round(s.vol, 2),
            "max_drawdown": round(s.max_drawdown, 2),
        })
    items.sort(key=lambda item: item["return"], reverse=True)
    response = {
        "region": region, "start": start, "end": end, "currency": "USD",
        "markets": items, "requested": len(universe),
        "failed": [{"name": n, "ticker": t, "reason": why}
                   for n, t, why in failed],
        "fx_failed": [{"currency": c, "reason": why}
                      for c, why in fx_failed],
    }
    with _cache_lock:
        _cache[key] = (monotonic() + 600, response)
        if len(_cache) > 64:
            expired = [k for k, v in _cache.items() if v[0] <= monotonic()]
            for old in expired:
                _cache.pop(old, None)
    return jsonify(response)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5001")),
            debug=False)
