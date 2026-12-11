"""Small Flask API and web frontend for the global index visualizer."""

from datetime import date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import monotonic
import os

from flask import Flask, jsonify, render_template, request

import index_comparison as data

app = Flask(__name__)
_cache = {}
_cache_lock = Lock()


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
