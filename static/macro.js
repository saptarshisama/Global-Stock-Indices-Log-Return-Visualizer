(() => {
  const byId = id => document.getElementById(id);
  const pulse = byId("macroPulse");
  const releases = byId("macroReleases");
  const area = byId("macroArea");
  const kind = byId("macroKind");
  const refresh = byId("macroRefresh");
  const status = byId("macroStatus");
  const more = byId("macroMore");
  const extended = byId("macroExtended");
  let activeRelease = "";
  let reactionRequest;
  let releaseRequest;
  let releaseKey = "";
  let extendedLoaded = false;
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

  function releaseClock(stamp, zone) {
    return new Intl.DateTimeFormat("en-GB", {
      timeZone: zone || "UTC", hour: "2-digit", minute: "2-digit", timeZoneName: "short"
    }).format(new Date(stamp));
  }

  function publication(event, region) {
    if (!event.published_at) return event.date + " · time unavailable";
    return event.date + " · " + releaseClock(event.published_at, region.zone) +
      (event.time_basis === "scheduled" ? " (scheduled)" : "");
  }

  function showPulse(data, host = pulse) {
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
        if (quote.five_change != null) {
          const lastFive = el("small", "5 obs " + signed(quote.five_change, quote.change_unit));
          lastFive.title = quote.five_date + " to " + quote.date;
          move.append(lastFive);
        }
      }
    }
    host.replaceChildren();
    const together = host === pulse && [...equityWindows.values()].find(quotes => quotes.length >= 2);
    if (together) {
      const higher = together.filter(quote => quote.change > 0).length;
      const lower = together.filter(quote => quote.change < 0).length;
      const flat = together.length - higher - lower;
      host.append(el("p", `Equities through ${together[0].date} · ${higher} up, ${lower} down` +
        (flat ? `, ${flat} unchanged` : ""), "macro-note"));
    }
    if (rows.rows.length) host.append(table);
    if (unavailable.length) host.append(el("p", "Unavailable: " + unavailable.join(", "), "macro-note"));
  }

  async function showReaction(host, region, event) {
    reactionRequest?.abort();
    const request = new AbortController();
    reactionRequest = request;
    host.setAttribute("aria-busy", "true");
    host.replaceChildren(el("p", "Loading market moves…", "macro-note"));
    try {
      const query = new URLSearchParams({area: region.area, kind: region.kind, date: event.date});
      const result = await read("/api/macro/reaction?" + query, request.signal);
      if (request.signal.aborted) return;
      const {observation, benchmark} = result;
      const heading = el("div", undefined, "macro-reaction-line");
      heading.append(el("strong", benchmark + (result.currency ? " · " + result.currency : "")));
      if (observation) heading.append(el("strong", signed(observation.change, "%"), direction(observation.change)));
      host.replaceChildren(heading);
      if (observation) {
        host.append(el("p", observation.start + " → " + observation.end + " · " + result.source, "macro-note"));
        const marketWindow = event.published_at
          ? "Last close before the release to first close after it."
          : result.method === "Effective date window"
            ? "Close before the rate took effect to the first close on or after that date."
            : "Next trading session. The release time is unavailable.";
        host.append(el("p", marketWindow + (result.stale ? " Showing the last available check." : ""), "macro-note"));
      } else {
        host.append(el("p", result.benchmark_available === false
          ? "Daily history for this equity benchmark is unavailable."
          : "A complete pair of market closes is unavailable for this release.", "macro-note"));
      }
      for (const item of result.secondary || []) {
        const line = el("div", undefined, "macro-reaction-line macro-secondary-move");
        line.append(el("strong", item.label));
        if (item.observation) {
          const move = item.observation;
          line.append(el("strong", signed(move.change, item.unit), direction(move.change)));
          host.append(line, el("p", move.start + " → " + move.end + " · " + item.source +
            (item.stale ? " · last available check" : ""), "macro-note"));
        } else {
          host.append(line, el("p", "Observations around this release are unavailable.", "macro-note"));
        }
      }
    } catch {
      if (!request.signal.aborted) host.replaceChildren(el("p", "Market reaction couldn’t load. Try checking for updates.", "macro-note"));
    } finally {
      if (!request.signal.aborted) host.setAttribute("aria-busy", "false");
    }
  }

  function printValue(region, value, lower) {
    if (lower != null) return numeric(lower) + "–" + numeric(value) + "%";
    if (region.kind === "rates" || (region.kind === "jobs" && region.unit === "%")) return numeric(value) + "%";
    return signed(value, region.unit);
  }

  function showReleases(region) {
    const calendar = el("p", undefined, "macro-note");
    const upcoming = region.next_event;
    if (upcoming) {
      const releaseLabel = region.kind === "gdp" ? "GDP" : region.label.toLowerCase();
      const when = upcoming.date_basis === "deadline" ? "by " + upcoming.date :
        upcoming.date_basis === "range" ? upcoming.date + " to " + upcoming.end_date : upcoming.date;
      calendar.append(el("span", "Next " + releaseLabel + " · " + when +
        (upcoming.schedule_label ? " · " + upcoming.schedule_label : "") +
        (upcoming.scheduled_at ? " · " + releaseClock(upcoming.scheduled_at, region.zone) : "") +
        (upcoming.saved ? " · saved schedule" : "") +
        (upcoming.provisional ? " · usual fixing day, subject to holidays" : "") + " · "));
    } else {
      calendar.append(el("span", "Next date unconfirmed · "));
    }
    calendar.append(link(region.kind === "rates" && !upcoming && region.calendar.includes("data.bis.org")
      ? "Official policy rate source" : "Official release calendar", upcoming?.calendar || region.calendar));
    releases.replaceChildren(el("p", region.basis, "macro-note"));
    const latestData = region.dataset_latest;
    if (!region.releases.length) {
      if (latestData?.value != null) {
        const line = el("p", undefined, "macro-note");
        line.append(link("Latest official series", latestData.url),
          el("span", " · " + latestData.period + " " + printValue(region, latestData.value)));
        releases.append(line);
      }
      const message = region.coverage_note || (latestData?.value != null
        ? "A publication date could not be verified for this reading. Market moves require a dated release."
        : "An official reading is unavailable.");
      releases.append(el("p", message, "macro-note"), calendar);
      return;
    }
    if (region.stale) releases.append(el("p", "Showing the last successful release check.", "macro-note"));
    const newest = region.releases[0];
    if (latestData?.value != null && (latestData.always_show || latestData.period !== newest.period || latestData.value !== newest.value)) {
      const {period, value} = latestData;
      const latest = el("p", undefined, "macro-note");
      latest.append(link("Latest official series", latestData.url), el("span", " · " + period + " " +
        printValue(region, value) + (latestData.basis && latestData.basis !== region.basis
          ? " · " + latestData.basis : "")));
      releases.append(latest);
    }
    const options = el("label", "Published estimate", "macro-estimate-control");
    const picker = el("select");
    for (const event of region.releases) picker.add(new Option(event.period + " · " + event.stage + " · " + event.date, event.date));
    const selected = region.releases.find(event => activeRelease === region.area + event.date) || newest;
    picker.value = selected.date;
    options.append(picker);
    const details = el("div");
    releases.append(calendar, options, details);

    function selectRelease(event) {
      activeRelease = region.area + event.date;
      const print = el("div", undefined, "macro-print");
      const label = region.kind === "rates" ? region.label : event.period + " " + region.label;
      print.append(el("span", label), el("strong", event.display_value || printValue(region, event.value, event.range_low)));
      const info = el("p", publication(event, region) + " · ", "macro-note");
      info.append(link(event.publisher || region.publisher, event.url));
      details.replaceChildren(print, info);
      if (event.basis && event.basis !== region.basis) details.append(el("p", event.basis, "macro-note"));
      if (event.stage === "Latest BLS series" || event.series_current) {
        details.append(el("p", "Series values may include revisions since the release.", "macro-note"));
      }
      if (event.policy_change_bp != null) {
        details.append(el("p", event.policy_change_bp === 0 ? "Rate held" :
          "Rate change " + signed(event.policy_change_bp, "bp"), "macro-note"));
      }
      if (event.secondary) {
        details.append(el("p", event.secondary.label + " " + numeric(event.secondary.value) + event.secondary.unit, "macro-note"));
      }
      if (event.prior_print != null) {
        const change = event.value - event.prior_print;
        details.append(el("p", "Prior estimate for the same period " + printValue(region, event.prior_print) +
          " · revision " + signed(change, "pp") + " (" + event.prior_print_date + ")", "macro-note"));
      }
      if (event.previous_quarter != null) {
        details.append(el("p", (region.kind === "gdp" ? "Previous quarter " : "Previous month ") +
          printValue(region, event.previous_quarter), "macro-note"));
      }
      const reaction = el("div", undefined, "macro-reaction");
      reaction.setAttribute("aria-live", "polite");
      details.append(reaction);
      showReaction(reaction, region, event);
    }
    picker.onchange = () => selectRelease(region.releases.find(event => event.date === picker.value));
    selectRelease(selected);
  }

  async function loadReleases() {
    releaseRequest?.abort();
    reactionRequest?.abort();
    const request = new AbortController();
    releaseRequest = request;
    const key = area.value + "/" + kind.value;
    const query = new URLSearchParams({area: area.value, kind: kind.value});
    if (key !== releaseKey) releases.replaceChildren(el("p", "Loading official releases…", "macro-note"));
    try {
      const data = await read("/api/macro/releases?" + query, request.signal);
      if (request.signal.aborted) return;
      releaseKey = key;
      showReleases(data.areas[0]);
    } catch {
      if (!request.signal.aborted) {
        if (key !== releaseKey) releases.replaceChildren(el("p", "This feed is temporarily unavailable.", "macro-note"));
        throw Error("Release request unavailable");
      }
    }
  }

  async function loadMore() {
    extendedLoaded = true;
    try {
      showPulse(await read("/api/macro/pulse?scope=extended"), extended);
    } catch {
      extendedLoaded = false;
      if (!extended.querySelector("table")) extended.replaceChildren(el("p", "Additional prices are temporarily unavailable.", "macro-note"));
    }
  }

  async function update() {
    if (loading) return;
    loading = true;
    refresh.disabled = true;
    refresh.setAttribute("aria-busy", "true");
    status.textContent = "Checking sources…";
    const results = await Promise.allSettled([
      read("/api/macro/pulse").then(showPulse),
      loadReleases(),
      ...(more.open ? [loadMore()] : []),
    ]);
    if (results[0].status === "rejected" && !pulse.querySelector("table")) {
      pulse.replaceChildren(el("p", "This feed is temporarily unavailable.", "macro-note"));
    }
    status.textContent = results.some(result => result.status === "rejected")
      ? "Some sources couldn’t refresh. Previously loaded values remain visible." : "";
    refresh.disabled = false;
    refresh.setAttribute("aria-busy", "false");
    loading = false;
  }

  const changeRelease = () => {
    activeRelease = "";
    loadReleases().catch(() => { status.textContent = "The selected release couldn’t refresh."; });
  };
  area.onchange = kind.onchange = changeRelease;
  more.ontoggle = () => { if (more.open && !extendedLoaded) loadMore(); };
  refresh.onclick = update;
  setInterval(() => { if (!document.hidden) update(); }, 300_000);
  update();
})();
