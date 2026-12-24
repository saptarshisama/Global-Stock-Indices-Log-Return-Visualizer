// Compare only returns with identical start and end dates across both exchanges.
(() => {
  let anchorName = "";
  let counterpartName = "";
  const minimum = 20;
  function intervals(market) {
    const result = new Map();
    for (let i = 1; i < market.dates.length; i++) {
      const prev = market.returns[i - 1], next = market.returns[i];
      if (![prev, next].every(Number.isFinite) || Math.min(prev, next) <= -100) continue;
      const key = market.dates[i - 1] + "/" + market.dates[i];
      result.set(key, Math.log1p(next / 100) - Math.log1p(prev / 100));
    }
    return result;
  }

  function compare(first, second) {
    const pairs = [];
    for (const [period, x] of first) {
      if (second.has(period)) pairs.push({period, x, y: second.get(period)});
    }
    const n = pairs.length;
    const report = {n, correlation: null, negative: 0, bothDown: 0};
    if (!n) return report;
    const mx = pairs.reduce((sum, p) => sum + p.x, 0) / n;
    const my = pairs.reduce((sum, p) => sum + p.y, 0) / n;
    let xx = 0, yy = 0, xy = 0;
    for (const {x, y} of pairs) {
      xx += (x - mx) ** 2;
      yy += (y - my) ** 2;
      xy += (x - mx) * (y - my);
      if (x < 0) {
        report.negative++;
        if (y < 0) report.bothDown++;
      }
    }
    if (n >= minimum && xx > 0 && yy > 0) {
      report.correlation = Math.max(-1, Math.min(1, xy / Math.sqrt(xx * yy)));
    }
    report.from = pairs[0].period.split("/")[0];
    report.to = pairs[n - 1].period.split("/")[1];
    return report;
  }

  function el(tag, text) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    return node;
  }
  function picker(labelText, markets, selected, change) {
    const label = el("label", labelText);
    const select = el("select");
    markets.forEach(m => select.add(new Option(m.name, m.name)));
    select.value = selected;
    select.onchange = () => change(select.value);
    label.append(select);
    return label;
  }
  function format(value) {
    return value == null ? "Unavailable" : (value > 0 ? "+" : "") + value.toFixed(2);
  }
  window.renderCorrelation = function(payload) {
    const host = document.getElementById("correlationLens");
    host.replaceChildren();
    if (!payload) return;
    const markets = payload.markets.filter(m => m.country_benchmark).sort((a,b) => a.name.localeCompare(b.name));
    if (markets.length < 2) {
      host.append(el("p", "Choose a region with at least two national equity benchmarks to compare their returns."));
      return;
    }
    const histories = new Map(markets.map(m => [m.name, intervals(m)]));
    const anchor = markets.find(m => m.name === anchorName) || markets.find(m => m.name === "S&P 500 (USA)") || markets[0];
    anchorName = anchor.name;
    const results = markets.filter(m => m !== anchor).map(m => ({
      market: m, ...compare(histories.get(anchor.name), histories.get(m.name))
    })).sort((a,b) => (a.correlation ?? 2) - (b.correlation ?? 2));
    const controls = el("div");
    controls.className = "signal-fields";
    const detail = el("div");
    detail.className = "pair-detail";
    function show(name) {
      const r = results.find(item => item.market.name === name);
      if (!r) return;
      counterpartName = name;
      detail.replaceChildren();
      const title = el("p", anchor.country + " × " + r.market.country);
      const score = el("strong", format(r.correlation));
      score.className = "signal-score";
      detail.append(title, score, el("p", r.correlation == null
        ? "Correlation needs 20 matched intervals and variation in both series."
        : "Correlation of close-to-close USD log returns"));
      if (r.n) detail.append(el("small", r.n + " matched intervals · " + r.from + " to " + r.to));
      if (r.correlation != null && r.negative > 0) detail.append(el("p",
        `When ${anchor.country} fell, ${r.market.country} also fell in ${r.bothDown} of ${r.negative} intervals.`));
    }
    const initial = results.find(r => r.market.name === counterpartName) || results[0];
    const peerPicker = picker("Compare with", results.map(r => r.market), initial.market.name, show);
    controls.append(picker("Base index", markets, anchor.name, value => {
      anchorName = value; counterpartName = ""; window.renderCorrelation(payload);
      host.querySelector("select").focus({preventScroll:true});
    }), peerPicker);
    host.append(controls, detail);
    show(initial.market.name);
    const eligible = results.filter(r => r.correlation != null);
    if (eligible.length) {
      host.append(el("h4", "Lowest observed correlations"));
      const list = el("div"); list.className = "signal-peers";
      eligible.slice(0,5).forEach(r => {
        const btn = el("button", r.market.country + "  " + format(r.correlation));
        btn.type = "button";
        btn.addEventListener("click", () => {peerPicker.querySelector("select").value = r.market.name; show(r.market.name);});
        list.append(btn);
      });
      host.append(list);
    }
    host.append(el("small", "−1 means opposite movement; +1 means movement together. Exchanges close at different local times. Each pair uses its own matching dates."));
  };
})();
