(() => {
  let selectedName = "";
  const signed = (value, unit) =>
    new Intl.NumberFormat(undefined, {maximumFractionDigits: 2, minimumFractionDigits: 2,
      signDisplay: "exceptZero"}).format(value) + unit;

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  window.renderCurrency = function renderCurrency(payload) {
    const host = document.getElementById("currencyLens");
    if (!host) return;
    host.replaceChildren();
    if (!payload) return;
    const equities = payload.markets.filter(m => m.region !== "Crypto");
    const markets = equities.filter(m => m.dates?.length >= 2 && Number.isFinite(m.return) &&
      Number.isFinite(m.currency_breakdown?.fx_effect_pp));
    if (!markets.length) {
      host.append(element("p", equities.length ? "No matched index and FX histories for this period."
        : "Select an equity region to compare local and USD returns.", "fx-note"));
      return;
    }

    const movers = markets.filter(m => m.currency_breakdown.quote_currency !== "USD")
      .sort((a, b) => b.currency_breakdown.fx_effect_pp - a.currency_breakdown.fx_effect_pp);
    const menu = element("select");
    menu.id = "fxMarket";
    const label = element("label", "Inspect index");
    label.htmlFor = menu.id;
    const toolbar = element("div", null, "fx-toolbar");
    toolbar.append(label, menu);
    [...markets].sort((a, b) => a.name.localeCompare(b.name))
      .forEach(m => menu.add(new Option(m.name, m.name)));
    if (!markets.some(m => m.name === selectedName)) {
      const largest = movers.reduce((best, m) =>
        !best || Math.abs(m.currency_breakdown.fx_effect_pp) > Math.abs(best.currency_breakdown.fx_effect_pp)
          ? m : best, null);
      selectedName = (largest || markets[0]).name;
    }
    const detail = element("div", null, "fx-detail");
    detail.setAttribute("aria-live", "polite");

    function inspect(name) {
      const market = markets.find(m => m.name === name);
      if (!market) return;
      menu.value = selectedName = name;
      const fx = market.currency_breakdown;
      const equation = element("dl", null, "fx-equation");
      for (const [title, value] of [
        ["Index in " + fx.quote_currency, signed(fx.local_return_pct, "%")],
        ["FX contribution", signed(fx.fx_effect_pp, " pp")],
        ["Return in USD", signed(market.return, "%")]
      ]) {
        const cell = element("div");
        cell.append(element("dt", title), element("dd", value));
        equation.append(cell);
      }
      const note = fx.quote_currency === "USD"
        ? "This index is quoted in US dollars, so conversion adds zero percentage points."
        : `One ${fx.quote_currency} changed by ${signed(fx.spot_return_pct, "%")} in USD. The FX contribution includes ${signed(fx.interaction_pp, " pp")} from compounding with the index move.`;
      const period = market.dates[0] + " → " + market.dates.at(-1) + " · pp = percentage points · figures rounded";
      detail.replaceChildren(equation, element("p", note, "fx-note"), element("small", period, "fx-period"));
    }
    menu.addEventListener("change", () => inspect(menu.value));

    const moversList = element("div", null, "fx-movers");
    for (const [label, market, positive] of [
      ["Largest FX lift", movers[0], true], ["Largest FX drag", movers.at(-1), false]
    ]) {
      if (!market) continue;
      const effect = market.currency_breakdown.fx_effect_pp;
      if ((positive && effect < 0.005) || (!positive && effect > -0.005)) continue;
      const button = element("button");
      button.type = "button";
      button.className = positive ? "fx-lift" : "fx-drag";
      button.append(element("span", label), element("strong", signed(effect, " pp")), element("small", market.name));
      button.addEventListener("click", () => inspect(market.name));
      moversList.append(button);
    }
    if (moversList.childElementCount) host.append(moversList);
    const coverage = `${markets.length} of ${equities.length} loaded equity indices · ${movers.length} quoted outside USD`;
    host.append(toolbar, detail, element("p", coverage, "fx-coverage"));
    inspect(selectedName);
  };
})();
