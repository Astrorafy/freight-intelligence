import { watchRun } from "./run-monitor.js";
import { shipmentWorkspace, quebecInput } from "./shipments.js";
import { scenarioWorkspace } from "./simulations.js";
import { fuelWorkspace } from "./fuel.js";
import { recommendationCenter } from "./recommendations.js";
import { fleetWorkspace } from "./fleet.js";

const $ = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[c]);
const icons = {
  box: '<path d="m12 3 8 4v10l-8 4-8-4V7l8-4zm0 8 8-4m-8 4L4 7m8 4v10m-4-16 8 4"/>',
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
const localDateTime = value => value && Number.isFinite(Date.parse(value)) ? `${date(value)} · ${clock(value)}` : "Unknown";
function departureStatus(row, report = state.report) {
  const departure = Date.parse(row.departure_local);
  if (!Number.isFinite(departure)) return "Departure unknown";
  return report?.archived_demo || departure <= Date.now() ? "Historical" : "Upcoming";
}
const departureText = (row, report) => `${localDateTime(row.departure_local)} · ${departureStatus(row, report)}`;
const forecastTier = row => ({ hourly: "Hourly Citypage", gdps: "Extended GDPS · 6-hour windows",
  mixed: "Hourly and extended guidance", unknown: "Unknown" }[row.weather_tier] ?? "Historical forecast");
const forecastFreshness = row => departureStatus(row) === "Historical" ? "Historical departure"
  : !row.weather_fresh_until ? "Freshness unknown"
  : Date.parse(row.weather_fresh_until) <= Date.now() ? "Outdated · rerun to refresh"
    : `Refresh by ${localDateTime(row.weather_fresh_until)} Québec time`;
const hazardStatus = sample => sample.hazard_complete === false || sample.severity === "unknown"
  ? (sample.flags?.length ? "Known flags · required evidence incomplete" : "Hazard exposure unknown")
  : sample.severity === "no_flags" ? "No flags in assessed conditions" : human(sample.severity);
const forecastFields = {
  temperature_c: ["Temperature", " °C"], precip_mm_6h: ["Precipitation", " mm / 6 h"],
  snow_water_mm_6h: ["Snow water equivalent", " mm / 6 h"], precip_type: ["Precipitation type", ""],
  gust_kmh: ["Wind gust", " km/h"], visibility_km: ["Visibility", " km"]
};
const forecastValues = sample => Object.entries(sample.fields ?? {}).map(([key, value]) => {
  const [label, unit] = forecastFields[key] ?? [human(key), ""];
  return `${label} ${value == null ? "unknown" : value + unit}`;
}).join(" · ");
const human = value => String(value ?? "unknown").replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
const routeColors = ["#baf18b", "#b0a8ee", "#89cbda", "#e4b383", "#cc9ec3", "#d1d1a2"];
const color = id => routeColors[(id - 1) % routeColors.length];
const severityColors = { low: "#cbd799", moderate: "#efc378", high: "#ec9e77", severe: "#f28f90", flagged: "#efc378", no_flags: "#c1c9c7", unknown: "#879193" };
const state = { report: null, selected: null, runs: [], defaults: null, draft: null, live: false, job: false };
const pages = {
  fleet: ["Fleet", "Manage vehicle specifications, assignments and maintenance."],
  shipments: ["Shipments", "Manage upcoming jobs and open them in the Trip Planner."],
  planner: ["Intelligent Trip Planner", "Compare route options, weather exposure and shipment economics.", "Trip Planner"],
  overview: ["Overview", "Review saved trip decisions and their supporting evidence."],
  weather: ["Weather Intelligence", "Inspect the forecast inputs shared across operational decisions."],
  roads: ["Road Intelligence", "Review road-layer coverage and potential route conflicts."],
  finance: ["Financial Analytics", "Trace estimated shipment profit to its cost and fuel assumptions."],
  fuel: ["Fuel Intelligence", "Compare company fuel costs, tank reserves and refuelling scenarios."],
  simulations: ["What-if Analysis", "Compare hypothetical schedules, vehicles, weather and shipment economics."]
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
  const restore = document.activeElement?.id === "insight-selection";
  state.selected = row;
  render();
  if (restore) $("insight-selection")?.focus({ preventScroll: true });
}

async function api(url, options) {
  const res = await fetch(url, options);
  let valid = true;
  const result = await res.json().catch(() => { valid = false; return null; });
  if (!res.ok || !valid) {
    const error = new Error(typeof result?.detail === "string" ? result.detail
      : "FreightIntel did not return a usable response. Reload the page and try again.");
    if (result?.code === "demo_session_expired") notice(error.message);
    error.status = res.status;
    throw error;
  }
  return result;
}

function notice(message) {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}

async function loadRun(id, scenario = null) {
  state.report = await api(`/api/runs/${encodeURIComponent(id)}`);
  state.selected = state.report.comparisons.find(row =>
    row.route === scenario?.route && row.departure_local === scenario?.departure_local) ?? selectDefault(state.report);
  needsFit = true;
  render();
}

async function bootstrap() {
  const result = await api("/api/bootstrap");
  state.runs = result.runs;
  state.defaults = result.defaults;
  state.live = result.live_available;
  $("hosted-demo").hidden = !result.public_demo;
  $("connection").textContent = result.public_demo ? "Public demo" :
    state.live ? "Live routing enabled" : "Saved results mode";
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
    ? `${tag(report.archived_demo ? "Demo archive" : "Saved run")} <span>${esc(date(report.started_utc))} · ${esc(clock(report.started_utc))} Québec</span>`
    : tag("No saved run");
  if (state.shipment) $("trip-meta").innerHTML += ` ${tag(state.shipment.reference)}`;
  $("metrics").innerHTML = [
    metric("ROUTE OPTIONS", report ? report.routes.length : "—", report ? `${options.length} route and departure scenarios` : "Awaiting comparison", "route"),
    metric("ESTIMATED PROFIT", row ? money(row.profit_cad) : "—", row ? `Route ${row.route} · ${departureText(row)}` : "Shipment contribution in CAD", "chart", "money"),
    metric("FORECAST EXPOSURE", row ? datum(row.weather_flagged_km, " km") : "—", row ? `${datum(row.weather_coverage_pct, "%")} core passage coverage` : "Possible flagged distance", "cloud"),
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
    ${row ? `<div><h3>Route ${row.route} · ${departureText(row)}</h3><div class="review-status">${tag(label, tone)}${row.trade_off === "nondominated" ? "<span>Nondominated in its group</span>" : ""}</div>
    <dl class="review-list">
      <div><dt>Delivery</dt><dd>${esc(human(row.delivery_status))}</dd></div>
      <div><dt>Road records</dt><dd>${matches} to inspect</dd></div>
      <div><dt>Core weather coverage</dt><dd>${datum(row.weather_coverage_pct, "%")}</dd></div>
      <div><dt>Forecast evidence</dt><dd>${esc(forecastTier(row))} · ${esc(forecastFreshness(row))}</dd></div>
      <div><dt>Fuel scenarios</dt><dd><a id="planner-fuel" href="#fuel">Compare a refuelling stop</a></dd></div>
      <div><dt>Business scenarios</dt><dd><button id="planner-simulation" type="button" class="button quiet small">Simulate this trip</button></dd></div>
      ${row.vehicle_suitability ? `<div><dt>Vehicle weather screen</dt><dd>${esc(row.vehicle_suitability.status)}</dd></div>` : ""}
      <div><dt>Trip cost</dt><dd>${money(row.total_cost_cad)}</dd></div>
    </dl></div><div class="review-foot"><a class="button quiet small" href="#roads">Inspect road evidence</a></div>` : ""}`;
  if ($("planner-simulation")) $("planner-simulation").onclick = () =>
    openSimulation({ run_id: report.run_id, route: row.route, departure: row.departure_local });
  if ($("planner-fuel")) $("planner-fuel").onclick = () => { fuelVehicleId = ""; };
  $("comparisons").tabIndex = options.length ? 0 : -1;
  $("fit").disabled = !report?.routes?.length;
  $("comparison-count").textContent = options.length ? `${options.length} scenarios from ${report.routes.length} route candidates` : "Route and departure scenarios";
  $("comparisons").innerHTML = options.length ? `<table><thead><tr>
    <th scope="col">Route</th><th scope="col">Departure</th><th scope="col">ETA</th><th scope="col">Distance</th><th scope="col">Forecast exposure</th><th scope="col">Est. profit</th><th scope="col">Road status</th>
    </tr></thead><tbody>${options.map((option, index) => {
      const [text, kind] = roadLabel(option);
      return `<tr class="${option === row ? "selected" : ""}"><td><button class="row-button" data-row="${index}" aria-pressed="${option === row}" aria-label="Select route ${option.route} departing ${localDateTime(option.departure_local)}"><i class="dot" style="--dot:${color(option.route)}"></i>Route ${option.route}</button></td>
      <td>${localDateTime(option.departure_local)}<small class="departure-label">${departureStatus(option)}</small></td><td>${localDateTime(option.arrival_local)}</td><td>${datum(option.distance_km, " km")}</td>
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
        .bindPopup(`<strong>Segment ${esc(sample.segment)} · ${localDateTime(sample.passage_utc)} Québec</strong><br>${esc((sample.hours ?? []).some(hour => hour.source === "GDPS") ? "GDPS gridded guidance" : sample.site ?? "Forecast site unavailable")}<br>${esc(sample.hazard_complete === false ? "Hazard exposure unknown" : human(sample.window_severity ?? sample.coverage))} · ${esc((sample.hours ?? []).map(hour => hour.condition).join(", ") || "No matched forecast")}`);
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
const dataTable = (headers, rows) => rows.length ? `<div class="table-wrap" role="region" aria-label="${esc(headers.join(", "))}" tabindex="0"><table><thead><tr>${headers.map(header => `<th scope="col">${esc(header)}</th>`).join("")}</tr></thead><tbody>
  ${rows.map(row => `<tr>${row.map(cell => `<td>${esc(cell ?? "Unknown")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : "<p>No records available.</p>";

function renderInsights(page) {
  const report = state.report;
  const row = state.selected;
  const selection = report?.comparisons?.length ? `<label class="comparison-picker">Route and departure<select aria-label="Select route and departure" class="inline-select" id="insight-selection">
    ${report.comparisons.map((item, i) => `<option value="${i}" ${item === row ? "selected" : ""}>Route ${item.route} · ${departureText(item)}</option>`).join("")}</select></label>` : "";
  let body = "";
  if (page === "simulations") {
    $("insights").innerHTML = '<div id="scenario-workspace" class="insight-stack"></div>';
    const source = simulationTarget;
    simulationTarget = null;
    void scenarioUI.open(source);
    return;
  }
  if (page === "fuel") {
    $("insights").innerHTML = `<div class="insight-stack">${fuelVehicleId ? "" : selection}<div id="fuel-workspace"></div></div>`;
    if ($("insight-selection")) $("insight-selection").onchange = event => select(report.comparisons[Number(event.target.value)]);
    void fuelUI.open(fuelVehicleId ? null : report, fuelVehicleId ? null : row, fuelVehicleId);
    return;
  }
  if (page === "overview") {
    body = '<div id="recommendation-center"></div>' + shipmentUI.overview() + fleetUI.overview();
  }
  if (!report) {
    body += section("No comparison loaded", "", `<p>${state.live ? "Start a new trip or open a saved comparison."
      : "Open a saved comparison to see routes, forecasts and costs. Live comparisons require a local HeiGIT key."}</p>
      <button type="button" class="button quiet small" id="empty-history">Open run history</button>`);
  } else if (page === "overview") {
    body += `<div class="metrics">${[
      metric("SAVED RUNS", state.runs.length, "Local SQLite history", "history"),
      metric("CANDIDATE ROUTES", report.routes.length, "Selected run", "route"),
      metric("PILOT OPTIONS", verifiedRows().length, "Passed checked constraints", "check"),
      metric("COMPARISONS", report.comparisons.length, "Route and departure combinations", "chart")
    ].join("")}</div>`;
    if (report.archived_demo) body += section("Keyless demonstration", "",
      '<p>Historical routes and forecasts. Company records and prices are fictional. Road checks were unavailable in this replay.</p><p>© openrouteservice by HeiGIT · Map data © OpenStreetMap contributors · Weather data from Environment and Climate Change Canada.</p>');
    body += section("Run evidence", `${date(report.started_utc)} · ${clock(report.started_utc)} Québec`,
      `<p>SQLite record in <code>${esc(report.database)}</code></p>
      ${list(report.issues)}
      ${dataTable(["Source", "Snapshot IDs"], Object.entries(report.source_snapshots ?? {}).map(([name, id]) => [human(name), Array.isArray(id) ? id.join(", ") || "None" : id]))}`);
  } else if (!row) {
    body = section("No comparison records", "", list(report.issues));
  } else if (page === "weather") {
    const bands = row.weather_km_by_severity ?? {};
    body = section("Forecast exposure", "Advisory estimate for the selected route and departure",
      `<p>${esc(forecastTier(row))} · ${esc(forecastFreshness(row))}</p>
       <p>Missing required hazard fields leave exposure unknown. The timeline shows where evidence is available.</p>` +
      dataTable(["Metric", "Result"], [
        ["Possible flagged distance", datum(row.weather_flagged_km, " km")],
        ["Nominal passage flags", datum(row.weather_nominal_flagged_km, " km")],
        ["Flags introduced only by the ETA buffer", datum(row.weather_buffer_only_km, " km")],
        ["Unclassified or uncovered distance", datum(row.weather_unknown_km, " km")],
        ...Object.entries(bands).map(([name, km]) => [`${human(name)} severity`, datum(km, " km")])
      ]));
    const windows = (report.favorable_windows ?? []).filter(window => Date.parse(window.fresh_until) > Date.now()
      && window.departures_local.some(value => Date.parse(value) > Date.now()));
    body += section("Favorable tested departures", "Road and delivery checks apply before comparing weather",
      windows.length ? dataTable(["Route", "Forecast", "Departure samples", "Reason"], windows.map(window => [
        window.route, forecastTier({ weather_tier: window.tier }),
        window.departures_local.filter(value => Date.parse(value) > Date.now()).map(localDateTime).join(", ") || "Departures passed",
        window.reason
      ])) : "<p>No current favorable window was identified among comparable departures. See the individual timelines and coverage gaps.</p>");
    body += section("Passage timeline", "Québec time · GDPS uses six-hour intervals and a 15 km grid. Numeric visibility is unavailable.",
      dataTable(["Piece / ETA", "Matched interval", "Forecast source / issued", "Exposure", "Fields"], (row.weather_segments ?? [])
        .flatMap(segment => segment.hours?.length ? segment.hours.map(sample => [
          `${segment.segment} · ${localDateTime(segment.passage_utc)}`,
          sample.from_utc ? `${localDateTime(sample.from_utc)} → ${localDateTime(sample.to_utc)}` : localDateTime(sample.valid_utc),
          sample.source === "GDPS" ? `GDPS · ${localDateTime(sample.issued_utc)} · +${sample.lead_hours} h lead · period ends ${localDateTime(sample.valid_utc)}`
            : `${segment.site ?? "Citypage"} · ${localDateTime(sample.issued_utc ?? segment.issued_utc)}`,
          `${hazardStatus(sample)}${(sample.hazard_complete === false && !sample.flags?.length) || (sample.source === "GDPS" && sample.severity === "no_flags") ? "" : ` · ${sample.condition}`} · Core coverage ${human(segment.coverage)}`,
          forecastValues(sample) || "Condition text"
        ]) : [[`${segment.segment} · ${localDateTime(segment.passage_utc)}`, "Unknown", "Unavailable", "Missing", "Unknown"]])));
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
    body += section("Routing attempts and coverage", "Automatic rerouting is experimental. HeiGIT accepted a live avoidance polygon. A distinct automatic reroute has yet to be demonstrated.",
      dataTable(["Attempt", "Trucking layer", "Warning layer", "Outcome"], stages.map(a => [
        human(a.mode), human(a.road_source_coverage?.aq_camion?.status),
        human(a.road_source_coverage?.evenements?.status),
        a.issue ?? a.search_stop ?? (a.candidates?.length ? `Routes ${a.candidates.join(", ")}` : "No additional evidence")
      ])));
  } else if (page === "finance") {
    const fuel = report.diesel;
    const explanation = fuel?.kind === "published_posted_average"
      ? `Published ${esc(fuel.region)} posted average · ${esc(fuel.observed_on)} · ${fuel.cad_per_l.toFixed(3)} CAD/L`
      : fuel?.kind === "company_reported"
        ? `Company diesel price · ${esc(fuel.source)} · ${fuel.cad_per_l.toFixed(3)} CAD/L`
      : fuel ? `Configured diesel assumption · ${fuel.cad_per_l.toFixed(3)} CAD/L` : "Diesel price unavailable";
    body = section("Shipment economics", "Estimated shipment contribution in Canadian dollars",
      `<p>${explanation}</p><button type="button" id="finance-simulation" class="button quiet small">Test this trip in What-if Analysis</button>${dataTable(["Component", "Estimate"], [
        ["Shipment revenue", money(row.revenue_cad)], ["Fuel volume", datum(row.fuel_l, " L")],
        ["Fuel expense", money(row.fuel_cad)], ["Labor", money(row.labor_cad)],
        ["Non-fuel distance cost", money(row.nonfuel_distance_cad)], ["Fixed trip costs", money(row.fixed_trip_cad)],
        ["Total trip cost", money(row.total_cost_cad)], ["Estimated profit", money(row.profit_cad)]
      ])}`);
    body += section("Weather context", "Shared assessment for the same scenario",
      `<p>${esc(datum(row.weather_flagged_km, " km"))} possible forecast exposure · ${esc(datum(row.weather_coverage_pct, "%"))} core passage coverage · ${esc(forecastTier(row))} · ${esc(forecastFreshness(row))}.</p><p>Base profit uses configured trip costs and the routing estimate. Weather-driven delays and idling are outside this calculation.</p>`);
  }
  if (page === "finance") body += (report && row ? '<div id="fuel-finance"></div>' : "") + fleetUI.analytics();
  if (page === "roads" && row && report?.inputs?.vehicle_context) {
    const vehicle = report.inputs.vehicle_context;
    body += section("Vehicle restrictions", "Specifications recorded for this comparison", `
      <p>${esc(vehicle.unit)} · Estimated loaded gross ${esc(report.inputs.truck.weight_t)} t · Maximum gross ${esc(vehicle.max_gross_kg)} kg.</p>
        <p>Recorded axle layout · ${esc(vehicle.axle_layout || "Unknown")}</p>
      ${vehicle.weight_notes ? `<p>Manual note for review · ${esc(vehicle.weight_notes)}</p>` : ""}
      ${row.vehicle_suitability ? `<p>Weather suitability · ${esc(row.vehicle_suitability.status)}. ${esc(row.vehicle_suitability.reason)}</p>` : ""}`);
  }
  $("insights").innerHTML = `<div class="insight-stack">${page === "overview" ? "" : selection}${body}</div>`;
  if ($("empty-history")) $("empty-history").onclick = openHistory;
  if ($("finance-simulation")) $("finance-simulation").onclick = () =>
    openSimulation({ run_id: report.run_id, route: row.route, departure: row.departure_local });
  if ($("fuel-finance")) void fuelUI.finances($("fuel-finance"), report, row);
  if (page === "overview") {
    shipmentUI.bindOverview();
    recommendations.render();
    void recommendations.refresh();
  }
  if ($("insight-selection")) $("insight-selection").onchange = event => select(report.comparisons[Number(event.target.value)]);
}

function render() {
  const key = location.hash.slice(1);
  const page = Object.hasOwn(pages, key) ? key : "planner";
  const [title, description, crumb] = pages[page];
  $("workspace-nav").value = page;
  $("page-title").textContent = title;
  $("page-description").textContent = description;
  $("breadcrumb").textContent = crumb ?? title;
  document.title = `${crumb ?? title} · FreightIntel`;
  document.querySelectorAll("nav a").forEach(link => {
    if (link.dataset.page === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  $("planner").hidden = page !== "planner";
  $("shipments").hidden = page !== "shipments";
  $("fleet").hidden = page !== "fleet";
  $("insights").hidden = ["planner", "shipments", "fleet"].includes(page);
  const action = { shipments: ["box", "New shipment", () => shipmentUI.edit()],
    fleet: ["road", "New vehicle", () => fleetUI.edit()] }[page] ?? ["sliders", "Configure trip", openEditor];
  $("edit").innerHTML = icon(action[0]) + action[1];
  $("edit").disabled = !state.defaults;
  $("edit").onclick = action[2];
  if (page === "planner") renderPlanner();
  else if (page === "shipments") shipmentUI.render();
  else if (page === "fleet") fleetUI.render();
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
  const linked = state.shipment;
  const vehicle = state.vehicle;
  $("editor-title").textContent = linked ? `Analyze ${linked.reference}` : "Configure trip";
  $("form-fields").innerHTML = (linked ? fieldset("Shipment inputs",
    `<p class="wide">${esc(linked.pickup_label)} → ${esc(linked.delivery_label)}<br>
    Cargo ${esc(linked.cargo_kg)} kg · Revenue ${money(linked.revenue_cad)} CAD<br>
    Earliest pickup ${date(linked.pickup_at)} ${clock(linked.pickup_at)} · Deadline ${date(linked.deadline)} ${clock(linked.deadline)}</p>`
  ) : stopFields("Pickup · Boucherville", "pickup", draft.pickup)
    + stopFields("Delivery · Saint-Hyacinthe", "delivery", draft.delivery))
    + fieldset("Schedule · Québec local time", `<p class="wide">Compare 2–10 departure times across the next seven days. Later departures use broader forecast periods where available.</p><div class="wide fields" id="departure-fields">
        ${draft.departures.map((value, i) => input(`Departure ${i + 1}`, "departure", value, "datetime-local", "required")).join("")}</div>
        <button class="button quiet small" type="button" id="add-departure">Add departure</button>
        <button class="button quiet small" type="button" id="remove-departure">Remove last departure</button>
        ${input("Delivery window opens", "delivery-start", draft.delivery_window[0], "datetime-local", "required")}
        ${input("Delivery window closes", "delivery-end", draft.delivery_window[1], "datetime-local", "required")}
        ${numeric("ETA buffer (min)", "eta", draft.eta_buffer_minutes)}
        ${numeric("Pre-trip stop (min)", "stop", draft.pre_departure_stop_minutes)}`)
    + fieldset("Five-axle truck", (vehicle
      ? `<p class="wide">${esc(vehicle.unit)} · ${esc(vehicle.manufacturer)} ${esc(vehicle.model)}<br>
         ${vehicle.length_m} × ${vehicle.width_m} × ${vehicle.height_m} m · ${vehicle.tare_kg} kg tare · ${vehicle.max_payload_kg} kg maximum payload<br>
         ${vehicle.liters_per_100km} L/100 km · ${vehicle.max_axle_load_t} t maximum axle load</p>`
         + (linked ? "" : numeric("Cargo weight (kg)", "vehicle-cargo", draft.vehicle_cargo_kg ?? 0))
      : truckFields.map(([label, name]) => numeric(label, name, draft.truck[name], "step=any min=.01 required")).join(""))
      + `<label class="check"><input type="checkbox" name="hazmat" ${draft.truck.hazmat ? "checked" : ""}> Hazardous materials</label>`)
    + fieldset("Shipment economics", costFields.filter(([, name]) => name === "revenue_cad" ? !linked : !vehicle)
      .map(([label, name]) => numeric(label, name, draft.costs[name])).join("")
      + (vehicle ? `<p class="wide">${money(vehicle.labor_cad_per_hour)}/h labor · ${money(vehicle.nonfuel_cad_per_km + vehicle.maintenance_cad_per_km)}/km operating and maintenance · ${money(vehicle.fixed_trip_cad)} fixed</p>` : "")
      + numeric("Company diesel price (CAD/L)", "company-diesel", draft.costs.company_diesel_cad_per_l, "step=any min=.01")
      + input("Company price source", "company-diesel-source", draft.costs.company_diesel_source, "text", "maxlength=250")
      + numeric("Explicit fallback assumption (CAD/L)", "diesel", draft.costs.diesel_fallback_cad_per_l, "step=any min=.01")
      + `<label class="check"><input type="checkbox" name="public-diesel" ${draft.costs.use_public_diesel_benchmark ? "checked" : ""}>
          Optional published Montérégie benchmark</label>`,
      "An entered company price takes precedence. An assigned vehicle can supply its saved company price and consumption.");
  const form = $("trip-form");
  for (const name of linked ? [] : ["pickup", "delivery"]) {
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
  const unsupported = vehicle && (vehicle.archived || vehicle.availability !== "Available" || vehicle.axles !== 5 || vehicle.fuel_type !== "Diesel");
  if (unsupported) $("form-status").textContent = "This vehicle is unavailable or outside the five-axle diesel pilot.";
  $("submit-trip").disabled = !state.live || state.job || unsupported;
  $("editor").showModal();
}

function formInputs(form) {
  const fields = new FormData(form);
  const value = name => fields.get(name);
  const num = name => Number(value(name));
  const stops = {};
  for (const name of state.shipment ? [] : ["pickup", "delivery"]) {
    const access = value(`${name}-access`);
    stops[name] = { coordinates: [num(`${name}-lon`), num(`${name}-lat`)], access };
    if (access === "local_service") stops[name].evidence = {
      official_source: value(`${name}-url`), regulation: value(`${name}-rule`),
      basis: value(`${name}-basis`), segment_ids: value(`${name}-ids`).split(",").map(s => s.trim()).filter(Boolean)
    };
  }
  return {
    ...(state.shipment ? { shipment_id: state.shipment.id, shipment_planning_version: state.shipment.planning_version } : {}),
    ...(state.vehicle ? { vehicle_id: state.vehicle.id, vehicle_version: state.vehicle.version,
      vehicle_cargo_kg: state.shipment ? state.shipment.cargo_kg : num("vehicle-cargo") } : {}),
    ...stops, departures: fields.getAll("departure"), delivery_window: [value("delivery-start"), value("delivery-end")],
    eta_buffer_minutes: num("eta"), pre_departure_stop_minutes: num("stop"),
    truck: { axles: 5, hazmat: fields.has("hazmat"), ...Object.fromEntries(truckFields.map(([, name]) => [name, num(name)])) },
    costs: { ...Object.fromEntries(costFields.map(([, name]) => [name, num(name)])),
      diesel_fallback_cad_per_l: value("diesel") === "" ? null : num("diesel"),
      company_diesel_cad_per_l: value("company-diesel") === "" ? null : num("company-diesel"),
      company_diesel_source: value("company-diesel-source"), use_public_diesel_benchmark: fields.has("public-diesel") },
    weather_severity: state.draft?.weather_severity ?? state.defaults.weather_severity
  };
}

let pendingJob = null;
let monitoring = false;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

function rememberJob(id) {
  pendingJob = id;
  state.job = Boolean(id);
  try {
    if (id) sessionStorage.setItem("freight.pending-run", id);
    else sessionStorage.removeItem("freight.pending-run");
  } catch { /* The in-page status still works when browser storage is unavailable. */ }
}

function runMessage(message, actions = [], busy = false) {
  const container = $("run-progress");
  container.hidden = !message;
  container.classList.toggle("working", busy);
  if ($("run-message").textContent !== message) $("run-message").textContent = message;
  const panel = $("run-actions");
  panel.replaceChildren();
  for (const [label, callback] of actions) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button quiet small";
    button.textContent = label;
    button.onclick = callback;
    panel.append(button);
  }
}

async function monitorRun() {
  const id = pendingJob;
  if (!id || monitoring) return;
  monitoring = true;
  runMessage("Checking run status…", [], true);
  try {
    const job = await watchRun(() => api(`/api/jobs/${encodeURIComponent(id)}`, { signal: AbortSignal.timeout(8000) }),
      { onProgress: message => runMessage(message, [], true), sleep });
    if (job.status === "paused") {
      runMessage(job.reason === "slow" ? "The comparison is still running. You can keep browsing and check again."
        : "The server could not be reached. The comparison may still be running.", [["Check run status", monitorRun]]);
      return;
    }
    rememberJob(null);
    if (job.status === "missing") {
      try { await bootstrap(); } catch { /* History may be unavailable until the server returns. */ }
      runMessage("Run status is unavailable, possibly after a server restart. Check history before starting again.",
        [["Open run history", openHistory]]);
      return;
    }
    if (job.status !== "complete") {
      runMessage(job.message ?? "The comparison could not finish. Check Run history or review the trip inputs.",
        [["Review trip inputs", openEditor], ["Open run history", openHistory]]);
      return;
    }
    await bootstrap();
    await Promise.all([shipmentUI.refresh(), fleetUI.refresh()]);
    const openSaved = async () => {
      try {
        await loadRun(job.run_id);
        location.hash = "planner";
        runMessage(job.shipment_linked === false ? "Run saved. The shipment changed before the result could be linked."
          : state.report.comparisons.length ? "" : (state.report.issues?.[0] ?? "No route comparisons were returned."),
          state.report.comparisons.length ? [] : [["Review trip inputs", openEditor]]);
      } catch {
        runMessage("The run was saved, but the report could not be opened. Try Run history.",
          [["Open run history", openHistory]]);
      }
    };
    if (!location.hash || location.hash === "#planner") await openSaved();
    else runMessage("The comparison finished. Open the result when ready.", [["Open comparison", openSaved]]);
  } catch {
    runMessage("The comparison status could not be refreshed. Check Run history for the saved result.",
      [["Open run history", openHistory], ...(pendingJob ? [["Check run status", monitorRun]] : [])]);
  } finally {
    monitoring = false;
    $("submit-trip").disabled = !state.live || state.job;
  }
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
    rememberJob(job_id);
    $("editor").close();
  } catch (error) {
    state.job = false;
    $("form-status").textContent = error.message;
    $("submit-trip").disabled = !state.live;
    return;
  }
  await monitorRun();
}

async function openHistory() {
  const dialog = $("history-dialog");
  if (dialog.open) return;
  $("run-list").innerHTML = "<p class='empty' role='status'>Loading saved comparisons…</p>";
  dialog.showModal();
  let historyUnavailable = false;
  try { await bootstrap(); } catch { historyUnavailable = true; }
  if (!dialog.open) return;
  $("run-list").innerHTML = state.runs.length ? state.runs.map(run => `<button type="button" class="history-row" data-run="${esc(run.id)}">
    <span>${date(run.started_utc)} · ${clock(run.started_utc)}<small>${esc(run.database)}</small></span>
    ${tag(run.comparisons ? `${run.comparisons} comparisons` : "No route comparisons")}</button>`
  ).join("") : `<p class="empty">${historyUnavailable
    ? "Run history is unavailable. Check the local server and try again."
    : "No saved comparisons yet. Configure a live trip or start the keyless demo."}</p>`;
  $("run-list").querySelectorAll("[data-run]").forEach(button => button.onclick = async () => {
    try {
      state.shipment = null;
      state.vehicle = null;
      state.draft = null;
      await loadRun(button.dataset.run);
      $("history-dialog").close();
      location.hash = "planner";
      notice("");
    } catch (error) {
      $("history-dialog").close();
      notice(error.message);
    }
  });
}

function openShipmentPlan(shipment) {
  const pickup = Date.parse(shipment.pickup_at);
  const deadline = Date.parse(shipment.deadline);
  const first = Math.max(pickup, Math.ceil((Date.now() + 60_000) / 60_000) * 60_000);
  const later = Math.min(first + 3600_000, deadline - 60_000);
  state.shipment = shipment;
  state.vehicle = fleetUI.list().find(vehicle => vehicle.id === shipment.vehicle_id) ?? null;
  state.draft = { ...state.defaults, departures: [quebecInput(first), later > first ? quebecInput(later) : ""],
    delivery_window: [quebecInput(pickup), quebecInput(deadline)] };
  openEditor();
}

const shipmentUI = shipmentWorkspace({ api, esc, tag, date, clock, money, section, input, numeric, fieldset,
  defaults: () => state.defaults, vehicles: () => fleetUI.list(), refreshFleet: () => fleetUI.refresh(),
  openPlan: openShipmentPlan, openFuel: openVehicleFuel,
  simulate: item => openSimulation({ shipment_id: item.id }), openRun: async (id, page = "planner", scenario = null) => {
    state.shipment = null;
    state.vehicle = null;
    state.draft = null;
    fuelVehicleId = "";
    await loadRun(id, scenario);
    location.hash = page;
  } });

const fleetUI = fleetWorkspace({ api, esc, tag, date, clock, money, section, input, numeric, fieldset, dataTable,
  refreshShipments: () => shipmentUI.refresh(), openFuel: vehicle => openVehicleFuel(vehicle.id), openPlan: vehicle => {
    state.shipment = null;
    state.vehicle = vehicle;
    state.draft = null;
    openEditor();
  } });

let fuelVehicleId = "";
const fuelUI = fuelWorkspace({ api, esc, section, dataTable, money, tag, dateTime: localDateTime,
  quebecInput, vehicles: () => fleetUI.list() });

function openVehicleFuel(id) {
  fuelVehicleId = id;
  location.hash = "fuel";
  render();
}

document.querySelector('[data-page="fuel"]').addEventListener("click", () => {
  fuelVehicleId = "";
  if (location.hash === "#fuel") render();
});

let simulationTarget = null;
const scenarioUI = scenarioWorkspace({
  api, esc, section, dataTable, money, dateTime: localDateTime, quebecInput,
  runs: () => state.runs, vehicles: () => fleetUI.list(), shipments: () => shipmentUI.list(),
  openRun: async (id, row) => {
    await loadRun(id, row);
    location.hash = "planner";
  }
});

function openSimulation(source) {
  simulationTarget = source;
  if (location.hash === "#simulations") render();
  else location.hash = "simulations";
}

const recommendations = recommendationCenter({
  api, esc, section, tag, localDateTime,
  openShipment: async id => { await shipmentUI.refresh(); shipmentUI.open(id); },
  openVehicle: async id => { await fleetUI.refresh(); fleetUI.open(id); },
  openRun: async target => {
    state.shipment = null;
    state.vehicle = null;
    state.draft = null;
    fuelVehicleId = "";
    await loadRun(target.run_id, target);
    location.hash = target.page ?? "planner";
  }
});

$("editor").addEventListener("close", () => {
  if (!state.job) { state.shipment = null; state.vehicle = null; state.draft = null; }
});
$("history").onclick = openHistory;
$("fit").onclick = fitRoutes;
$("show-weather").onchange = renderMap;
$("trip-form").onsubmit = submitTrip;
document.querySelectorAll("[data-close]").forEach(button => button.onclick = () => button.closest("dialog").close());
$("workspace-nav").replaceChildren(...Array.from(document.querySelectorAll("nav [data-page]"), link =>
  new Option(link.textContent.trim(), link.dataset.page)));
$("workspace-nav").onchange = event => { location.hash = event.target.value; };
document.querySelector(".skip-link").onclick = event => {
  event.preventDefault();
  $("page-title").focus();
};
window.addEventListener("hashchange", () => {
  render();
  $("page-title").focus({ preventScroll: true });
  $("page-title").scrollIntoView({ block: "nearest" });
});
window.addEventListener("focus", () => {
  const page = location.hash.slice(1);
  if (state.report && ["weather", "finance"].includes(page)) renderInsights(page);
  if (page === "overview") void recommendations.refresh();
});
window.setInterval(() => {
  if (!document.hidden && location.hash === "#overview") void recommendations.refresh();
}, 60_000);
try {
  await bootstrap();
  await Promise.all([shipmentUI.refresh(), fleetUI.refresh()]);
  const recent = state.runs.find(run => run.comparisons > 0) ?? state.runs[0];
  if (recent) await loadRun(recent.id);
  else render();
  try { rememberJob(sessionStorage.getItem("freight.pending-run")); } catch { /* Watching is optional on reload. */ }
  if (pendingJob) void monitorRun();
} catch (error) {
  render();
  notice(error.message);
}
