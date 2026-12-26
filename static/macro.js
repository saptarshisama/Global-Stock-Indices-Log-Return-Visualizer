(() => {
  const byId = id => document.getElementById(id);
  const pulse = byId("macroPulse");
  const releases = byId("macroReleases");
  const area = byId("macroArea");
  const refresh = byId("macroRefresh");
  const status = byId("macroStatus");
  let areas = [];
  let activeRelease = "";
  let reactionRequest;
  let loading = false;

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function link(label, url) {
    const anchor = el("a", label);
    anchor.href = url;
    return anchor;
  }

  async function read(url, signal) {
    const response = await fetch(url, {signal});
    if (!response.ok) throw Error("Request unavailable");
    return response.json();
  }

  const numeric = value => value.toLocaleString(undefined, {maximumFractionDigits: 4});
  const signed = (value, unit) => (value > 0 ? "+" : "") +
    value.toLocaleString(undefined, {minimumFractionDigits: unit === "%" ? 2 : 0, maximumFractionDigits: 2}) +
    (unit === "%" ? "%" : " " + unit);
  const direction = value => value > 0 ? "positive" : value < 0 ? "negative" : "";

  function publication(event) {
    if (!event.published_at) return event.date + " · time unavailable";
    const published = new Date(event.published_at);
    const time = published.toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit", timeZone: "UTC"});
    return event.date + " · " + time + " UTC";
  }

  function showPulse(data) {
    const table = el("table", undefined, "macro-pulse");
    table.setAttribute("aria-label", "Latest daily market observations");
    const header = table.createTHead().insertRow();
    for (const heading of ["Market", "Latest", "Change"]) {
      const th = el("th", heading);
      th.scope = "col";
      header.append(th);
    }
    const rows = table.createTBody();
    const unavailable = [];
    const equityWindows = new Map();
    for (const feed of data.feeds) {
      if (!feed.rows.length) unavailable.push(feed.label);
      for (const quote of feed.rows) {
        if (quote.unit === "pts" && !feed.stale) {
          const key = quote.prior_date + " to " + quote.date;
          if (!equityWindows.has(key)) equityWindows.set(key, []);
          equityWindows.get(key).push(quote);
        }
        const row = rows.insertRow();
        const title = el("th");
        title.scope = "row";
        title.append(el("span", quote.label), link(quote.source, quote.url));
        const value = row.insertCell();
        value.append(el("span", numeric(quote.value) + (quote.unit === "%" ? "%" : quote.unit ? " " + quote.unit : "")),
          el("small", quote.date + (feed.stale ? " · saved" : "")));
        value.title = "Previous observation: " + quote.prior_date;
        row.insertBefore(title, value);
        const move = row.insertCell();
        move.append(el("strong", signed(quote.change, quote.change_unit), direction(quote.change)));
      }
    }
    pulse.replaceChildren();
    const together = [...equityWindows.values()].find(quotes => quotes.length >= 2);
    if (together) {
      const higher = together.filter(quote => quote.change > 0).length;
      const lower = together.filter(quote => quote.change < 0).length;
      const flat = together.length - higher - lower;
      pulse.append(el("p", `Equities through ${together[0].date} · ${higher} up, ${lower} down` +
        (flat ? `, ${flat} unchanged` : ""), "macro-note"));
    }
    if (rows.rows.length) pulse.append(table);
    if (unavailable.length) pulse.append(el("p", "Unavailable: " + unavailable.join(", "), "macro-note"));
  }

  async function showReaction(host, region, event) {
    reactionRequest?.abort();
    const request = new AbortController();
    reactionRequest = request;
    host.setAttribute("aria-busy", "true");
    host.replaceChildren(el("p", "Loading " + region.benchmark + " closes…", "macro-note"));
    try {
      const query = new URLSearchParams({area: region.area, date: event.date});
      const result = await read("/api/macro/reaction?" + query, request.signal);
      if (request.signal.aborted) return;
      const {observation, benchmark} = result;
      const heading = el("div", undefined, "macro-reaction-line");
      heading.append(el("strong", benchmark + " · " + result.currency));
      if (observation) heading.append(el("strong", signed(observation.change, "%"), direction(observation.change)));
      host.replaceChildren(heading);
      if (observation) {
        host.append(el("p", observation.start + " → " + observation.end + " · " + result.source, "macro-note"));
        const window = event.published_at
          ? "Last close before the release to first close after it."
          : "Next trading session. The release time is unavailable.";
        host.append(el("p", window + (result.stale ? " Showing the last available check." : ""), "macro-note"));
      } else {
        host.append(el("p", "A complete pair of market closes is unavailable for this release.", "macro-note"));
      }
    } catch {
      if (!request.signal.aborted) host.replaceChildren(el("p", "Market reaction couldn’t load. Try checking for updates.", "macro-note"));
    } finally {
      if (!request.signal.aborted) host.setAttribute("aria-busy", "false");
    }
  }

  function showReleases() {
    const region = areas.find(item => item.area === area.value);
    reactionRequest?.abort();
    if (!region) return;
    const calendar = el("p", undefined, "macro-note");
    if (region.upcoming) calendar.append(el("span", "Next GDP release " + region.upcoming + " · "));
    calendar.append(link("Official release calendar", region.calendar));
    releases.replaceChildren(el("p", region.basis, "macro-note"));
    if (!region.releases.length) {
      releases.append(el("p", "Official release data is temporarily unavailable.", "macro-note"), calendar);
      return;
    }
    if (region.stale) releases.append(el("p", "Showing the last successful release check.", "macro-note"));
    const newest = region.releases[0];
    if (region.dataset_latest && (region.dataset_latest.period !== newest.period || region.dataset_latest.value !== newest.value)) {
      const {period, value} = region.dataset_latest;
      const latest = el("p", undefined, "macro-note");
      latest.append(link("Latest official series", region.dataset_latest.url), el("span", " · " + period + " " +
        signed(value, "%") + ". Release values below are shown as published."));
      releases.append(latest);
    }
    const options = el("label", "Published estimate", "macro-estimate-control");
    const picker = el("select");
    for (const event of region.releases) picker.add(new Option(event.period + " · " + event.stage + " · " + event.date, event.date));
    const selected = region.releases.find(event => activeRelease === region.area + event.date) || newest;
    picker.value = selected.date;
    options.append(picker);
    const details = el("div");
    releases.append(options, details, calendar);

    function selectRelease(event) {
      activeRelease = region.area + event.date;
      const print = el("div", undefined, "macro-print");
      print.append(el("span", event.period + " GDP"), el("strong", signed(event.value, "%")));
      const info = el("p", publication(event) + " · ", "macro-note");
      info.append(link(region.publisher, event.url));
      details.replaceChildren(print, info);
      if (event.prior_print != null) {
        const change = event.value - event.prior_print;
        details.append(el("p", "Prior estimate for the same quarter " + signed(event.prior_print, "%") +
          " · revision " + signed(change, "pp") + " (" + event.prior_print_date + ")", "macro-note"));
      }
      if (event.previous_quarter != null) {
        details.append(el("p", "Previous quarter " + signed(event.previous_quarter, "%"), "macro-note"));
      }
      const reaction = el("div", undefined, "macro-reaction");
      reaction.setAttribute("aria-live", "polite");
      details.append(reaction);
      showReaction(reaction, region, event);
    }
    picker.onchange = () => selectRelease(region.releases.find(event => event.date === picker.value));
    selectRelease(selected);
  }

  async function update() {
    if (loading) return;
    loading = true;
    refresh.disabled = true;
    refresh.setAttribute("aria-busy", "true");
    status.textContent = "Checking sources…";
    const results = await Promise.allSettled([
      read("/api/macro/pulse").then(showPulse),
      read("/api/macro/releases").then(data => {
        areas = data.areas;
        area.disabled = false;
        showReleases();
      }),
    ]);
    for (const [index, host] of [pulse, releases].entries()) {
      if (results[index].status === "rejected" && !host.querySelector("table, select")) {
        host.replaceChildren(el("p", "This feed is temporarily unavailable.", "macro-note"));
      }
    }
    status.textContent = results.some(result => result.status === "rejected")
      ? "Some sources couldn’t refresh. Previously loaded values remain visible." : "";
    refresh.disabled = false;
    refresh.setAttribute("aria-busy", "false");
    loading = false;
  }

  area.onchange = () => {
    activeRelease = "";
    showReleases();
  };
  refresh.onclick = update;
  setInterval(() => { if (!document.hidden) update(); }, 300_000);
  update();
})();
