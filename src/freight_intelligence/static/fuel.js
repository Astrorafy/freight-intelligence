export function fuelWorkspace({ api, esc, section, dataTable, money, tag, dateTime, quebecInput, vehicles }) {
  let resources = null, current = null, profile = null, selectedVehicle = "", selectedRegion = "16";
  let scope = null, version = 0, message = "", loading = false;
  const write = (method, data) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  const number = (form, name) => form.get(name) === "" || form.get(name) == null ? null : Number(form.get(name));
  const value = (form, name) => form.get(name) || null;
  const numeric = (label, name, amount, minimum = "0") =>
    `<label>${label}<input type="number" step="any" min="${minimum}" name="${name}" value="${esc(amount)}"></label>`;
  const text = (label, name, val = "", maxlength = 250) =>
    `<label>${label}<input name="${name}" value="${esc(val)}" maxlength="${maxlength}"></label>`;
  const query = (report, row) => new URLSearchParams({ run_id: report.run_id, route: row.route, departure: row.departure_local });
  const vehicle = () => vehicles().find(unit => unit.id === selectedVehicle);
  const monetary = value => value == null ? "Unknown" : `${Number(value).toFixed(3)} CAD/L`;

  async function loadProfile() {
    profile = selectedVehicle ? await api(`/api/fleet/${selectedVehicle}/fuel`) : null;
  }

  async function loadContext() {
    current = scope?.row ? await api(`/api/fuel/scenarios?${query(scope.report, scope.row)}`) : null;
    if (current?.vehicle?.id) selectedVehicle = current.vehicle.id;
    await loadProfile();
  }

  async function open(report, row, vehicleId = "") {
    const token = ++version;
    scope = { report, row };
    selectedVehicle = row ? report?.inputs?.vehicle_context?.id ?? vehicleId : vehicleId || selectedVehicle;
    current = null;
    profile = null;
    loading = true;
    message = "";
    render();
    try {
      resources = await api("/api/fuel/resources");
      if (token === version) await loadContext();
    } catch (error) {
      if (token === version) message = error.message;
    } finally {
      if (token === version) {
        loading = false;
        render();
      }
    }
  }

  function market() {
    const series = resources?.regional ?? [];
    const region = series.find(item => item.code === selectedRegion) ?? series[0];
    const latest = region?.daily.slice(-12).reverse() ?? [];
    const history = region?.monthly.slice(-18).reverse() ?? [];
    const statuses = Object.entries(resources?.sources ?? {}).map(([name, source]) =>
      `<li>${esc(name === "stations" ? "Station map" : `Regional CSV ${name.split(":")[1]}`)} · ${esc(source.status)}
      ${source.fetched_utc ? ` · ${esc(dateTime(source.fetched_utc))}` : ""}
      ${source.error ? ` · ${esc(source.error)}` : ""}</li>`).join("");
    return section("Optional market benchmarks", "Published Québec regional averages in CAD/L. Station prices and company costs vary.",
      `<div class="shipment-actions"><button id="fuel-refresh" class="button quiet"
       ${loading || resources?.refresh_available === false ? "disabled" : ""}>Refresh public data</button>
       <a class="button quiet" href="https://regieessencequebec.ca/" target="_blank" rel="noopener noreferrer">Official station prices</a></div>
       ${resources?.refresh_available === false ? "<p>Live benchmark refresh is disabled in the public demo. Use fictional company inputs to compare fuel scenarios.</p>" : ""}
       ${statuses ? `<ul>${statuses}</ul>` : ""}
       ${series.length ? dataTable(["Region", "Latest average", "Observation date", "Status"], series.map(row =>
         [row.name, monetary(row.latest.cad_per_l), row.latest.date, row.status])) : "<p>No published benchmarks cached. Company inputs can be used independently.</p>"}
       ${region ? `<label class="fuel-pick">Trend region <select id="fuel-trend">
          ${series.map(item => `<option value="${item.code}" ${item === region ? "selected" : ""}>${esc(item.name)}</option>`).join("")}</select></label>
          <div class="fuel-trends">
           <div><h3>Recent daily observations</h3>${dataTable(["Date", "Average"], latest.map(row => [row.date, monetary(row.cad_per_l)]))}</div>
           <div><h3>Monthly trend</h3>${dataTable(["Month", "Mean of daily observations", "Samples"], history.map(row =>
             [row.month, monetary(row.cad_per_l), row.observations]))}</div>
          </div>` : ""}`);
  }

  function company() {
    const unit = vehicle() ?? current?.vehicle;
    const options = vehicles().filter(item => !item.archived && item.fuel_type === "Diesel");
    const linked = current?.vehicle;
    const pick = linked ? `<p>Route vehicle · ${esc(linked.unit)} · ${esc(linked.tank_l)} L at time of analysis</p>` :
      `<label class="fuel-pick">Fleet diesel vehicle<select id="fuel-vehicle">
       <option value="">Manual trip inputs</option>${options.map(item =>
         `<option value="${item.id}" ${item.id === selectedVehicle ? "selected" : ""}>${esc(item.unit)}</option>`).join("")}</select></label>`;
    return section("Company fuel inputs", "Company prices and recorded vehicle values take precedence in fuel comparisons.",
      pick + (unit && !unit.archived ? `<p>Fleet tank capacity · ${esc(unit.tank_l)} L</p><form id="fuel-profile">
        <div class="fields">
        ${numeric("Company diesel price (CAD/L)", "company_price", profile?.company_price, ".01")}
        ${text("Price source or invoice date", "company_price_source", profile?.company_price_source)}
        ${numeric("Company consumption (L/100 km)", "consumption_l_100km", profile?.consumption_l_100km ?? unit.liters_per_100km, ".01")}
        ${numeric("Current fuel level (L)", "level_l", profile?.level_l)}
        ${numeric("Required reserve (L)", "reserve_l", profile?.reserve_l)}
        <label>Reading time (Québec)<input name="observed_at" type="datetime-local" value="${esc(profile?.observed_at ? quebecInput(profile.observed_at) : "")}"></label>
        <label>Reading source<select name="source"><option>Observed reading</option><option ${profile?.source === "Manual estimate" ? "selected" : ""}>Manual estimate</option></select></label>
        </div><button class="button primary">Save fuel inputs</button></form>` :
        "<p>Select a fleet vehicle to record company prices and readings, or enter figures directly in a trip scenario.</p>"));
  }

  const savedRows = rows => rows.map(item => [
    item.station, item.status, item.price_kind, item.reference_kind, money(item.price_difference_cad),
    money(item.detour_cost_cad), money(item.estimated_net_savings_cad), `${item.fuel_at_delivery_l} L`, dateTime(item.latest_arrival)
  ]);

  function trip() {
    const row = scope?.row;
    if (!row) return section("Fuel scenarios", "Compare the same fuel purchase after detour expenses",
      '<p>Open a saved route and departure in <a href="#planner">Trip Planner</a> to evaluate a stop.</p>');
    if (!current) return section("Fuel scenarios", "", "<p>Loading saved route evidence…</p>");
    const stations = current.stations;
    const status = current.station_source;
    const regions = (resources?.regional ?? []).filter(item => item.status === "published");
    const stationOptions = stations.map(item => `<option value="${esc(item.id)}">${esc(item.name)} · ${item.route_km} km along route</option>`).join("");
    const period = scope.report.archived_demo || Date.parse(row.departure_local) <= Date.now() ? "Historical" : "Upcoming";
    return section("Potential refuelling locations", `Route ${row.route} · ${esc(dateTime(row.departure_local))} · ${period}`,
      `<p>Map proximity identifies candidates. Commercial access, fuel availability and approach roads require confirmation.</p>
       ${status.status !== "cached" ? `<p>Station source ${esc(status.status)}. Manual candidates are available.</p>` : ""}
       ${stations.length ? dataTable(["Station / address", "Route position (km)", "Straight-line offset (km)", "Published diesel", "Truck access"],
         stations.map(item => [`${item.name} · ${item.address}`, item.route_km, item.offset_km,
           `${monetary(item.posted_price_cad_per_l)} · ${dateTime(item.published_utc)}`, item.truck_access])) : "<p>No mapped station candidates in current evidence.</p>"}`) +
      section("Compare a refuelling stop", "Use your actual prices and truck data. Enter the round trip as separate approach and return legs.",
      `<form id="fuel-scenario"><div class="fields">
        <label class="wide">Mapped station<select name="station_id"><option value="">Enter a stop manually</option>${stationOptions}</select></label>
        ${text("Manual stop name", "station_name", "", 100)}
        ${numeric("Manual stop position along route (km)", "route_km", null)}
        ${numeric("Tank capacity override (L, manual trip only)", "tank_l", null, ".01")}
        ${numeric("Starting fuel override (L)", "level_l", null)}
        ${numeric("Reserve override (L)", "reserve_l", null)}
        ${numeric("Company consumption override (L/100 km)", "consumption_l_100km", null, ".01")}
        ${numeric("Outbound detour (km)", "outbound_km", null)}
        ${numeric("Return detour (km)", "return_km", null)}
        ${numeric("Extra driving and stop time (min)", "extra_minutes", null)}
        ${numeric("Additional fees (CAD)", "extra_cad", null)}
        ${numeric("Purchase quantity (L)", "purchase_l", null, ".01")}
        ${numeric("Stop diesel price (CAD/L)", "station_price", null, ".01")}
        <label>Stop price basis<select name="price_kind"><option value="station quote">Station or company quote</option><option value="published station price">Optional posted station price</option><option value="assumption">Explicit assumption</option></select></label>
        <label>Quote time (Québec)<input name="quote_at" type="datetime-local"></label>
        ${text("Quote or assumption source", "price_source")}
        <label>Reference price basis<select name="reference_kind"><option value="company">Company price</option><option value="regional">Optional regional benchmark</option><option value="assumption">Explicit assumption</option></select></label>
        <label>Benchmark region<select name="region">${regions.map(item => `<option ${item.code === "16" ? "selected" : ""} value="${item.code}">${esc(item.name)}</option>`).join("")}</select></label>
        ${numeric("Reference price override (CAD/L)", "reference_price", null, ".01")}
        ${text("Company reference override source", "company_ref_source")}
        ${text("Commercial access note (optional)", "access_evidence")}
        ${numeric("Manual consumption contingency (%)", "consumption_adjustment_pct", null)}
        ${text("Contingency reason", "assumption_reason")}
       </div><p>Blank overrides use saved company inputs where present. Weather is shown as route context and never automatically changes consumption.</p>
       <button class="button primary">Calculate and save scenario</button></form>`) +
      section("Saved comparison scenarios", "Equal-volume purchase savings less extra fuel, driving, labour and fees",
      current.scenarios.length ? dataTable(["Stop", "Review status", "Stop price", "Reference", "Price savings", "Extra costs", "Net savings", "Arrival fuel", "Buffered arrival"],
        savedRows(current.scenarios)) + current.scenarios.map(item => `<details class="recommendation-card"><summary><strong>${esc(item.station)} · ${esc(money(item.estimated_net_savings_cad))}</strong>
        ${tag(item.status, item.status === "fails checks" ? "danger" : "neutral")}</summary><div class="recommendation-body">
        <p>${esc(item.price_kind)} · ${monetary(item.station_price)} · ${esc(item.inputs.price_source)}. Reference ${monetary(item.reference_price)} · ${esc(item.inputs.reference_source)}.</p>
        <p>Without stopping · ${item.base_fuel_at_delivery_l} L at delivery · ${item.base_meets_reserve ? "meets estimated reserve" : "falls below estimated reserve"}.</p>
        <p>Before stop ${item.fuel_before_stop_l} L · After purchase ${item.fuel_after_purchase_l} L · At delivery ${item.fuel_at_delivery_l} L · Required reserve ${item.reserve_l} L.</p>
        <p>Saved weather · ${esc(item.weather.status)} · ${esc(item.weather.tier ?? "unknown")} · Near stop ${esc(item.weather.near_stop_severity ?? "unknown")}
        ${item.weather.near_stop_hazards?.length ? ` · ${esc(item.weather.near_stop_hazards.join(", "))}` : ""}.</p>
        <ul>${[...item.failures, ...item.gaps].map(note => `<li>${esc(note)}</li>`).join("")}</ul></div></details>`).join("") : "<p>No fuel scenarios saved for this departure.</p>");
  }

  function render() {
    const root = document.getElementById("fuel-workspace");
    if (!root) return;
    root.innerHTML = `<p id="fuel-status" role="status">${esc(message || (loading ? "Loading fuel evidence…" : ""))}</p>${company()}${trip()}${market()}`;
    const refresh = root.querySelector("#fuel-refresh");
    refresh.onclick = () => task(refresh, async () => {
      resources = await api("/api/fuel/resources", write("POST", {}));
      await loadContext();
      message = "Public source refresh completed. Check source status for any gaps.";
    });
    const trend = root.querySelector("#fuel-trend");
    if (trend) trend.onchange = () => {
      selectedRegion = trend.value;
      // Keep any in-progress scenario fields while changing the benchmark display.
      trend.closest("article").outerHTML = market();
      root.querySelector("#fuel-trend")?.focus();
      bindMarket();
    };
    function bindMarket() {
      const panel = root.querySelector("#fuel-refresh").closest("article");
      // Rebind panel actions using a full render only after the user asks to refresh sources.
      panel.querySelector("#fuel-refresh").onclick = refresh.onclick;
      const select = panel.querySelector("#fuel-trend");
      if (select) select.onchange = trend.onchange;
    }
    const pick = root.querySelector("#fuel-vehicle");
    if (pick) pick.onchange = () => task(pick, async () => { selectedVehicle = pick.value; await loadProfile(); });
    const profileForm = root.querySelector("#fuel-profile");
    if (profileForm) profileForm.onsubmit = event => {
      event.preventDefault();
      const form = new FormData(profileForm);
      void task(event.submitter, async () => {
        const data = Object.fromEntries(["company_price", "consumption_l_100km", "level_l", "reserve_l"].map(key => [key, number(form, key)]));
        Object.assign(data, Object.fromEntries(["company_price_source", "observed_at", "source"].map(key => [key, value(form, key)])));
        profile = await api(`/api/fleet/${selectedVehicle}/fuel`, write("PUT", data));
        message = "Company fuel inputs saved.";
      });
    };
    const scenarioForm = root.querySelector("#fuel-scenario");
    if (scenarioForm) scenarioForm.onsubmit = event => {
      event.preventDefault();
      const form = new FormData(scenarioForm);
      void task(event.submitter, async () => {
        const keys = ["route_km", "tank_l", "level_l", "reserve_l", "consumption_l_100km", "outbound_km",
          "return_km", "extra_minutes", "extra_cad", "purchase_l", "station_price", "reference_price", "consumption_adjustment_pct"];
        const data = Object.fromEntries(keys.map(key => [key, number(form, key)]));
        for (const key of ["station_id", "station_name", "price_kind", "quote_at", "price_source", "reference_kind",
          "region", "company_ref_source", "access_evidence", "assumption_reason"]) data[key] = value(form, key);
        Object.assign(data, { run_id: scope.report.run_id, route: scope.row.route, departure: scope.row.departure_local,
          vehicle_id: selectedVehicle || null });
        const saved = await api("/api/fuel/scenarios", write("POST", data));
        current.scenarios.unshift(saved);
        message = "Fuel scenario saved. Review its checks and uncertainties.";
      });
    };
  }

  async function task(button, operation) {
    button.disabled = true;
    const status = document.getElementById("fuel-status");
    status.textContent = "Working…";
    try {
      await operation();
      render();
    } catch (error) {
      status.textContent = error.message;
      button.disabled = false;
    }
  }

  async function finances(root, report, row) {
    try {
      const context = await api(`/api/fuel/scenarios?${query(report, row)}`);
      if (root.isConnected && context.scenarios.length) root.innerHTML = section("Refuelling economics",
        "Scenario estimates for this route and departure. The original shipment profit is shown separately.",
        dataTable(["Stop", "Review status", "Stop price", "Reference", "Price savings", "Extra costs", "Net savings", "Arrival fuel", "Buffered arrival"],
          savedRows(context.scenarios)));
    } catch {
      if (root.isConnected) root.textContent = "Saved refuelling economics are unavailable.";
    }
  }

  return { open, finances };
}
