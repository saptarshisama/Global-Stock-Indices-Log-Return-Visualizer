(() => {
  "use strict";
  const coverage = JSON.parse(document.getElementById("sectorCoverage").textContent);
  const supported = Object.keys(coverage);
  window.sectorLabel = name => Object.hasOwn(coverage, name) ? coverage[name] : "";
  const dialog = document.getElementById("sectorDrivers");
  if (!dialog) return;
  let activeRequest;
  const element = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const format = (value, unit, digits = 2, signed = true) => Number.isFinite(value)
    ? (signed && value > 0 ? "+" : "") + value.toFixed(digits) + unit : "—";
  const status = message => {
    const node = element("p", message, "sd-note");
    node.setAttribute("role", "status");
    return node;
  };

  function summary(host, entries) {
    const grid = element("dl", undefined, "sd-metrics");
    for (const [label, value] of entries) {
      const pair = element("div");
      pair.append(element("dt", label), element("dd", value));
      grid.append(pair);
    }
    host.append(grid);
  }

  function showData(host, data, market) {
    host.replaceChildren();
    const priced = data.rows.filter(row => row.change !== null).length;
    const metrics = [[(data.variation || "Index return") + " in " + data.currency, format(data.local, "%")]];
    if (data.weighted) {
      metrics.push(["Modeled impact", format(data.modeled, " pp")],
                   ["Unexplained move", format(data.residual, " pp")]);
    }
    if (data.currency !== "USD" && Number.isFinite(market.currency_breakdown?.fx_effect_pp)) {
      metrics.push(["Chart FX impact", format(market.currency_breakdown.fx_effect_pp, " pp")]);
    }
    summary(host, metrics);
    const note = data.weighted
      ? "Estimated from " + format(data.coverage, "%", 1, false) + " of " + (data.weight_basis || "index weight") + " on " + data.weight_date + " · " +
        priced + " of " + data.rows.length + " sectors priced. Impact is in percentage points (pp)."
      : priced + " of " + data.rows.length + " sectors priced." + (data.weight_date
        ? " Impact estimates require a start date within one year on or after the " + data.weight_date + " weight snapshot."
        : " These are broad NZX sector returns. The exchange publishes about one year of history.");
    host.append(status(note));
    if (!priced) host.append(status("Sector prices are unavailable for these exact trading dates."));
    const table = element("table", undefined, "sd-table");
    table.setAttribute("aria-label", "Sector drivers for " + market.name);
    const head = table.createTHead().insertRow();
    const labels = ["Sector", ...(data.weighted ? [data.weight_basis || "Weight"] : []), "Return", ...(data.weighted ? ["Impact"] : [])];
    for (const title of labels) {
      const th = element("th", title);
      th.scope = "col";
      head.append(th);
    }
    const body = table.createTBody();
    const measure = data.weighted ? "impact" : "change";
    const sorted = [...data.rows].sort((a,b) => (b[measure] ?? -Infinity) - (a[measure] ?? -Infinity));
    const maxImpact = Math.max(0, ...data.rows.map(row => Math.abs(row.impact || 0)));
    for (const item of sorted) {
      const row = body.insertRow();
      const th = element("th", item.sector);
      th.scope = "row";
      if (item.proxy) th.append(element("small", item.proxy));
      row.append(th);
      if (data.weighted) row.insertCell().textContent = format(item.weight, "%", 1, false);
      row.insertCell().textContent = format(item.change, "%");
      if (data.weighted) {
        const cell = row.insertCell();
        cell.textContent = format(item.impact, " pp");
        if (item.impact) {
          cell.className = item.impact > 0 ? "sd-positive" : "sd-negative";
          const track = element("span", undefined, "sd-impact");
          track.setAttribute("aria-hidden", "true");
          const bar = element("span");
          bar.style.width = (50 * Math.abs(item.impact) / maxImpact) + "%";
          track.append(bar);
          cell.append(track);
        }
      }
    }
    host.append(table);
    const details = element("details");
    details.append(element("summary", "Sources and calculation"));
    details.append(element("p", data.methodology || ("Local returns use Yahoo Finance adjusted closes on both displayed dates. " +
      "ETF proxies include distributions and may have different holdings from the benchmark sector. " +
      "Estimated impact uses the fixed reference weight multiplied by the sector return. " +
      "The unexplained move includes coverage gaps, weight changes and differences between the index and its proxies.")));
    const refs = [{name: data.source, url: data.source_url}];
    if (data.reference) refs.push(data.reference);
    for (const ref of refs) {
      const source = element("a", ref.name);
      source.href = ref.url;
      source.target = "_blank";
      source.rel = "noopener noreferrer";
      const line = element("p");
      line.append(source);
      details.append(line);
    }
    host.append(details);
  }

  dialog.addEventListener("close", () => {
    if (!dialog.open) activeRequest?.abort();
  });
  window.openSectorDrivers = async function openSectorDrivers(market, payload) {
    activeRequest?.abort();
    const controller = new AbortController();
    activeRequest = controller;
    const title = element("h2", market.name);
    title.id = "sectorDialogTitle";
    dialog.setAttribute("aria-labelledby", title.id);
    const close = element("button", "Close", "sd-close");
    close.type = "button";
    close.onclick = () => dialog.close();
    const heading = element("header", undefined, "sd-heading");
    const subheading = element("div");
    subheading.append(element("small", window.sectorLabel(market.name) || "Sector coverage"), title);
    heading.append(subheading, close);
    const host = element("div", undefined, "sd-content");
    const dates = market.dates || [];
    const start = dates[0], end = dates.at(-1);
    dialog.replaceChildren(heading, host);
    if (!dialog.open) dialog.showModal();
    if (!supported.includes(market.name)) {
      host.append(status("Sector attribution is unavailable for this index."));
      const choices = (payload?.markets || []).filter(m => supported.includes(m.name));
      if (choices.length) {
        host.append(element("p", "Explore a benchmark with sector coverage:"));
        for (const candidate of choices) {
          const button = element("button", candidate.name, "sd-choice");
          button.type = "button";
          button.onclick = () => window.openSectorDrivers(candidate, payload);
          host.append(button);
        }
      } else {
        host.append(element("p", "Select All markets to explore sector drivers for " + supported.join(", ") + "."));
      }
      return;
    }
    if (!start || !end || start >= end) {
      host.append(status("This selection needs two distinct trading dates."));
      return;
    }
    subheading.append(element("p", start + " → " + end));
    host.append(status("Loading sector returns…"));
    try {
      const query = new URLSearchParams({market: market.name, start, end});
      const res = await fetch("/api/sectors?" + query, {signal: controller.signal});
      if (!res.ok) throw new Error();
      const data = await res.json();
      if (!controller.signal.aborted) showData(host, data, market);
    } catch (error) {
      if (controller.signal.aborted) return;
      host.replaceChildren(status("Sector data could not be loaded."));
      const retry = element("button", "Try again", "sd-choice");
      retry.type = "button";
      retry.onclick = () => window.openSectorDrivers(market, payload);
      host.append(retry);
    }
  };
})();
