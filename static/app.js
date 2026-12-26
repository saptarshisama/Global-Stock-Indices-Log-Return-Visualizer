const $ = id => document.getElementById(id);
let payload=null, charts=[], chartForMarket=new Map(), hiddenMarkets=new Set(), loadSequence=0;
let economyPayload=null;
let rankedCountries = [], selectedCountry = "";
let visibleReturnRows = [];

function palette(){return document.documentElement.dataset.theme==="dark"
  ?{paper:"#171819",panel:"#1d1f21",ink:"#eeeae2",soft:"#d0cbc1",muted:"#aaa69d",grid:"#3d3e3e",blue:"#9bb4ff"}
  :{paper:"#fbfaf7",panel:"#fbfaf7",ink:"#171717",soft:"#33312d",muted:"#6c6a65",grid:"#dedbd3",blue:"#1645df"};}
function marketStyleId(market) {
  let hash = 2166136261;
  for (const character of market.name) hash = Math.imul(hash ^ character.charCodeAt(0), 16777619);
  return hash >>> 0;
}
function marketColor(market) {
  const hue = marketStyleId(market) % 360;
  const dark = document.documentElement.dataset.theme === "dark";
  return `hsl(${hue} 65% ${dark ? 70 : 33}%)`;
}
function marketDash(market) {
  return [[], [7, 3], [2, 3]][Math.floor(marketStyleId(market) / 360) % 3];
}
function params(){
  const period=$("period").value, p=new URLSearchParams({region:$("region").value,period});
  if(period==="custom"){
    const start=$("startDate").value,end=$("endDate").value;
    if(!start||!end)throw Error("Choose both dates.");
    if(start>=end)throw Error("Start date must be earlier than end date.");
    p.set("start",start);p.set("end",end);
  }
  return p;
}
function lineData(m){
  const origin=Date.parse(`${payload.start}T12:00:00Z`);
  return m.dates.map((d,i)=>({x:(Date.parse(`${d}T12:00:00Z`)-origin)/86400000,y:m.returns[i]}));
}
function commonOptions(){const p=palette();return {parsing:false,maintainAspectRatio:false,animation:false,
  interaction:{mode:"nearest",intersect:false,axis:"xy"},
  plugins:{legend:{display:false},tooltip:{mode:"nearest",intersect:false,position:"nearest",filter:(_item,index)=>index===0,backgroundColor:p.panel,borderColor:p.blue,borderWidth:1,
    titleColor:p.ink,bodyColor:p.soft,callbacks:{
      title:items=>{if(!items.length)return "";const day=items[0].parsed.x;return new Date(Date.parse(`${payload.start}T12:00:00Z`)+day*86400000).toLocaleDateString(undefined,{year:"numeric",month:"short",day:"numeric"});},
      label:c=>`${c.dataset.label}: ${c.parsed.y>=0?"+":""}${c.parsed.y.toFixed(2)}%`}}},
  scales:{x:{type:"linear",grid:{display:false},ticks:{color:p.muted,maxTicksLimit:7,callback:v=>new Date(Date.parse(`${payload.start}T12:00:00Z`)+v*86400000).toLocaleDateString(undefined,{month:"short",day:"numeric"})}},
    y:{grid:{color:p.grid},ticks:{color:p.muted,callback:v=>`${v>=0?"+":""}${v}%`}}}};}
const lineViews = new Map();
const regionTitles = {
  NAMER: "North America", LATAM: "Latin America", EMEA: "Europe, Middle East & Africa",
  APAC: "Asia Pacific", Crypto: "Crypto", "All markets": "All markets"
};

function percentile(sorted, fraction) {
  const position = (sorted.length - 1) * fraction;
  const index = Math.floor(position);
  return sorted[index] + (position - index) * (sorted[Math.ceil(position)] - sorted[index]);
}

function dailyDistribution(visibleMarkets) {
  const byDay = new Map();
  for (const market of visibleMarkets) {
    for (const {x, y} of lineData(market)) {
      if (!Number.isFinite(y)) continue;
      if (!byDay.has(x)) byDay.set(x, []);
      byDay.get(x).push(y);
    }
  }
  const required = Math.max(1, Math.ceil(visibleMarkets.length / 2));
  const points = [];
  for (const [x, values] of [...byDay].sort((a, b) => a[0] - b[0])) {
    if (values.length < required) continue;
    values.sort((a, b) => a - b);
    points.push({x, low: percentile(values, 0.25), mid: percentile(values, 0.5),
      high: percentile(values, 0.75), count: values.length});
  }
  return points;
}

function shortPlotDate(day) {
  const origin = Date.parse(payload.start + "T12:00:00Z");
  return new Date(origin + day * 86400000).toLocaleDateString(undefined,
    {month: "short", day: "numeric", timeZone: "UTC"});
}

function calendarTicks(startTime, span) {
  const day = 86400000;
  if (span < 70) {
    const step = [1, 2, 5, 7, 14, 21].find(days => span / days <= 4);
    const ticks = [];
    for (let offset = 0; offset <= span; offset += step) ticks.push({value:offset});
    return ticks;
  }
  const months = span / 30.44;
  const step = [1, 2, 3, 6, 12, 24, 60, 120].find(n => months / n <= 5) || Math.ceil(months / 60) * 12;
  const start = new Date(startTime);
  const cursor = new Date(startTime);
  cursor.setUTCDate(1);
  const firstMonth = start.getUTCFullYear() * 12 + start.getUTCMonth();
  cursor.setUTCMonth(cursor.getUTCMonth() + (step - firstMonth % step) % step);
  if (cursor < start) cursor.setUTCMonth(cursor.getUTCMonth() + step);
  const ticks = [];
  while (cursor.getTime() <= startTime + span * day) {
    ticks.push({value:(cursor.getTime() - startTime) / day});
    cursor.setUTCMonth(cursor.getUTCMonth() + step);
  }
  return ticks;
}

function addLineChart(container, markets, title) {
  const section = document.createElement("section");
  section.className = "region-chart";
  section.dataset.region = title;
  const header = document.createElement("header");
  header.className = "plot-heading";
  const heading = document.createElement("div");
  const kicker = document.createElement("div");
  kicker.className = "plot-kicker";
  const titleEl = document.createElement("h3");
  titleEl.textContent = regionTitles[title] || title;
  heading.append(kicker, titleEl);
  const metric = document.createElement("div");
  metric.className = "plot-metric";
  const amount = document.createElement("strong");
  const description = document.createElement("small");
  metric.append(amount, description);
  header.append(heading, metric);

  const wrap = document.createElement("div");
  wrap.className = "region-canvas";
  const canvas = document.createElement("canvas");
  canvas.setAttribute("role", "img");
  wrap.append(canvas);
  const controls = document.createElement("div");
  controls.className = "plot-controls";
  const label = document.createElement("label");
  label.textContent = "Trace ";
  const select = document.createElement("select");
  select.className = "plot-select";
  select.setAttribute("aria-label", "Trace for " + titleEl.textContent);
  select.add(new Option("Market median", "median"));
  select.add(new Option("Individual lines", "individual"));
  const group = document.createElement("optgroup");
  group.label = "Follow a market";
  for (const market of [...markets].sort((a,b) => a.name.localeCompare(b.name))) {
    group.append(new Option(market.name, market.name));
  }
  select.append(group);
  const key = payload.region + "/" + title;
  select.value = lineViews.get(key) || "median";
  if (select.selectedIndex < 0) select.value = "median";
  label.append(select);
  const legend = document.createElement("span");
  legend.className = "plot-legend";
  const drivers = document.createElement("button");
  drivers.className = "sector-trigger";
  drivers.type = "button";
  drivers.textContent = "Sector drivers";
  drivers.onclick = () => {
    const market = markets.find(item => item.name === select.value);
    if (market) window.openSectorDrivers(market, payload);
  };
  controls.append(label, drivers, legend);
  section.append(header, wrap, controls);
  container.append(section);

  const opts = commonOptions();
  opts.onClick = (_event, hits, chart) => {
    if (!hits.length) return;
    const dataset = chart.data.datasets[hits[0].datasetIndex];
    const clicked = markets.find(m => m.name === dataset.label && window.sectorLabel(m.name));
    if (clicked) window.openSectorDrivers(clicked, payload);
  };
  const startTime = Date.parse(payload.start + "T12:00:00Z");
  const endTime = Date.parse(payload.end + "T12:00:00Z");
  opts.scales.x.min = 0;
  opts.scales.x.max = Math.max(1, (endTime - startTime) / 86400000);
  const span = opts.scales.x.max;
  opts.scales.x.afterBuildTicks = axis => { axis.ticks = calendarTicks(startTime, span); };
  opts.scales.x.ticks.precision = 0;
  opts.scales.x.ticks.callback = day => {
    if (span < 70) return shortPlotDate(day);
    const date = new Date(startTime + day * 86400000);
    const month = date.toLocaleDateString(undefined, {month:"short", timeZone:"UTC"});
    if (span >= 360 || date.getUTCMonth() === 0) return month + " ’" + String(date.getUTCFullYear()).slice(-2);
    return month;
  };
  opts.scales.x.ticks.maxTicksLimit = 5;
  opts.scales.y.ticks.maxTicksLimit = 5;
  opts.scales.y.grid.color = context => context.tick.value === 0 ? palette().muted : palette().grid;
  opts.scales.y.grid.lineWidth = context => context.tick.value === 0 ? 1.3 : 0.6;
  const chart = new Chart(canvas, {type:"line", data:{datasets:[]}, options:opts});
  const chartIndex = charts.length;
  charts.push(chart);
  markets.forEach(market => chartForMarket.set(market.name, chartIndex));

  function updatePanel() {
    const visible = markets.filter(m => !hiddenMarkets.has(m.name));
    for (const option of group.children) option.disabled = hiddenMarkets.has(option.value);
    if (select.selectedOptions[0]?.disabled) select.value = "median";
    lineViews.set(key, select.value);
    const individual = select.value === "individual";
    const selected = visible.find(m => m.name === select.value);
    const sectorAction = window.sectorLabel(selected?.name);
    drivers.hidden = !sectorAction;
    drivers.textContent = sectorAction;
    const distribution = dailyDistribution(visible);
    const latest = distribution.at(-1);
    section.dataset.band = String(!individual && visible.length > 1 && Boolean(latest));
    const css = getComputedStyle(section);
    const accent = css.getPropertyValue("--plot-accent").trim() || palette().blue;
    const fill = css.getPropertyValue("--plot-fill").trim() || "rgba(110,144,195,.17)";
    const ink = palette().ink;
    const datasets = [];
    const exportLegend = [];
    function addSeries(label, data, color, style = {}) {
      datasets.push({label, data, borderColor:color, backgroundColor:color, borderWidth:2,
        pointRadius:data.length === 1 ? 3 : 0, pointHitRadius:8, pointHoverRadius:4, ...style});
    }
    if (visible.length && !individual && latest && !(selected && visible.length === 1)) {
      if (visible.length > 1) {
        const low = distribution.map(p => ({x:p.x, y:p.low, count:p.count}));
        const high = distribution.map(p => ({x:p.x, y:p.high, count:p.count}));
        addSeries("25th percentile", low, fill, {borderWidth:0, pointHoverRadius:0, order:3});
        addSeries("75th percentile", high, fill, {borderWidth:0, pointHoverRadius:0, fill:"-1", order:3});
        exportLegend.push({label:"Middle 50% of observed returns", color:accent, fill:true});
      }
      const medianLabel = visible.length === 1 ? visible[0].name : "Market median";
      const color = selected ? palette().muted : accent;
      addSeries(medianLabel, distribution.map(p => ({x:p.x, y:p.mid, count:p.count})), color,
        {borderWidth:selected ? 1.4 : 2.8, borderDash:selected ? [4, 4] : [], order:2});
      exportLegend.push({label:medianLabel + "  " + percent(latest.mid), color, dash:selected ? [4,4] : []});
    }
    if (individual || selected) {
      for (const m of individual ? visible : [selected]) {
        const color = individual ? marketColor(m) : ink;
        const dash = individual ? marketDash(m) : [];
        addSeries(m.name, lineData(m), color, {borderWidth:individual ? 1.65 : 2.6, borderDash:dash, order:1});
        exportLegend.push({label:m.name + "  " + percent(m.return), color, dash});
      }
    }
    chart.data.datasets = datasets;
    chart.options.plugins.tooltip.filter = (item, i, items) => {
      const eligible = candidate => candidate.dataset.order !== 3;
      const first = items.findIndex(eligible);
      return i === Math.max(0, first);
    };
    chart.options.plugins.tooltip.callbacks.label = c => {
      const n = c.raw.count;
      return c.dataset.label + ": " + percent(c.parsed.y) + (n ? " · " + n + " reporting" : "");
    };
    kicker.textContent = (title in regionTitles && title !== "All markets" && title !== "Crypto" ? title + " · " : "") +
      visible.length + (visible.length !== markets.length ? " of " + markets.length : "") + (markets.length === 1 ? " market" : " markets");
    const result = selected ? selected.return : latest?.mid;
    amount.textContent = percent(result);
    const metricName = selected ? selected.name : "Median";
    const asOf = selected ? selected.dates.at(-1) : latest ? shortPlotDate(latest.x) : "";
    description.textContent = asOf ? metricName + " · " + asOf : "No observations";
    if (!visible.length) legend.textContent = "Show a market in the market key.";
    else if (individual) legend.textContent = "Individual market returns";
    else if (visible.length === 1) legend.textContent = visible[0].name;
    else legend.textContent = selected ? "Shaded: middle 50% · dashed: median" : "Shaded: middle 50%";
    canvas.setAttribute("aria-label", titleEl.textContent + ". " + description.textContent + ": " + amount.textContent + ". " + legend.textContent);
    chart.$panelTitle = titleEl.textContent;
    chart.$panelCaption = [kicker.textContent, select.selectedOptions[0].textContent, description.textContent, amount.textContent].join(" · ");
    chart.$exportLegend = exportLegend;
    chart.update("none");
  }
  chart.$setMarkets = updatePanel;
  select.addEventListener("change", updatePanel);
  updatePanel();
}

let rankPage = 0;
let riskSelection = "";

function marketReturnRow(market) {
  const match = market.name.match(/^(.+) \(([^()]+)\)$/);
  if (market.region === "Crypto") {
    return {name: match?.[2] || market.name, country: "—", market};
  }
  const area = match?.[2];
  const country = market.country || {USA: "United States", UK: "United Kingdom", HK: "Hong Kong"}[area]
    || area || (market.name === "STOXX Europe 600" ? "Europe" : "—");
  return {name: match?.[1] || market.name, country, market};
}

function returnComparison(container) {
  const panel = document.createElement("div");
  panel.className = "return-comparison";
  const controls = document.createElement("div");
  controls.className = "return-comparison-controls";
  const search = document.createElement("input");
  search.type = "search";
  search.placeholder = "Search by market or country";
  search.setAttribute("aria-label", "Search by market or country");
  const count = document.createElement("span");
  count.setAttribute("role", "status");
  controls.append(search, count);

  const table = document.createElement("table");
  table.setAttribute("aria-label", "Cumulative USD returns by market and country");
  const header = table.createTHead().insertRow();
  for (const title of ["Market", "Country / area", "Return"]) {
    const column = document.createElement("th");
    column.scope = "col";
    column.textContent = title;
    header.append(column);
  }
  header.cells[2].setAttribute("aria-sort", "descending");
  const body = table.createTBody();
  const more = document.createElement("button");
  more.type = "button";
  more.className = "return-comparison-more";
  const empty = document.createElement("p");
  empty.textContent = "No markets match your search.";
  panel.append(controls, table, empty, more);
  container.append(panel);

  const rows = payload.markets.map(marketReturnRow)
    .sort((a, b) => b.market.return - a.market.return || a.name.localeCompare(b.name));
  const initialLimit = 10;
  let showAll = false;
  function render() {
    const query = search.value.trim().toLowerCase();
    const matches = rows.filter(({name, country, market}) =>
      `${name} ${country} ${market.name}`.toLowerCase().includes(query));
    visibleReturnRows = showAll ? matches : matches.slice(0, initialLimit);
    count.textContent = `${visibleReturnRows.length} of ${matches.length} markets`;
    body.replaceChildren();
    empty.hidden = matches.length > 0;
    table.hidden = !empty.hidden;
    more.hidden = matches.length <= initialLimit || showAll;
    more.textContent = `Show all ${matches.length} markets`;
    $("snapshot").disabled = visibleReturnRows.length === 0;
    for (const {name, country, market} of visibleReturnRows) {
      const row = body.insertRow();
      const label = document.createElement("th");
      label.scope = "row";
      const sectorAction = window.sectorLabel(market.name);
      if (sectorAction) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = name;
        button.setAttribute("aria-label", `${name} · ${sectorAction}`);
        button.onclick = () => window.openSectorDrivers(market, payload);
        label.append(button);
      } else {
        label.textContent = name;
      }
      row.append(label);
      row.insertCell().textContent = country;
      const change = row.insertCell();
      change.textContent = percent(market.return);
      if (market.return) change.classList.add(market.return > 0 ? "positive" : "negative");
    }
  }
  search.oninput = () => {
    showAll = false;
    render();
  };
  more.onclick = () => {
    showAll = true;
    render();
    const nextRow = body.rows[initialLimit];
    nextRow.tabIndex = -1;
    nextRow.focus();
  };
  render();
}

function analyticPanel(container, label) {
  const panel = document.createElement("section");
  panel.className = "analytic-panel";
  const toolbar = document.createElement("div");
  toolbar.className = "analytic-toolbar";
  const plot = document.createElement("div");
  plot.className = "analytic-canvas";
  const canvas = document.createElement("canvas");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", label);
  plot.append(canvas);
  const caption = document.createElement("p");
  caption.className = "analytic-caption";
  caption.setAttribute("role", "status");
  panel.append(toolbar, plot, caption);
  container.append(panel);
  return {toolbar, plot, canvas, caption};
}

function rankedChart(container) {
  const p = palette();
  const sorted = [...payload.markets].sort((a, b) => b.return - a.return || a.name.localeCompare(b.name));
  const {toolbar, plot, canvas, caption} = analyticPanel(container, "Market returns, ordered from highest to lowest");
  const label = document.createElement("span");
  label.setAttribute("aria-live", "polite");
  const previous = document.createElement("button");
  const next = document.createElement("button");
  previous.textContent = "Previous";
  next.textContent = "Next";
  toolbar.append(label, previous, next);
  const size = 8;
  const pages = Math.ceil(sorted.length / size);
  rankPage = Math.min(rankPage, pages - 1);
  let visible = [];
  const magnitude = Math.max(1, ...sorted.map(market => Math.abs(market.return)));
  const labels = {
    id: "rankedReturnLabels",
    afterDatasetsDraw(chart) {
      const {ctx, chartArea, scales} = chart;
      ctx.save();
      visible.forEach((market, i) => {
        const y = scales.y.getPixelForValue(i) - 10;
        ctx.fillStyle = p.muted;
        ctx.textAlign = "left";
        ctx.font = "11px monospace";
        ctx.fillText(String(rankPage * size + i + 1).padStart(2, "0"), chartArea.left, y);
        ctx.fillStyle = p.ink;
        ctx.font = "14px Georgia, serif";
        ctx.fillText(market.name, chartArea.left + 23, y, Math.max(50, chartArea.width - 96));
        ctx.textAlign = "right";
        ctx.font = "bold 12px monospace";
        ctx.fillText(percent(market.return), chartArea.right, y);
      });
      ctx.restore();
    }
  };
  const chart = new Chart(canvas, {
    type: "bar", data: {labels: [], datasets: [{data: [], barThickness: 5, borderRadius: 3}]},
    plugins: [labels],
    options: {indexAxis: "y", maintainAspectRatio: false, animation: false, layout: {padding: {top: 12, left: 4, right: 7}},
      onClick(event, _items, chart) {
        const {top, bottom, left, right} = chart.chartArea;
        if (event.y < top || event.y > bottom || event.x < left || event.x > right) return;
        const market = visible[chart.scales.y.getValueForPixel(event.y)];
        if (market && window.sectorLabel(market.name)) window.openSectorDrivers(market, payload);
      },
      plugins: {legend: {display: false}, tooltip: {enabled: false}},
      scales: {
        x: {min: -magnitude * 1.05, max: magnitude * 1.05, grid: {color: tick => tick.tick.value === 0 ? p.muted : "transparent"},
          ticks: {color: p.muted, maxTicksLimit: 5, callback: value => Math.abs(value) === magnitude * 1.05 ? "" : value + "%"}},
        y: {display: false, offset: true}
      }}
  });
  charts.push(chart);
  function showPage(index) {
    rankPage = index;
    visible = sorted.slice(index * size, (index + 1) * size);
    plot.style.height = (visible.length * 49 + 54) + "px";
    const range = `Ranks ${index * size + 1}–${index * size + visible.length} of ${sorted.length}`;
    label.textContent = range;
    previous.disabled = index === 0;
    next.disabled = index + 1 === pages;
    chart.data.labels = visible.map(m => m.name);
    chart.data.datasets[0].data = visible.map(m => m.return);
    chart.data.datasets[0].backgroundColor = visible.map(m => m.return >= 0 ? p.blue : (document.documentElement.dataset.theme === "dark" ? "#eea282" : "#ab593a"));
    chart.$panelTitle = range;
    chart.$panelCaption = "Cumulative return in USD";
    canvas.setAttribute("aria-label", range + ". " + visible.map(m => m.name + " " + percent(m.return)).join(", "));
    chart.resize();
    chart.update("none");
  }
  previous.onclick = () => showPage(rankPage - 1);
  next.onclick = () => showPage(rankPage + 1);
  showPage(rankPage);
  caption.textContent = "Bars share one scale across pages. Select an equity index row to inspect its sectors.";
}

function riskChart(container) {
  const p = palette();
  const {toolbar, plot, canvas, caption} = analyticPanel(container, "Annualised volatility versus cumulative return in USD");
  plot.style.height = "clamp(300px, 39vw, 470px)";
  const markets = payload.markets.filter(m => Number.isFinite(m.volatility) && Number.isFinite(m.return));
  if (!markets.length) {
    plot.hidden = true;
    caption.textContent = "Volatility is unavailable for this selection.";
    return;
  }
  const label = document.createElement("label");
  label.textContent = "Inspect market ";
  const select = document.createElement("select");
  select.add(new Option("All markets", ""));
  [...markets].sort((a,b) => a.name.localeCompare(b.name)).forEach(m => select.add(new Option(m.name, m.name)));
  if (markets.some(m => m.name === riskSelection)) select.value = riskSelection;
  label.append(select);
  toolbar.append(label);
  const sectorButton = document.createElement("button");
  sectorButton.type = "button";
  sectorButton.textContent = "Sector drivers";
  sectorButton.onclick = () => {
    const selected = markets.find(m => m.name === select.value);
    if (selected) window.openSectorDrivers(selected, payload);
  };
  toolbar.append(sectorButton);
  const points = markets.map(m => ({x: m.volatility, y: m.return, market: m}));
  const chart = new Chart(canvas, {
    type: "scatter",
    data: {datasets: [{data: points}]},
    options: {maintainAspectRatio: false, animation: false,
      onClick: (_event, elements) => {
        if (elements.length) { select.value = markets[elements[0].index].name; inspect(); }
      },
      plugins: {legend: {display: false}, tooltip: {displayColors: false, callbacks: {
        label: c => [c.raw.market.name, percent(c.raw.y) + " return", c.raw.x.toFixed(1) + "% volatility"]
      }}},
      scales: {
        x: {beginAtZero: true, title: {display: true, text: "Annualised volatility (%)", color: p.soft}, grid: {color: p.grid}, ticks: {color: p.muted, maxTicksLimit: 6}},
        y: {title: {display: true, text: "Cumulative return (%)", color: p.soft}, grid: {color: c => c.tick.value === 0 ? p.muted : p.grid}, ticks: {color: p.muted, maxTicksLimit: 7}}
      }}
  });
  charts.push(chart);
  function inspect() {
    riskSelection = select.value;
    const series = chart.data.datasets[0];
    series.pointBackgroundColor = markets.map(m => !riskSelection || m.name === riskSelection ? p.blue : p.grid);
    series.pointRadius = markets.map(m => m.name === riskSelection ? 8 : 4);
    series.pointBorderWidth = markets.map(m => m.name === riskSelection ? 2 : 1);
    series.pointBorderColor = markets.map(m => m.name === riskSelection ? p.ink : p.panel);
    const selected = markets.find(m => m.name === riskSelection);
    const sectorAction = window.sectorLabel(selected?.name);
    sectorButton.hidden = !sectorAction;
    sectorButton.textContent = sectorAction;
    caption.textContent = selected
      ? `${selected.name} · ${percent(selected.return)} return · ${selected.volatility.toFixed(2)}% annualised volatility`
      : `${markets.length} markets · Select a point or choose a market to inspect its return and volatility.`;
    chart.$panelTitle = selected?.name || "All plotted markets";
    chart.$panelCaption = selected ? caption.textContent : `${markets.length} markets · annualised volatility and cumulative return`;
    chart.$exportLegend = (selected ? [selected] : markets).map(m => ({
      label: `${m.name} · ${percent(m.return)} · ${m.volatility.toFixed(1)}% vol.`,
      color: p.blue
    }));
    chart.update("none");
  }
  select.onchange = inspect;
  inspect();
}
function draw(){
  charts.forEach(c=>c.destroy());charts=[];chartForMarket.clear();
  visibleReturnRows = [];
  const box=$("chartPanels");box.replaceChildren();
  const type=$("chartType").value;
  if(type==="regions"){
    const groupOrder=["NAMER","LATAM","EMEA","APAC","Crypto"];
    const present=groupOrder.filter(r=>payload.markets.some(m=>m.region===r));
    present.forEach(r=>addLineChart(box,payload.markets.filter(m=>m.region===r),r));
    $("chartTitle").textContent="Regional market returns";
    $("chartHelp").textContent="Line: daily median USD return. Band: middle 50%. Each region has its own scale. Dates require at least half its markets to report.";
  } else if(type==="line"){
    returnComparison(box);
    $("chartTitle").textContent="Market & country returns";
    $("chartHelp").textContent="Percentage gain or loss in USD over the selected period.";
  } else if(type==="bar"){
    rankedChart(box);$("chartTitle").textContent="Return ranking";
    $("chartHelp").textContent="Markets ordered by cumulative USD return over the selected period.";
  } else {
    riskChart(box);$("chartTitle").textContent="Risk vs. return";
    $("chartHelp").textContent="Further right means more volatility. Higher means a larger cumulative USD return.";
  }
  renderKey();$("snapshot").disabled=!charts.length && !visibleReturnRows.length;
}
function renderKey(){
  const list=$("marketList");list.replaceChildren();
  const lineMode = $("chartType").value === "regions";
  list.closest(".market-section").hidden = !lineMode;
  if (!lineMode) return;
  const query=$("marketSearch").value.trim().toLowerCase();
  const groups=new Map();
  payload.markets.forEach(market=>{
    if(query&&!`${market.name} ${market.region}`.toLowerCase().includes(query))return;
    if(!groups.has(market.region))groups.set(market.region,[]);
    groups.get(market.region).push(market);
  });
  if(!groups.size){list.innerHTML='<div class="empty">No markets match that search.</div>';return;}
  for(const [region,items] of groups){
    const group=document.createElement("details");group.className="market-region";group.open=!!query;
    const summary=document.createElement("summary");
    const regionName=document.createElement("span");regionName.textContent=region;
    const regionCount=document.createElement("span");regionCount.textContent=`${items.length} ${items.length===1?"market":"markets"}`;
    summary.append(regionName,regionCount);
    const rows=document.createElement("div");rows.className="market-region-items";
    items.forEach(market=>{
      const row=document.createElement("div");row.className="market-toggle";
      const check=document.createElement("input");check.type="checkbox";check.checked=!hiddenMarkets.has(market.name);
      check.setAttribute("aria-label", "Show " + market.name);
      const swatch = document.createElement("i");
      swatch.className = "swatch";
      const dash = marketDash(market);
      const stroke = !dash.length ? "solid" : dash[0] === 2 ? "dotted" : "dashed";
      swatch.style.cssText = `width:21px;height:0;border-radius:0;border-top:2px ${stroke} ${marketColor(market)}`;
      const sectorAction = window.sectorLabel(market.name);
      const name=document.createElement(sectorAction ? "button" : "span");
      name.className="market-name";name.textContent=market.name;
      if (name.tagName === "BUTTON") {
        name.type = "button";
        name.setAttribute("aria-label", sectorAction + " for " + market.name);
        name.onclick = () => window.openSectorDrivers(market, payload);
      }
      const ret=document.createElement("span");ret.className=`market-return ${market.return>=0?"positive":"negative"}`;ret.textContent=`${market.return>=0?"+":""}${market.return.toFixed(1)}%`;
      check.addEventListener("change", () => {
        if (check.checked) hiddenMarkets.delete(market.name);
        else hiddenMarkets.add(market.name);
        charts[chartForMarket.get(market.name)]?.$setMarkets();
      });
      row.append(check,swatch,name,ret);rows.append(row);
    });
    group.append(summary,rows);list.append(group);
  }
}
function summary(){
  $("periodLabel").textContent=`${payload.start} → ${payload.end}`;
  $("marketCount").textContent=`${payload.markets.length} / ${payload.requested}`;
  const misses=[...payload.failed.map(x=>`${x.name}: ${x.reason}`),...payload.fx_failed.map(x=>`${x.currency} FX: ${x.reason}`)];
  $("failureNote").textContent=misses.length?`Unavailable (${misses.length}): ${misses.join(" · ")}`:"All requested market histories loaded.";
}
function money(value){
  if(value==null||!Number.isFinite(value))return "—";
  const abs=Math.abs(value);
  if(abs>=1e12)return `$${(value/1e12).toFixed(2)}T`;
  if(abs>=1e9)return `$${(value/1e9).toFixed(1)}B`;
  if(abs>=1e6)return `$${(value/1e6).toFixed(1)}M`;
  return `$${Math.round(value).toLocaleString()}`;
}
function percent(value){return value==null||!Number.isFinite(value)?"—":`${value>=0?"+":""}${value.toFixed(2)}%`;}
const countryRankings = {
  exports: ["exports_usd", "exports_year", money],
  imports: ["imports_usd", "imports_year", money],
  export_growth: ["export_growth_pct", "export_growth_year", percent],
  import_growth: ["import_growth_pct", "import_growth_year", percent],
  trade_surplus: ["trade_balance_usd", "trade_year", money],
  trade_deficit: ["trade_balance_usd", "trade_year", money],
  gdp: ["gdp_usd", "gdp_year", money]
};

function countryValue(value, year, formatter) {
  if (value == null) return "Unavailable";
  return formatter(value) + (year ? " · " + year : "");
}

function countryNode(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function countryFacts(facts) {
  const list = countryNode("dl", null, "country-facts");
  for (const [label, value] of facts) {
    const item = countryNode("div");
    item.append(countryNode("dt", label), countryNode("dd", value));
    list.append(item);
  }
  return list;
}

function selectCountry(index, focus = false) {
  const row = rankedCountries[index];
  if (!row) return;
  const rail = $("countryRail");
  const buttons = Array.from(rail.children);
  selectedCountry = row.code;
  buttons.forEach((button, i) => {
    button.setAttribute("aria-pressed", String(i === index));
    button.tabIndex = i === index ? 0 : -1;
  });
  const button = buttons[index];
  const left = button.offsetLeft;
  if (left < rail.scrollLeft) rail.scrollLeft = left;
  if (left + button.offsetWidth > rail.scrollLeft + rail.clientWidth) {
    rail.scrollLeft = left + button.offsetWidth - rail.clientWidth;
  }
  if (focus) button.focus({preventScroll: true});
  $("countryPosition").textContent = row.country + " · " + (index + 1) + " of " + buttons.length;
  $("countryPrevious").disabled = index === 0;
  $("countryNext").disabled = index === buttons.length - 1;

  const profile = countryNode("article", null, "country-profile");
  const heading = countryNode("header");
  heading.append(countryNode("h4", row.country), countryNode("span", [row.region?.toUpperCase(), row.currency_name, row.currency_code].filter(Boolean).join(" · ")));
  profile.append(heading);
  const hasObservations = ["gdp_usd","gdp_growth_pct","gdp_per_capita_usd","inflation_pct","exports_usd","imports_usd","export_growth_pct","import_growth_pct","trade_to_gdp_pct","usd_exchange_rate"].some(key => row[key] != null);
  const sourceNotes = {
    saved: "Showing saved World Bank observations while the live feed is unavailable.",
    mixed: "Includes saved World Bank observations where the live feed has gaps.",
    official_snapshot: "Annual snapshot from Taiwan’s official statistical releases.",
    unavailable: "No annual observations were available for this economy."
  };
  const sourceNote = sourceNotes[row.indicator_status];
  if (sourceNote) profile.append(countryNode("p", sourceNote, "country-feed"));
  if (row.sources?.length) {
    const sources = countryNode("details");
    sources.append(countryNode("summary", "Official sources"));
    const list = countryNode("ul");
    for (const source of row.sources) {
      const link = countryNode("a", source.name);
      link.href = source.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      const item = countryNode("li");
      item.append(link);
      list.append(item);
    }
    sources.append(list);
    profile.append(sources);
  }
  if (hasObservations) {
    profile.append(countryFacts([
      ["GDP", countryValue(row.gdp_usd, row.gdp_year, money)],
      ["Exports", countryValue(row.exports_usd, row.exports_year, money)],
      ["Imports", countryValue(row.imports_usd, row.imports_year, money)],
      ["Trade balance", countryValue(row.trade_balance_usd, row.trade_year, money)]
    ]));
    const details = countryNode("details");
    details.append(countryNode("summary", "Growth, income & exchange rate"), countryFacts([
      ["GDP growth", countryValue(row.gdp_growth_pct, row.gdp_growth_year, percent)],
      ["GDP per capita", countryValue(row.gdp_per_capita_usd, row.gdp_per_capita_year, money)],
      ["Inflation", countryValue(row.inflation_pct, row.inflation_year, percent)],
      ["Export growth", countryValue(row.export_growth_pct, row.export_growth_year, percent)],
      ["Import growth", countryValue(row.import_growth_pct, row.import_growth_year, percent)],
      ["Trade / GDP", countryValue(row.trade_to_gdp_pct, row.trade_to_gdp_year, value => value.toFixed(1) + "%")],
      ["Annual exchange rate", countryValue(row.usd_exchange_rate, row.exchange_year, value => "1 USD ≈ " + value.toLocaleString(undefined, {maximumFractionDigits: 4}) + " " + row.currency_code)]
    ]));
    profile.append(details);
  } else if (!sourceNote) {
    profile.append(countryNode("p", "No annual observations are available for this economy in the current data."));
  }
  if (row.benchmark) {
    const feed = countryNode("p", null, "country-feed");
    const sectorAction = window.sectorLabel(row.benchmark);
    if (row.index_available && sectorAction) {
      const trigger = countryNode("button", row.benchmark + " · " + sectorAction, "sector-trigger");
      trigger.type = "button";
      const note = countryNode("span");
      note.setAttribute("role", "status");
      trigger.onclick = () => {
        const market = payload?.markets.find(m => m.name === row.benchmark);
        if (market) window.openSectorDrivers(market, payload);
        else note.textContent = " This index needs a loaded price history for the selected period.";
      };
      feed.append(trigger, note);
    } else {
      feed.textContent = row.benchmark + (row.index_available ? "" : " · economic data only");
    }
    profile.append(feed);
  }
  $("countryData").replaceChildren(profile);
}

function renderCountryData(e) {
  const rows = e?.countries || [];
  const region = $("countryRegionFilter");
  const priorRegion = region.value;
  const regions = Array.from(new Set(rows.map(row => row.region).filter(Boolean))).sort();
  region.replaceChildren(new Option("All regions", "all"), ...regions.map(code => new Option(code.toUpperCase(), code)));
  region.value = regions.includes(priorRegion) ? priorRegion : "all";
  $("countryRegionLabel").hidden = regions.length <= 1;
  $("countryCount").textContent = rows.length ? rows.length + " economies · annual data" : "";
  const query = $("countrySearch").value.trim().toLocaleLowerCase();
  const sort = $("countrySort").value;
  const [key, yearKey, format] = countryRankings[sort];
  const direction = sort === "trade_deficit" ? 1 : -1;
  rankedCountries = rows.filter(row => {
    const terms = [row.country, row.code, row.currency_code, row.currency_name, row.benchmark].join(" ").toLocaleLowerCase();
    return (region.value === "all" || region.value === row.region) && terms.includes(query);
  }).sort((a, b) => {
    if (a[key] == null && b[key] != null) return 1;
    if (b[key] == null && a[key] != null) return -1;
    return (a[key] - b[key]) * direction || a.country.localeCompare(b.country);
  });
  const rail = $("countryRail");
  rail.replaceChildren();
  if (rows.length && rankedCountries.length !== rows.length) {
    $("countryCount").textContent = rankedCountries.length + " of " + rows.length + " economies · annual data";
  }
  $("countryNav").hidden = !rankedCountries.length;
  if (!rankedCountries.length) {
    const message = rows.length ? "No countries match your search and region." : (e?.message || "Country data is unavailable for this selection.");
    $("countryData").replaceChildren(countryNode("p", message, "empty"));
    return;
  }
  rankedCountries.forEach((row, index) => {
    const button = countryNode("button");
    button.type = "button";
    button.append(countryNode("strong", row.country), countryNode("span", countryValue(row[key], row[yearKey], format)));
    button.addEventListener("click", () => selectCountry(index));
    rail.append(button);
  });
  selectCountry(Math.max(0, rankedCountries.findIndex(row => row.code === selectedCountry)));
}
function renderEconomy(body, updateCountries = true){
  economyPayload=body;
  const e=body.economy, board=body.leaderboard, cards=$("economyCards");
  const regionLabels={world:"All markets",apac:"APAC",emea:"EMEA",namer:"NAMER",latam:"LATAM",crypto:"Crypto"};
  $("economyTitle").textContent=`${regionLabels[body.region]||"Selected region"} economy`;
  if (updateCountries) renderCountryData(e);
  if(!e?.available){
    cards.innerHTML=`<div class="empty">${e?.message||"Regional indicators are temporarily unavailable."}</div>`;
    $("economyPeriod").textContent="Annual indicators";
    $("economyNote").textContent="";
  }else{
    const values=[
      ["GDP",money(e.gdp_usd),"Current US dollars"],
      ["GDP growth",percent(e.gdp_growth_pct),"GDP weighted · annual"],
      ["GDP per capita",money(e.gdp_per_capita_usd),"Current US dollars"],
      ["Inflation",percent(e.inflation_pct),"GDP weighted · annual"],
      ["Regional MoM return",board?.available?percent(board.average_return):"—","Equal weight · USD"],
    ];
    cards.replaceChildren(...values.map(([label,value,detail])=>{
      const card=document.createElement("div");card.className="economy-card";
      const k=document.createElement("span");k.className="metric-label";k.textContent=label.toUpperCase();
      const v=document.createElement("strong");v.textContent=value;
      const d=document.createElement("small");d.textContent=detail;
      card.append(k,v,d);return card;
    }));
    const years=e.year_from&&e.year_to?(e.year_from===e.year_to?e.year_to:`${e.year_from}–${e.year_to}`):"latest available years";
    $("economyPeriod").textContent = body.annualRefreshFailed
      ? `Previously loaded annual indicators · ${years} · refresh failed`
      : `Annual indicators · ${years}`;
    const c=e.coverage||{};
    $("economyNote").textContent=`${e.source} · GDP ${c.gdp||0}/${c.markets||0} · exports ${c.exports||0} · imports ${c.imports||0} · real trade growth ${c.export_growth||0}/${c.import_growth||0}. Each country shows its latest available year. Trade balance uses matching export and import years.`;
  }
  if(!board?.available){
    $("leaderMonthTop").textContent="";$("leaderMonthBottom").textContent="";
    ["topCountries","bottomCountries"].forEach(id=>$(id).innerHTML=`<div class="empty">${board?.message||"Monthly country returns are unavailable."}</div>`);
    return;
  }
  const suffix=`· ${board.month}`;
  $("leaderMonthTop").textContent=suffix;$("leaderMonthBottom").textContent=suffix;
  for(const [id,items] of [["topCountries",board.top],["bottomCountries",board.bottom]]){
    const list=$(id);list.replaceChildren();
    if(!items?.length){list.innerHTML='<div class="empty">No country returns available for this month.</div>';continue;}
    items.forEach((item,index)=>{
      const row=document.createElement("div");row.className="leader-row";
      const rank=document.createElement("span");rank.className="leader-rank";rank.textContent=String(index+1).padStart(2,"0");
      const info=document.createElement("div");info.className="leader-info";
      const country=document.createElement("strong");country.textContent=item.country;
      const market=document.createElement("small");market.textContent=item.market;
      info.append(country,market);
      const result=document.createElement("b");result.className=item.return>=0?"positive":"negative";result.textContent=percent(item.return);
      row.append(rank,info,result);list.append(row);
    });
  }
  const covered=board.available, configured=board.configured;
  $("economyNote").textContent+=` Monthly index coverage: ${covered} of ${configured} available benchmarks. Country returns compare the previous two month ends in USD.`;
}
async function fetchPanel(url) {
  const response = await fetch(url);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || "The data provider could not complete this request.");
  }
  return response.json();
}

function marketPlaceholder(message) {
  payload = null;
  visibleReturnRows = [];
  window.renderMarketAnalysis(null, message);
  charts.forEach(chart => chart.destroy());
  charts = [];
  chartForMarket.clear();
  $("chartPanels").textContent = message;
  $("chartHelp").textContent = "";
  $("marketList").replaceChildren();
  $("marketList").closest(".market-section").hidden = true;
  $("periodLabel").textContent = "—";
  $("marketCount").textContent = "—";
  $("snapshot").disabled = true;
  $("failureNote").textContent = "";
}

async function load(forceRefresh = false) {
  const sequence = ++loadSequence;
  const region = $("region").value;
  const current = () => sequence === loadSequence;
  const status = $("status");
  const refresh = $("refresh");
  const hasCurrentEconomies = economyPayload?.region === region && economyPayload.economy?.countries?.length > 0;
  const economyMessage = message => renderEconomy({
    region,
    economy: {available: false, message},
    leaderboard: {available: false, message}
  });

  refresh.disabled = true;
  refresh.classList.add("is-loading");
  refresh.setAttribute("aria-busy", "true");
  $("refreshLabel").textContent = forceRefresh ? "Refreshing…" : "Loading…";
  status.className = "status";
  status.textContent = "Loading market returns and regional indicators…";
  marketPlaceholder("Loading market returns…");
  if (!hasCurrentEconomies) economyMessage("Loading regional indicators…");

  async function loadMarkets() {
    try {
      const query = params();
      if (forceRefresh) query.set("refresh", "1");
      const body = await fetchPanel("/api/returns?" + query);
      if (!current()) return;
      if (!body.markets.length) throw new Error("No market histories were available for this period.");
      payload = body;
      summary();
      draw();
      window.renderMarketAnalysis(body);
      status.textContent = `Loaded ${body.markets.length} of ${body.requested} markets.`;
    } catch (error) {
      if (!current()) return;
      marketPlaceholder(error.message);
      status.className = "status error";
      status.textContent = error.message;
    }
  }

  async function loadEconomyPart(part) {
    const field = part === "annual" ? "economy" : "leaderboard";
    try {
      const query = new URLSearchParams({region, part});
      if (forceRefresh) query.set("refresh", "1");
      const body = await fetchPanel("/api/economy?" + query);
      if (current()) {
        const updated = {...economyPayload, [field]: body[field]};
        if (part === "annual") updated.annualRefreshFailed = false;
        renderEconomy(updated, part === "annual");
      }
    } catch {
      if (!current()) return;
      if (part === "annual" && hasCurrentEconomies) {
        renderEconomy({...economyPayload, annualRefreshFailed: true}, false);
      } else {
        const message = part === "annual"
          ? "Annual indicators are unavailable. Use Refresh data to retry."
          : "Monthly index returns are unavailable.";
        renderEconomy({...economyPayload, [field]: {available: false, message}}, part === "annual");
      }
    }
  }

  try {
    await Promise.allSettled([loadMarkets(), loadEconomyPart("annual"), loadEconomyPart("monthly")]);
  } finally {
    if (current()) {
      refresh.disabled = false;
      refresh.classList.remove("is-loading");
      refresh.setAttribute("aria-busy", "false");
      $("refreshLabel").textContent = "Refresh data";
    }
  }
}
function snapshot() {
  if ((!charts.length && !visibleReturnRows.length) || !payload) return;
  const p = palette();
  const table = visibleReturnRows.length > 0;
  const width = table ? 720 : Math.max(500, Math.min(1200, Math.max(...charts.map(chart => chart.width)) + 48));
  const inner = width - 48;
  const sections = charts.map(chart => {
    const entries = chart.$exportLegend || [];
    const columns = width >= 860 ? 2 : 1;
    const plotHeight = Math.round(inner * chart.height / Math.max(1, chart.width));
    const legendHeight = Math.ceil(entries.length / columns) * 23;
    return {chart, entries, columns, plotHeight, height: 72 + plotHeight + legendHeight + 22};
  });
  const out = document.createElement("canvas");
  out.width = width * 2;
  out.height = (table ? 136 + visibleReturnRows.length * 34 : 86 + sections.reduce((sum, s) => sum + s.height, 0)) * 2;
  const ctx = out.getContext("2d");
  ctx.scale(2, 2);
  ctx.fillStyle = p.paper;
  ctx.fillRect(0, 0, width, out.height / 2);
  ctx.fillStyle = p.ink;
  ctx.font = "bold 25px Georgia, serif";
  ctx.fillText($("chartTitle").textContent, 24, 35, inner);
  ctx.fillStyle = p.soft;
  ctx.font = "13px monospace";
  ctx.fillText(`${payload.start} — ${payload.end}  ·  USD  ·  Yahoo Finance`, 24, 60, inner);

  let top = 82;
  if (table) drawReturnSnapshot(ctx, width, top, p);
  for (const {chart, entries, columns, plotHeight, height} of sections) {
    ctx.fillStyle = p.grid;
    ctx.fillRect(24, top, inner, 1);
    ctx.fillStyle = p.ink;
    ctx.font = "bold 20px Georgia, serif";
    ctx.fillText(chart.$panelTitle || $("chartTitle").textContent, 24, top + 29, inner);
    ctx.fillStyle = p.muted;
    ctx.font = "12px monospace";
    ctx.fillText(chart.$panelCaption || "", 24, top + 51, inner);
    ctx.drawImage(chart.canvas, 24, top + 62, inner, plotHeight);
    ctx.font = "13px Georgia, serif";
    entries.forEach((entry, index) => {
      const x = 24 + (index % columns) * inner / columns;
      const y = top + 81 + plotHeight + Math.floor(index / columns) * 23;
      ctx.strokeStyle = entry.color;
      ctx.fillStyle = entry.color;
      if (entry.fill) {
        ctx.globalAlpha = 0.35;
        ctx.fillRect(x, y - 9, 20, 8);
        ctx.globalAlpha = 1;
      } else {
        ctx.setLineDash(entry.dash || []);
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x, y - 5);
        ctx.lineTo(x + 20, y - 5);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.fillStyle = p.soft;
      ctx.fillText(entry.label, x + 27, y, inner / columns - 34);
    });
    top += height;
  }
  const link = document.createElement("a");
  link.download = `market-returns-${payload.start}-to-${payload.end}.png`;
  link.href = out.toDataURL("image/png");
  link.click();
}

function drawReturnSnapshot(ctx, width, top, p) {
  const right = width - 24;
  const country = Math.round(width * 0.56);
  ctx.font = "bold 13px monospace";
  ctx.fillStyle = p.muted;
  ctx.fillText("Market", 24, top + 19);
  ctx.fillText("Country / area", country, top + 19);
  ctx.textAlign = "right";
  ctx.fillText("Return", right, top + 19);
  const theme = getComputedStyle(document.documentElement);
  const up = theme.getPropertyValue("--green");
  const down = theme.getPropertyValue("--red");
  visibleReturnRows.forEach((row, index) => {
    const y = top + 29 + index * 34;
    ctx.fillStyle = p.grid;
    ctx.fillRect(24, y, right - 24, 1);
    ctx.textAlign = "left";
    ctx.fillStyle = p.ink;
    ctx.font = "15px Georgia, serif";
    ctx.fillText(row.name, 24, y + 22, country - 42);
    ctx.fillStyle = p.soft;
    ctx.fillText(row.country, country, y + 22, right - country - 92);
    ctx.textAlign = "right";
    ctx.fillStyle = row.market.return > 0 ? up : row.market.return < 0 ? down : p.ink;
    ctx.font = "bold 14px monospace";
    ctx.fillText(percent(row.market.return), right, y + 22);
  });
}
$("period").addEventListener("change",()=>$("customDates").hidden=$("period").value!=="custom");
$("refresh").addEventListener("click",()=>load(true));$("chartType").addEventListener("change",()=>payload&&draw());
$("marketSearch").addEventListener("input",()=>payload&&renderKey());$("snapshot").addEventListener("click",snapshot);
$("region").addEventListener("change", () => {
  hiddenMarkets.clear();
  selectedCountry = "";
  $("countryRegionFilter").value = "all";
  $("countrySearch").value = "";
  load();
});
for (const [id, event] of [["countrySort", "change"], ["countryRegionFilter", "change"], ["countrySearch", "input"]]) {
  $(id).addEventListener(event, () => {
    selectedCountry = "";
    if (economyPayload) renderCountryData(economyPayload.economy);
  });
}
function moveCountry(step) {
  const index = rankedCountries.findIndex(row => row.code === selectedCountry);
  selectCountry(index + step);
}
$("countryPrevious").addEventListener("click", () => moveCountry(-1));
$("countryNext").addEventListener("click", () => moveCountry(1));
$("countryRail").addEventListener("keydown", event => {
  const index = rankedCountries.findIndex(row => row.code === selectedCountry);
  const targets = {ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: rankedCountries.length - 1};
  if (Object.hasOwn(targets, event.key)) {
    event.preventDefault();
    selectCountry(targets[event.key], true);
  }
});
function setTheme(theme){
  const dark=theme==="dark";
  document.documentElement.dataset.theme=dark?"dark":"light";
  const toggle=$("themeToggle");
  if(toggle){
    toggle.textContent=dark?"Light mode":"Dark mode";
    toggle.setAttribute("aria-pressed",String(dark));
  }
  const themeMeta=document.querySelector('meta[name="theme-color"]');
  if(themeMeta)themeMeta.content=dark?"#171819":"#fbfaf7";
  try{localStorage.setItem("market-returns-theme",dark?"dark":"light");}catch(_e){}
  if(payload)draw();
}
let savedTheme="light";
try{savedTheme=localStorage.getItem("market-returns-theme")||"light";}catch(_e){}
setTheme(savedTheme);
if($("themeToggle"))$("themeToggle").addEventListener("click",()=>setTheme(document.documentElement.dataset.theme==="dark"?"light":"dark"));
const regionSelect = $("region");
const linkedRegion = new URL(location.href).searchParams.get("region");
if ([...regionSelect.options].some(option => option.value === linkedRegion)) {
  regionSelect.value = linkedRegion;
}
regionSelect.addEventListener("change", () => {
  const url = new URL(location.href);
  url.searchParams.set("region", regionSelect.value);
  history.replaceState(null, "", url);
});
load();
