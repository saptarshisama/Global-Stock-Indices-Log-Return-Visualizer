(() => {
  "use strict";
  const dayMs = 86400000;
  const maxCloseAge = 4;
  const dayNumber = date => Date.parse(date + "T00:00:00Z") / dayMs;
  const dateLabel = day => new Date(day * dayMs).toLocaleDateString(undefined, {
    month: "short", day: "numeric", year: "numeric", timeZone: "UTC"
  });
  const signed = value => (value > 0 ? "+" : "") + value.toFixed(1);
  const element = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  };

  function observations(market) {
    const points = [];
    market.dates.forEach((date, i) => {
      const value = market.returns[i];
      const day = dayNumber(date);
      if (Number.isFinite(day) && Number.isFinite(value) && value >= -100) {
        points.push({day, level: 100 + value});
      }
    });
    return points;
  }

  function closingPoint(points, anchor) {
    for (let i = points.length - 1; i >= 0; i--) {
      const point = points[i];
      if (point.day <= anchor) return anchor - point.day <= maxCloseAge ? point : null;
    }
    return null;
  }

  function between(start, end) {
    if (!start || !end || end.day <= start.day || start.level <= 0) return null;
    return 100 * (end.level / start.level - 1);
  }

  function ranks(rows, field) {
    const sorted = [...rows].sort((a, b) => b[field] - a[field]);
    const result = new Map();
    let rank = 0;
    sorted.forEach((row, index) => {
      // Assign the same rank to returns that round to the same basis point.
      if (!index || Math.round(row[field] * 100) !== Math.round(sorted[index-1][field] * 100)) rank = index + 1;
      result.set(row.country, rank);
    });
    return result;
  }

  function trendData(payload) {
    const start = dayNumber(payload.start);
    const end = dayNumber(payload.end);
    const span = [28, 14, 7].find(days => end - start >= 2 * days);
    const divider = span ? end - span : start;
    const first = span ? divider - span : start;
    const countries = payload.markets.filter(m => m.country_benchmark && m.country);
    const rows = [];
    for (const market of countries) {
      const points = observations(market);
      if (!points.length) continue;
      const last = closingPoint(points, end);
      const firstClose = points[0].day >= start && points[0].day - start <= maxCloseAge ? points[0] : null;
      const middle = span ? closingPoint(points, divider) : firstClose;
      const recent = between(middle, last);
      if (recent === null) continue;
      const prior = span ? between(closingPoint(points, first), middle) : null;
      rows.push({country: market.country, region: market.region, recent, prior});
    }
    const paired = rows.filter(row => row.prior !== null);
    const oldRank = ranks(paired, "prior");
    const newRank = ranks(paired, "recent");
    const sorted = paired.map(r => r.recent).sort((a,b) => a-b);
    const n = sorted.length;
    const median = n ? (sorted[Math.floor((n-1)/2)] + sorted[Math.floor(n/2)]) / 2 : null;
    const leaders = paired.map(row => ({...row, oldRank: oldRank.get(row.country),
      rank: newRank.get(row.country), move: oldRank.get(row.country) - newRank.get(row.country),
      excess: row.recent - median})).sort((a,b) => a.rank-b.rank || a.country.localeCompare(b.country));
    return {rows, leaders, median, span, start, end, first, divider, eligible: countries.length};
  }

  const gainers = (rows, field) => rows.filter(r => r[field] > 0).length;
  const share = (count, total) => Math.round(count / total * 100) + "%";
  const methodology = text => element("p", text, "trend-note");

  function renderBreadth(host, data) {
    const {rows, leaders, span, divider, end, eligible} = data;
    if (!rows.length) {
      host.append(methodology(eligible ? "No benchmark has two usable USD closes in this interval." :
        "Choose an equity region to measure participation across country benchmarks."));
      return;
    }
    const rising = gainers(rows, "recent");
    const headline = element("p", undefined, "trend-headline");
    headline.append(element("strong", share(rising, rows.length)), document.createTextNode(
      " of reporting economies advanced"));
    host.append(headline, element("p", dateLabel(divider) + " → " + dateLabel(end), "trend-dates"));
    const groups = new Map();
    for (const row of rows) {
      if (!groups.has(row.region)) groups.set(row.region, []);
      groups.get(row.region).push(row);
    }
    const regions = element("ul", undefined, "breadth-regions");
    for (const [region, members] of [...groups].sort(([a],[b]) => a.localeCompare(b))) {
      const count = gainers(members, "recent");
      const item = element("li");
      const track = element("span", undefined, "breadth-track");
      track.setAttribute("aria-hidden","true");
      const fill = element("i");
      fill.style.width = share(count, members.length);
      track.append(fill);
      item.append(element("strong",region), track, element("span", count + "/" + members.length + " up"));
      regions.append(item);
    }
    host.append(regions);
    if (leaders.length) {
      const prev = gainers(leaders, "prior");
      const now = gainers(leaders, "recent");
      host.append(element("p", "Among the " + leaders.length + " economies in both " + span +
        "-day windows, participation moved from " + share(prev, leaders.length) + " to " +
        share(now, leaders.length) + " (" + signed(100*(now-prev)/leaders.length) + " pp).", "trend-change"));
    }
    host.append(methodology(rising + " of " + rows.length + " advanced · " + eligible +
      " national benchmarks loaded. Each economy has one vote. Flat returns count as unchanged."));
  }

  function rotationTable(rows) {
    const table = element("table", undefined, "rotation-table");
    const head = table.createTHead().insertRow();
    for (const label of ["Economy", "Rank¹", "USD return", "vs median"]) {
      const th = element("th",label);
      th.scope = "col";
      head.append(th);
    }
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      const name = element("th", row.country);
      name.scope = "row";
      tr.append(name, element("td", row.oldRank + " → " + row.rank),
        element("td", signed(row.recent) + "%"), element("td", signed(row.excess) + " pp"));
    }
    return table;
  }

  function renderRotation(host, data) {
    const {leaders, median, span, first, divider, end} = data;
    if (leaders.length < 2) {
      const message = !data.eligible ? "Choose an equity region to compare national benchmarks." :
        !span ? "Select at least 14 calendar days to compare two weekly windows." :
        "At least two country benchmarks need usable closes in both windows to rank leadership.";
      host.append(methodology(message));
      return;
    }
    const movers = leaders.filter(row => row.move > 0).sort((a,b) => b.move - a.move || a.rank - b.rank);
    const best = movers[0];
    const headline = element("p", undefined, "trend-headline");
    if (best) {
      headline.append(element("strong", best.country), document.createTextNode(
        " climbed " + best.move + (best.move === 1 ? " place" : " places") + " to #" + best.rank));
    } else {
      headline.append(element("strong", leaders[0].country), document.createTextNode(" holds the lead"));
    }
    host.append(headline, element("p", "Two " + span + "-day windows · recent peer median " + signed(median) + "%", "trend-dates"));
    const laggards = leaders.filter(row => row.move < 0).sort((a,b) => a.move-b.move || b.rank-a.rank);
    const shown = movers.length || laggards.length
      ? [...movers.slice(0,2), ...laggards.slice(0,2)] : leaders.slice(0,4);
    const shortlist = rotationTable(shown);
    shortlist.createCaption().textContent = movers.length || laggards.length ? "Largest rank changes" : "Recent leaders";
    host.append(shortlist);
    if (shown.length < leaders.length) {
      const details = element("details", undefined, "rotation-all");
      details.append(element("summary", "All " + leaders.length + " economies by recent rank"), rotationTable(leaders));
      host.append(details);
    }
    host.append(methodology("¹ Prior rank → recent rank. " + dateLabel(first) + " → " + dateLabel(divider) +
      " → " + dateLabel(end) + ". Same " + leaders.length + " benchmarks in both windows. " +
      "Endpoints use the latest reported close within four calendar days."));
  }

  window.renderTrends = payload => {
    const breadth = document.getElementById("breadth");
    const rotation = document.getElementById("rotation");
    breadth.replaceChildren();
    rotation.replaceChildren();
    if (!payload) return;
    const data = trendData(payload);
    renderBreadth(breadth, data);
    renderRotation(rotation, data);
  };
})();
