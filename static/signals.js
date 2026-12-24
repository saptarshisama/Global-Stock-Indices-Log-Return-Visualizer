(() => {
  const byId = id => document.getElementById(id);
  const tabs = [...document.querySelectorAll(".signal-tabs button")];
  let activePayload = null;
  let rendered = new Set();
  function paint(tab) {
    const id = tab.getAttribute("aria-controls");
    const group = id === "view-rotation" ? "view-breadth" : id;
    if (rendered.has(group) || !activePayload) return;
    try {
      if (group === "view-breadth") window.renderTrends(activePayload);
      if (group === "view-currency") window.renderCurrency(activePayload);
      if (group === "view-correlation") window.renderCorrelation(activePayload);
      rendered.add(group);
    } catch (error) {
      console.error("Analysis view unavailable", group, error);
      const area = byId(id).querySelector("h3 + div");
      area.textContent = "This analysis could not load for the selected period.";
    }
  }
  function activate(tab) {
    for (const item of tabs) {
      const selected = item === tab;
      item.tabIndex = selected ? 0 : -1;
      item.setAttribute("aria-selected", String(selected));
      byId(item.getAttribute("aria-controls")).hidden = !selected;
    }
    paint(tab);
  }
  tabs.forEach((tab, i) => {
    tab.onclick = () => activate(tab);
    tab.onkeydown = event => {
      const keys = {ArrowRight: (i+1) % tabs.length, ArrowLeft: (i+tabs.length-1) % tabs.length, Home: 0, End: tabs.length-1};
      if (!Object.hasOwn(keys, event.key)) return;
      event.preventDefault();
      const next = tabs[keys[event.key]];
      activate(next);
      next.focus();
    };
  });
  const picker = byId("driverIndex");
  function coverage() {
    const supported = new Set(window.sectorMarkets);
    const names = [...picker.options].filter(option => supported.has(option.value)).map(option => option.value);
    byId("driverCoverage").textContent = names.length
      ? "Sector coverage includes " + names.join(", ") + ". Contribution estimates depend on the dates and available price histories."
      : "No sector attribution is available for this selection. Choose All markets to browse coverage.";
  }
  byId("driverOpen").onclick = () => {
    const market = activePayload?.markets.find(m => m.name === picker.value);
    if (market) window.openSectorDrivers(market, activePayload);
  };
  window.renderMarketAnalysis = (body, statusText = "") => {
    activePayload = body;
    rendered.clear();
    ["breadth", "rotation", "currencyLens", "correlationLens"].forEach(id => byId(id).replaceChildren());
    byId("signalContext").textContent = body
      ? [body.region === "world" ? "All markets" : body.region.toUpperCase(), body.start + " → " + body.end, "USD"].join(" · ")
      : statusText;
    const previous = picker.value;
    const equities = (body?.markets || []).filter(m => m.region !== "Crypto");
    const supported = new Set(window.sectorMarkets);
    equities.sort((a,b) => Number(supported.has(b.name)) - Number(supported.has(a.name)) || a.name.localeCompare(b.name));
    picker.replaceChildren(...equities.map(m => new Option(m.name, m.name)));
    if (equities.some(m => m.name === previous)) picker.value = previous;
    picker.disabled = byId("driverOpen").disabled = !equities.length;
    if (body) coverage();
    else byId("driverCoverage").textContent = "";
    paint(tabs.find(tab => tab.getAttribute("aria-selected") === "true"));
  };
})();
