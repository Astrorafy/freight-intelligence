const $ = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[c]);
const icons = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  route: '<circle cx="5" cy="6" r="2"/><circle cx="19" cy="18" r="2"/><path d="M7 6h9a3 3 0 0 1 0 6H8a3 3 0 0 0 0 6h9"/>',
  cloud: '<path d="M6 16a4 4 0 1 1 .9-7.9 5.5 5.5 0 0 1 10.5 1.6 3.2 3.2 0 1 1 .2 6.3zM9 19l-1 2m6-2-1 2"/>',
  road: '<path d="M7 3 4 21M17 3l3 18M12 3v3m0 4v3m0 4v4"/>',
  chart: '<path d="M4 4v16h16M8 16v-3m4 3V9m4 7v-5m4 5V6"/>',
  history: '<path d="M3 12a9 9 0 1 1 3 6.7M3 7v5h5m4-5v5l3 2"/>',
  sliders: '<path d="M4 6h16M4 12h16M4 18h16m-4-14v4m-8 2v4m6 2v4"/>',
  expand: '<path d="M9 4H4v5m11-5h5v5m0 6v5h-5m-6 0H4v-5"/>',
  time: '<circle cx="12" cy="12" r="8"/><path d="M12 7v5l3 2"/>',
  alert: '<path d="M10.5 4.5 3 18a1 1 0 0 0 1 1.5h16a1 1 0 0 0 1-1.5L13.5 4.5a1.7 1.7 0 0 0-3 0zM12 9v4m0 3v.1"/>',
  check: '<path d="m5 12 4 4 10-10"/>',
  play: '<path d="m8 5 12 7-12 7z"/>'
};
const icon = name => `<span class="icon" aria-hidden="true"><svg viewBox="0 0 24 24">${icons[name] ?? ""}</svg></span>`;
document.querySelectorAll("[data-icon]").forEach(node => node.insertAdjacentHTML("afterbegin", icon(node.dataset.icon)));

const money = value => value == null ? "Unknown" : new Intl.NumberFormat("en-CA", {
  style: "currency", currency: "CAD", currencyDisplay: "narrowSymbol"
}).format(value);
const datum = (value, unit = "") => value == null ? "Unknown" : `${value}${unit}`;
const dateFormat = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Toronto", month: "short", day: "numeric", year: "numeric" });
const clockFormat = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Toronto", hour: "numeric", minute: "2-digit", hour12: false });
const date = value => value && !Number.isNaN(Date.parse(value)) ? dateFormat.format(new Date(value)) : "Unknown";
const clock = value => value && !Number.isNaN(Date.parse(value)) ? clockFormat.format(new Date(value)) : "Unknown";
const human = value => String(value ?? "unknown").replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
const routeColors = ["#baf18b", "#b0a8ee", "#89cbda", "#e4b383", "#cc9ec3", "#d1d1a2"];
const color = id => routeColors[(id - 1) % routeColors.length];
const severityColors = { low: "#cbd799", moderate: "#efc378", high: "#ec9e77", severe: "#f28f90", flagged: "#efc378", no_flags: "#c1c9c7", unknown: "#879193" };
const state = { report: null, selected: null, runs: [], defaults: null, draft: null, live: false, job: false };
const pages = {
  planner: ["Intelligent Trip Planner", "Compare route options, weather exposure and shipment economics.", "Trip Planner"],
  overview: ["Overview", "Review saved trip decisions and their supporting evidence."],
  weather: ["Weather Intelligence", "Inspect the forecast inputs shared across operational decisions."],
  roads: ["Road Intelligence", "Review road-layer coverage and potential route conflicts."],
  finance: ["Financial Analytics", "Trace estimated shipment profit to its cost and fuel assumptions."]
};

function roadLabel(row) {
  if (row.road_status === "excluded") return ["Excluded", "danger"];
  if (row.road_status !== "no_issue_found_in_checked_layers") return ["Road review", "warn"];
  if (row.priority !== "within_checked_constraints") return ["Not verified", "warn"];
  return ["Passed pilot checks", "good"];
}

function tag(text, tone = "neutral") {
  return `<span class="tag ${tone}">${esc(text)}</span>`;
}

function verifiedRows() {
  const rows = state.report?.comparisons ?? [];
  if (Array.isArray(state.report?.verified_options)) {
    return rows.filter(row => state.report.verified_options.some(option =>
      option.route === row.route && option.departure_local === row.departure_local));
  }
  return rows.filter(row => row.priority === "within_checked_constraints" && row.weather_coverage_pct === 100);
}

function selectDefault(report) {
  const rows = report.comparisons ?? [];
  const checked = verifiedRows();
  return checked.find(row => row.trade_off === "nondominated") ?? checked[0]
    ?? rows.find(row => row.priority === "requires_review" && row.trade_off === "nondominated") ?? rows[0] ?? null;
}

function select(row) {
  state.selected = row;
  render();
}

async function api(url, options) {
  const res = await fetch(url, options);
  const result = await res.json();
  if (!res.ok) throw new Error(typeof result.detail === "string" ? result.detail : "The local request failed.");
  return result;
}

function notice(message) {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}

async function loadRun(id) {
  state.report = await api(`/api/runs/${encodeURIComponent(id)}`);
  state.selected = selectDefault(state.report);
  needsFit = true;
  render();
}

async function bootstrap() {
  const result = await api("/api/bootstrap");
  state.runs = result.runs;
  state.defaults = result.defaults;
  state.live = result.live_available;
  $("connection").textContent = state.live ? "Live routing enabled" : "Saved results mode";
  $("connection").classList.toggle("live", state.live);
}

const metric = (label, value, sub, symbol, tone = "") => `
  <article class="metric"><div class="metric-top"><span class="metric-label">${esc(label)}</span>${icon(symbol)}</div>
  <div class="metric-value ${tone}">${esc(value)}</div><p>${esc(sub)}</p></article>`;

function renderPlanner() {
  const report = state.report;
  const row = state.selected;
  const options = report?.comparisons ?? [];
  const verified = verifiedRows();
  $("trip-meta").innerHTML = report
    ? `${tag("Saved run")} <span>${esc(date(report.started_utc))} · ${esc(clock(report.started_utc))} Québec</span>`
    : tag("No saved run");
  $("metrics").innerHTML = [
    metric("ROUTE OPTIONS", report ? report.routes.length : "—", report ? `${options.length} route and departure scenarios` : "Awaiting comparison", "route"),
    metric("ESTIMATED PROFIT", row ? money(row.profit_cad) : "—", row ? `Route ${row.route} · ${clock(row.departure_local)} departure` : "Shipment contribution in CAD", "chart", "money"),
    metric("FORECAST EXPOSURE", row ? datum(row.weather_flagged_km, " km") : "—", row ? `${datum(row.weather_coverage_pct, "%")} classified coverage` : "Possible flagged distance", "cloud"),
    metric("ESTIMATED ARRIVAL", row ? clock(row.arrival_local) : "—", row ? `${clock(row.arrival_earliest_local)}–${clock(row.arrival_latest_local)} ETA window` : "Québec local time", "time")
  ].join("");
  const [label, tone] = row ? roadLabel(row) : ["Awaiting comparison", "neutral"];
  const matches = row ? (row.restrictions ?? []).filter(item => item.classification !== "likely_off_path").length
    + (row.warnings?.length ?? 0) : 0;
  const callout = !report ? "No comparison loaded" : verified.length ? "Options passed pilot checks" : "No verified option";
  const explanation = !report ? "Configure a trip or choose a saved result from run history."
    : verified.length ? "Confirm posted restrictions and current conditions before dispatch."
    : row?.road_status === "excluded" ? "The selected candidate conflicts with a published road restriction."
    : row?.road_status === "review" ? "Road evidence needs review before this candidate can pass verification."
    : "The checked constraints or source coverage were insufficient to verify a candidate.";
  $("review").innerHTML = `<div class="review-header">${icon("road")}<h2>Route review</h2></div>
    <div class="review-callout ${verified.length ? "good" : ""}"><div class="review-callout-title">${icon(verified.length ? "check" : "alert")}${callout}</div><p>${explanation}</p></div>
    ${row ? `<div><h3>Route ${row.route} · ${clock(row.departure_local)}</h3><div class="review-status">${tag(label, tone)}${row.trade_off === "nondominated" ? "<span>Nondominated in its group</span>" : ""}</div>
    <dl class="review-list">
      <div><dt>Delivery</dt><dd>${esc(human(row.delivery_status))}</dd></div>
      <div><dt>Road records</dt><dd>${matches} to inspect</dd></div>
      <div><dt>Weather coverage</dt><dd>${datum(row.weather_coverage_pct, "%")}</dd></div>
      <div><dt>Trip cost</dt><dd>${money(row.total_cost_cad)}</dd></div>
    </dl></div><div class="review-foot"><a class="button quiet small" href="#roads">Inspect road evidence</a></div>` : ""}`;
  $("comparison-count").textContent = options.length ? `${options.length} scenarios from ${report.routes.length} route candidates` : "Route and departure scenarios";
  $("comparisons").innerHTML = options.length ? `<table><thead><tr>
    <th scope="col">Route</th><th scope="col">Departure</th><th scope="col">ETA</th><th scope="col">Distance</th><th scope="col">Forecast exposure</th><th scope="col">Est. profit</th><th scope="col">Road status</th>
    </tr></thead><tbody>${options.map((option, index) => {
      const [text, kind] = roadLabel(option);
      return `<tr class="${option === row ? "selected" : ""}"><td><button class="row-button" data-row="${index}" aria-pressed="${option === row}" aria-label="Select route ${option.route} departing ${clock(option.departure_local)}"><i class="dot" style="--dot:${color(option.route)}"></i>Route ${option.route}</button></td>
      <td>${clock(option.departure_local)}</td><td>${clock(option.arrival_local)}</td><td>${datum(option.distance_km, " km")}</td>
      <td>${datum(option.weather_flagged_km, " km")}</td><td><strong>${money(option.profit_cad)}</strong></td><td>${tag(text, kind)}</td></tr>`;
    }).join("")}</tbody></table>` : `<p class="empty">${report ? "This run contains no route comparisons. Review the provider evidence in Overview." : "Run a live comparison or open saved results."}</p>`;
  $("comparisons").querySelectorAll("[data-row]").forEach(button => button.onclick = () => {
    select(options[Number(button.dataset.row)]);
    $("comparisons").querySelector(`[data-row="${button.dataset.row}"]`)?.focus();
  });
  renderMap();
}

let map, routeLayer, weatherLayer, stopsLayer, tileLayer, needsFit = true, mapBounds;

function initMap() {
  if (map || !window.L) return;
  map = L.map("map", { zoomControl: true, scrollWheelZoom: false }).setView([45.6, -73.23], 10);
  map.attributionControl.setPrefix("Leaflet");
  tileLayer = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    maxZoom: 19
  }).addTo(map);
  tileLayer.on("tileerror", () => {
    $("map-note").textContent = "Basemap tiles unavailable. Route geometry remains interactive.";
    $("map-note").hidden = false;
  });
  tileLayer.on("tileload", () => { $("map-note").hidden = true; });
  routeLayer = L.layerGroup().addTo(map);
  weatherLayer = L.layerGroup().addTo(map);
  stopsLayer = L.layerGroup().addTo(map);
  new ResizeObserver(() => map.invalidateSize({ pan: false })).observe($("map"));
}

function fitRoutes() {
  if (mapBounds?.isValid()) map.fitBounds(mapBounds, { padding: [32, 30], maxZoom: 13, animate: false });
}

function routePoint(coords, fraction) {
  const lengths = coords.slice(1).map((point, i) => Math.hypot(
    (point[0] - coords[i][0]) * Math.cos(point[1] * Math.PI / 180), point[1] - coords[i][1]
  ));
  let length = lengths.reduce((a, b) => a + b, 0) * fraction;
  for (const [i, span] of lengths.entries()) {
    if (span && length <= span) {
      return [coords[i][1] + (coords[i + 1][1] - coords[i][1]) * length / span,
        coords[i][0] + (coords[i + 1][0] - coords[i][0]) * length / span];
    }
    length -= span;
  }
  return coords.at(-1).slice(0, 2).reverse();
}

function renderMap() {
  initMap();
  if (!map) {
    $("map-note").textContent = "The local map library could not load.";
    $("map-note").hidden = false;
    return;
  }
  const report = state.report;
  const row = state.selected;
  routeLayer.clearLayers();
  weatherLayer.clearLayers();
  stopsLayer.clearLayers();
  mapBounds = L.latLngBounds([]);
  const routes = report?.routes ?? [];
  $("map-legend").innerHTML = routes.map(route =>
    `<span class="legend-item"><i class="dot" style="--dot:${color(route.id)}"></i>Route ${route.id}</span>`
  ).join("") || "No saved route geometry";
  const sorted = [...routes].sort((a, b) => Number(a.id === row?.route) - Number(b.id === row?.route));
  for (const route of sorted) {
    const active = route.id === row?.route;
    const path = L.geoJSON(route.geometry, { style: {
      color: color(route.id), weight: active ? 5 : 4, opacity: active ? .95 : .7,
      dashArray: active ? undefined : "6 6"
    }}).addTo(routeLayer);
    path.bindTooltip(`Route ${route.id} · ${(route.distance_m / 1000).toFixed(2)} km`);
    path.on("click", () => {
      const next = report.comparisons.find(item => item.route === route.id && item.departure_local === row?.departure_local)
        ?? report.comparisons.find(item => item.route === route.id);
      if (next) select(next);
    });
    mapBounds.extend(path.getBounds());
  }
  for (const [key, label] of [["origin_lon_lat", "Pickup"], ["destination_lon_lat", "Delivery"]]) {
    const coords = report?.corridor?.[key];
    if (!coords) continue;
    const position = [coords[1], coords[0]];
    L.circleMarker(position, { radius: 7, weight: 2, color: "#e9f2ec", fillColor: "#23302b",
      fillOpacity: 1 }).bindTooltip(label, { permanent: true, direction: "top", offset: [0, -8] }).addTo(stopsLayer);
    mapBounds.extend(position);
  }
  const selectedRoute = routes.find(route => route.id === row?.route);
  const samples = row?.weather_segments ?? [];
  if (selectedRoute && $("show-weather").checked) {
    samples.forEach((sample, i) => {
      const coords = sample.lon_lat ? [...sample.lon_lat].reverse()
        : routePoint(selectedRoute.geometry.coordinates, (i + .5) / samples.length);
      const severity = sample.window_severity || (sample.coverage !== "full" ? "unknown" : sample.hours?.some(hour => hour.flags?.length) ? "flagged" : "no_flags");
      L.circleMarker(coords, { radius: 4.5, weight: 1.5, color: "#22282b",
        fillColor: severityColors[severity] ?? severityColors.unknown, fillOpacity: 1 }).addTo(weatherLayer)
        .bindPopup(`<strong>Segment ${esc(sample.segment)} · ${clock(sample.passage_utc)}</strong><br>${esc(sample.site ?? "Forecast site unavailable")}<br>${esc(human(sample.window_severity ?? sample.coverage))} · ${esc((sample.hours ?? []).map(hour => hour.condition).join(", ") || "No matched forecast")}`);
    });
  }
  if (needsFit) {
    needsFit = false;
    map.invalidateSize();
    fitRoutes();
  }
}

const section = (title, subtitle, body) => `<article class="panel"><header class="panel-head"><div><h2>${title}</h2>${subtitle ? `<p>${subtitle}</p>` : ""}</div></header><div class="panel-body">${body}</div></article>`;
const list = values => values?.length ? `<ul>${values.map(value => `<li>${esc(value)}</li>`).join("")}</ul>` : "<p>No items recorded.</p>";
const dataTable = (headers, rows) => rows.length ? `<div class="table-wrap"><table><thead><tr>${headers.map(header => `<th scope="col">${esc(header)}</th>`).join("")}</tr></thead><tbody>
  ${rows.map(row => `<tr>${row.map(cell => `<td>${esc(cell ?? "Unknown")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : "<p>No records available.</p>";

function renderInsights(page) {
  const report = state.report;
  const row = state.selected;
  const selection = report?.comparisons?.length ? `<select aria-label="Select route and departure" class="inline-select" id="insight-selection">
    ${report.comparisons.map((item, i) => `<option value="${i}" ${item === row ? "selected" : ""}>Route ${item.route} · ${date(item.departure_local)} · ${clock(item.departure_local)}</option>`).join("")}</select>` : "";
  let body = "";
  if (!report) {
    body = section("No comparison loaded", "", "<p>Choose a saved run or configure a trip.</p>");
  } else if (page === "overview") {
    body = `<div class="metrics">${[
      metric("SAVED RUNS", state.runs.length, "Local SQLite history", "history"),
      metric("CANDIDATE ROUTES", report.routes.length, "Selected run", "route"),
      metric("PILOT OPTIONS", verifiedRows().length, "Passed checked constraints", "check"),
      metric("COMPARISONS", report.comparisons.length, "Route and departure combinations", "chart")
    ].join("")}</div>`;
    body += section("Run evidence", `${date(report.started_utc)} · ${clock(report.started_utc)} Québec`,
      `<p>SQLite record in <code>${esc(report.database)}</code></p>
      ${list(report.issues)}
      ${dataTable(["Source", "Snapshot IDs"], Object.entries(report.source_snapshots ?? {}).map(([name, id]) => [human(name), Array.isArray(id) ? id.join(", ") || "None" : id]))}`);
  } else if (!row) {
    body = section("No comparison records", "", list(report.issues));
  } else if (page === "weather") {
    const bands = row.weather_km_by_severity ?? {};
    body = section("Forecast exposure", "Advisory estimate for the selected route and departure",
      dataTable(["Metric", "Result"], [
        ["Possible flagged distance", datum(row.weather_flagged_km, " km")],
        ["Nominal passage flags", datum(row.weather_nominal_flagged_km, " km")],
        ["Flags introduced only by the ETA buffer", datum(row.weather_buffer_only_km, " km")],
        ["Unclassified or uncovered distance", datum(row.weather_unknown_km, " km")],
        ...Object.entries(bands).map(([name, km]) => [`${human(name)} severity`, datum(km, " km")])
      ]));
    body += section("Passage forecasts", "City forecast conditions matched to projected passage windows",
      dataTable(["Piece", "Québec ETA", "Forecast location", "Coverage", "Matched conditions"], (row.weather_segments ?? [])
        .map(s => [s.segment, clock(s.passage_utc), s.site, human(s.coverage), s.hours?.map(h => h.condition).join(", ") || "Unknown"])));
  } else if (page === "roads") {
    const stages = report.routing_attempts ?? [{ mode: "initial", road_source_coverage: report.road_source_coverage ?? {} }];
    body = section("Verification status", "", `<p>${tag(...roadLabel(row))} ${verifiedRows().length ? "" : "No verified option for this run."}</p>
      <p>Measured overlap with mapped road lines is ${datum(row.network_overlap_pct, "%")}. This measure alone does not establish that a candidate traversed a particular link.</p>${list(row.gaps)}`);
    body += section("Road matches", "Potentially relevant records from the selected candidate",
      dataTable(["Class or event", "Street or direction", "Overlap", "Assessment", "Reason"], [
        ...(row.restrictions ?? []).map(m => [
          m.class, m.street ?? m.route_number, datum(m.overlap_m, " m"), human(m.classification),
          m.match_reason ?? "Historical geometric match"
        ]),
        ...(row.warnings ?? []).map(m => [
          m.description || "Road warning", m.direction || m.route_number, "Unknown",
          human(m.classification), m.timing_note ?? "Review before dispatch."
        ])
      ]));
    body += section("Routing attempts and coverage", "",
      dataTable(["Attempt", "Trucking layer", "Warning layer", "Outcome"], stages.map(a => [
        human(a.mode), human(a.road_source_coverage?.aq_camion?.status),
        human(a.road_source_coverage?.evenements?.status),
        a.issue ?? a.search_stop ?? (a.candidates?.length ? `Routes ${a.candidates.join(", ")}` : "No additional evidence")
      ])));
  } else if (page === "finance") {
    const fuel = report.diesel;
    const explanation = fuel?.kind === "published_posted_average"
      ? `Published ${esc(fuel.region)} posted average · ${esc(fuel.observed_on)} · ${fuel.cad_per_l.toFixed(3)} CAD/L`
      : fuel ? `Configured diesel assumption · ${fuel.cad_per_l.toFixed(3)} CAD/L` : "Diesel price unavailable";
    body = section("Shipment economics", "Estimated shipment contribution in Canadian dollars",
      `<p>${explanation}</p>${dataTable(["Component", "Estimate"], [
        ["Shipment revenue", money(row.revenue_cad)], ["Fuel volume", datum(row.fuel_l, " L")],
        ["Fuel expense", money(row.fuel_cad)], ["Labor", money(row.labor_cad)],
        ["Non-fuel distance cost", money(row.nonfuel_distance_cad)], ["Fixed trip costs", money(row.fixed_trip_cad)],
        ["Total trip cost", money(row.total_cost_cad)], ["Estimated profit", money(row.profit_cad)]
      ])}`);
    body += section("Weather context", "Shared assessment for the same scenario",
      `<p>${esc(datum(row.weather_flagged_km, " km"))} possible forecast exposure · ${esc(datum(row.weather_coverage_pct, "%"))} classified coverage.</p><p>Base profit uses configured trip costs and the routing estimate. Weather-driven delays and idling are outside this calculation.</p>`);
  }
  $("insights").innerHTML = `<div class="insight-stack">${page === "overview" ? "" : selection}${body}</div>`;
  if ($("insight-selection")) $("insight-selection").onchange = event => select(report.comparisons[Number(event.target.value)]);
}

function render() {
  const key = location.hash.slice(1);
  const page = Object.hasOwn(pages, key) ? key : "planner";
  const [title, description, crumb] = pages[page];
  $("page-title").textContent = title;
  $("page-description").textContent = description;
  $("breadcrumb").textContent = crumb ?? title;
  document.title = `${crumb ?? title} · Freight Intelligence`;
  document.querySelectorAll("nav a").forEach(link => {
    if (link.dataset.page === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  $("planner").hidden = page !== "planner";
  $("insights").hidden = page === "planner";
  if (page === "planner") renderPlanner();
  else renderInsights(page);
}

const input = (label, name, value, type = "number", attributes = "") => `<label>${label}<input name="${name}" type="${type}" value="${esc(value)}" ${attributes}></label>`;
const numeric = (label, name, value, attributes = "step=any min=0 required") => input(label, name, value, "number", attributes);
const fieldset = (title, body, description = "") => `<fieldset class="form-section"><legend>${title}</legend>
  ${description ? `<p>${description}</p>` : ""}<div class="fields">${body}</div></fieldset>`;
const truckFields = [["Length (m)", "length_m"], ["Width (m)", "width_m"], ["Height (m)", "height_m"],
  ["Gross weight (t)", "weight_t"], ["Max axle load (t)", "max_axle_load_t"], ["Fuel use (L/100 km)", "liters_per_100km"]];
const costFields = [["Shipment revenue (CAD)", "revenue_cad"], ["Labor (CAD/h)", "labor_cad_per_hour"],
  ["Non-fuel cost (CAD/km)", "nonfuel_cad_per_km"], ["Fixed trip costs (CAD)", "fixed_trip_cad"]];

function stopFields(label, name, stop) {
  const evidence = stop.evidence ?? {};
  return fieldset(label, [
    numeric("Longitude", `${name}-lon`, stop.coordinates[0], "step=any required"),
    numeric("Latitude", `${name}-lat`, stop.coordinates[1], "step=any required"),
    `<label class="wide">Access<select name="${name}-access"><option value="through">Through traffic</option><option value="local_service" ${stop.access === "local_service" ? "selected" : ""}>Local service with evidence</option></select></label>`,
    `<div class="wide fields" id="${name}-evidence" ${stop.access === "local_service" ? "" : "hidden"}>
      ${input("Official HTTPS rule source", `${name}-url`, evidence.official_source, "url")}
      ${input("Published regulation", `${name}-rule`, evidence.regulation, "text")}
      ${input("Access basis", `${name}-basis`, evidence.basis, "text")}
      ${input("MTMD segment IDs (comma separated)", `${name}-ids`, evidence.segment_ids?.join(", "), "text")}</div>`
  ].join(""));
}

function openEditor() {
  if (!state.defaults) return;
  const draft = state.draft ?? state.defaults;
  $("form-fields").innerHTML = stopFields("Pickup · Boucherville", "pickup", draft.pickup)
    + stopFields("Delivery · Saint-Hyacinthe", "delivery", draft.delivery)
    + fieldset("Schedule · Québec local time", `<div class="wide fields" id="departure-fields">
        ${draft.departures.map((value, i) => input(`Departure ${i + 1}`, "departure", value, "datetime-local", "required")).join("")}</div>
        <button class="button quiet small" type="button" id="add-departure">Add departure</button>
        <button class="button quiet small" type="button" id="remove-departure">Remove last departure</button>
        ${input("Delivery window opens", "delivery-start", draft.delivery_window[0], "datetime-local", "required")}
        ${input("Delivery window closes", "delivery-end", draft.delivery_window[1], "datetime-local", "required")}
        ${numeric("ETA buffer (min)", "eta", draft.eta_buffer_minutes)}
        ${numeric("Pre-trip stop (min)", "stop", draft.pre_departure_stop_minutes)}`)
    + fieldset("Five-axle truck", truckFields.map(([label, name]) => numeric(label, name, draft.truck[name], "step=any min=.01 required")).join("")
      + `<label class="check"><input type="checkbox" name="hazmat" ${draft.truck.hazmat ? "checked" : ""}> Hazardous materials</label>`)
    + fieldset("Shipment economics", costFields.map(([label, name]) => numeric(label, name, draft.costs[name])).join("")
      + numeric("Fallback diesel (CAD/L)", "diesel", draft.costs.diesel_fallback_cad_per_l, "step=any min=.01 placeholder='Use published price only'"),
    "Estimates use the inputs below. The published Montérégie diesel average takes precedence when usable.");
  const form = $("trip-form");
  for (const name of ["pickup", "delivery"]) {
    form.elements.namedItem(`${name}-access`).onchange = e => {
      $(`${name}-evidence`).hidden = e.target.value !== "local_service";
    };
  }
  $("add-departure").onclick = () => {
    const n = $("departure-fields").children.length;
    if (n < 10) $("departure-fields").insertAdjacentHTML("beforeend", input(`Departure ${n + 1}`, "departure", "", "datetime-local", "required"));
  };
  $("remove-departure").onclick = () => {
    if ($("departure-fields").children.length > 2) $("departure-fields").lastElementChild.remove();
  };
  $("form-status").textContent = state.live ? "" : "Live runs need a HeiGIT key in the local server environment.";
  $("submit-trip").disabled = !state.live || state.job;
  $("editor").showModal();
}

function formInputs(form) {
  const fields = new FormData(form);
  const value = name => fields.get(name);
  const num = name => Number(value(name));
  const stops = {};
  for (const name of ["pickup", "delivery"]) {
    const access = value(`${name}-access`);
    stops[name] = { coordinates: [num(`${name}-lon`), num(`${name}-lat`)], access };
    if (access === "local_service") stops[name].evidence = {
      official_source: value(`${name}-url`), regulation: value(`${name}-rule`),
      basis: value(`${name}-basis`), segment_ids: value(`${name}-ids`).split(",").map(s => s.trim()).filter(Boolean)
    };
  }
  return {
    ...stops, departures: fields.getAll("departure"), delivery_window: [value("delivery-start"), value("delivery-end")],
    eta_buffer_minutes: num("eta"), pre_departure_stop_minutes: num("stop"),
    truck: { axles: 5, hazmat: fields.has("hazmat"), ...Object.fromEntries(truckFields.map(([, name]) => [name, num(name)])) },
    costs: { ...Object.fromEntries(costFields.map(([, name]) => [name, num(name)])),
      diesel_fallback_cad_per_l: value("diesel") === "" ? null : num("diesel") },
    weather_severity: state.draft?.weather_severity ?? state.defaults.weather_severity
  };
}

async function submitTrip(event) {
  event.preventDefault();
  if (state.job) return;
  state.job = true;
  $("submit-trip").disabled = true;
  $("form-status").textContent = "Starting the local pipeline…";
  try {
    state.draft = formInputs(event.currentTarget);
    const { job_id } = await api("/api/runs", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(state.draft) });
    $("editor").close();
    notice("Running live comparison. Provider requests and route checks may take several minutes.");
    let job;
    do {
      await new Promise(resolve => setTimeout(resolve, 1800));
      job = await api(`/api/jobs/${job_id}`);
    } while (job.status === "running");
    if (job.status !== "complete") throw new Error(job.message);
    await bootstrap();
    await loadRun(job.run_id);
    location.hash = "planner";
    notice(state.report.comparisons.length ? "" : (state.report.issues?.[0] ?? "No comparisons were returned."));
  } catch (error) {
    if ($("editor").open) $("form-status").textContent = error.message;
    else notice(error.message);
  } finally {
    state.job = false;
    $("submit-trip").disabled = !state.live;
  }
}

function openHistory() {
  $("run-list").innerHTML = state.runs.length ? state.runs.map(run => `<button type="button" class="history-row" data-run="${esc(run.id)}">
    <span>${date(run.started_utc)} · ${clock(run.started_utc)}<small>${esc(run.database)}</small></span>
    ${tag(run.comparisons ? `${run.comparisons} comparisons` : "No route comparisons")}</button>`
  ).join("") : "<p class='empty'>No saved comparisons were found in the local data directory.</p>";
  $("run-list").querySelectorAll("[data-run]").forEach(button => button.onclick = async () => {
    try {
      await loadRun(button.dataset.run);
      $("history-dialog").close();
      location.hash = "planner";
      notice("");
    } catch (error) {
      $("history-dialog").close();
      notice(error.message);
    }
  });
  $("history-dialog").showModal();
}

$("edit").onclick = openEditor;
$("history").onclick = openHistory;
$("fit").onclick = fitRoutes;
$("show-weather").onchange = renderMap;
$("trip-form").onsubmit = submitTrip;
document.querySelectorAll("[data-close]").forEach(button => button.onclick = () => button.closest("dialog").close());
window.addEventListener("hashchange", render);
try {
  await bootstrap();
  const recent = state.runs.find(run => run.comparisons > 0) ?? state.runs[0];
  if (recent) await loadRun(recent.id);
  else render();
} catch (error) {
  render();
  notice(error.message);
}
