export function scenarioWorkspace({ api, esc, section, dataTable, money, dateTime, quebecInput, runs, vehicles, shipments, openRun }) {
  let library = [], selected = null, peer = null, baseline = null, baselineRequest = null;
  let pendingSource = null, status = "", setup = { kind: "trip", shipment: "", run: "", row: "" }, tripRows = [];
  const rates = [
    ["Shipment revenue (CAD)", "revenue_cad"], ["Diesel (CAD/L)", "diesel_cad_per_l"],
    ["Fuel consumption (L/100 km)", "liters_per_100km"], ["Labour (CAD/h)", "labor_cad_per_hour"],
    ["Non-fuel costs (CAD/km)", "nonfuel_cad_per_km"], ["Fixed expenses (CAD)", "fixed_trip_cad"]
  ];
  const metrics = [
    ["Estimated profit", "profit_cad", "money"], ["Profit margin", "margin_pct", "percent"],
    ["Total operating cost", "total_cost_cad", "money"], ["Operating cost excluding fuel", "operating_excluding_fuel_cad", "money"],
    ["Driving time", "drive_minutes", "minutes"], ["Elapsed time incl. pre-trip stop", "elapsed_minutes", "minutes"],
    ["Fuel required", "fuel_l", "litres"], ["Weather-flagged distance", "weather_flagged_km", "km"]
  ];
  const write = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const input = (label, key, value, type = "text", attributes = "") =>
    `<label>${label}<input name="${key}" value="${esc(value ?? "")}" type="${type}" ${attributes}></label>`;
  const fmtTime = value => value ? quebecInput(value) : "";
  const options = (items, value) => items.map(([key, label]) =>
    `<option value="${esc(key)}" ${String(key) === String(value) ? "selected" : ""}>${esc(label)}</option>`).join("");
  const number = (form, key) => form.get(key) === "" || form.get(key) == null ? null : Number(form.get(key));
  const fmt = (value, units, difference = false) => {
    if (value == null) return "Unknown";
    const sign = difference && value > 0 ? "+" : "";
    if (units === "money") return sign + money(value);
    const unit = { percent: difference ? " pp" : "%", minutes: " min", litres: " L", km: " km" }[units];
    return `${sign}${value}${unit}`;
  };
  const formatBasis = value => (value ?? "unknown").replaceAll("_", " ");
  const baselineLabel = evidence => evidence ? `${evidence.label} · captured ${dateTime(evidence.captured_utc)}` : "";
  const root = () => document.getElementById("scenario-workspace");

  async function open(source) {
    if (source) pendingSource = source;
    if (!root()) return;
    const request = pendingSource;
    pendingSource = null;
    render();
    try {
      library = await api("/api/simulations");
      if (request) {
        setup = { kind: request.shipment_id ? "shipment" : "trip", shipment: request.shipment_id ?? "",
          run: request.shipment_id ? "" : request.run_id ?? "", row: "" };
        tripRows = [];
        selected = null;
        peer = null;
        baseline = null;
        baselineRequest = null;
        await preview(request);
      }
    } catch (error) {
      status = error.message;
    }
    render();
  }

  async function preview(request) {
    baseline = await api("/api/simulations/baseline", write("POST", request));
    baselineRequest = baseline.shipment_id ? { ...request, expected_shipment_version: baseline.shipment_version,
      expected_shipment_run: baseline.shipment_run_id } : request;
    status = "";
  }

  function libraryPanel() {
    const items = library.map(item => [item.id, `${item.name} · ${item.baseline_label}`]);
    return section("Scenario library", "Saved scenarios are separate from operational records",
      `<div class="fields">
        <label>Saved scenario<select id="scenario-selected">${options([["", "Choose saved scenario"], ...items], selected?.id ?? "")}</select></label>
        <label>Compare with<select id="scenario-peer">${options([["", "Baseline only"], ...items.filter(item =>
          item[0] !== selected?.id)], peer?.id ?? "")}</select></label>
      </div><div class="shipment-actions">
      <button type="button" class="button quiet" id="scenario-new">New scenario</button>
      ${selected ? '<button type="button" class="button quiet" id="scenario-copy">Duplicate scenario</button>' : ""}</div>`);
  }

  function selector() {
    const companyShipments = shipments().map(item => [item.id, `${item.reference} · ${item.status}`]);
    const history = runs().filter(run => run.comparisons).map(run => [run.id, `${dateTime(run.started_utc)} · ${run.comparisons} comparisons`]);
    const tripPick = setup.kind === "shipment" ? "Supplementary route evidence (optional)" : "Saved trip run";
    return section("Choose a baseline", "Start from a saved trip or from a shipment's recorded schedule and rates",
      `<div class="fields">
        <label>Baseline type<select id="scenario-kind">${options([["trip", "Saved trip"], ["shipment", "Shipment"]], setup.kind)}</select></label>
        ${setup.kind === "shipment" ? `<label>Shipment<select id="scenario-shipment">${options(
          [["", "Choose shipment"], ...companyShipments], setup.shipment)}</select></label>` : ""}
        <label>${tripPick}<select id="scenario-run">${options([["", "Choose run"], ...history], setup.run)}</select></label>
        ${setup.kind === "trip" && setup.run ? `<label>Route and departure<select id="scenario-row">${options(
          [["", "Representative saved comparison"], ...tripRows.map((row, index) =>
            [index, `Route ${row.route} · ${dateTime(row.departure_local)}`])], setup.row)}</select></label>` : ""}
      </div><p>Supplementary route evidence for a shipment must match both saved stops.</p>
      <button type="button" class="button primary" id="scenario-preview">Use baseline</button>`);
  }

  function editor() {
    const base = selected?.baseline ?? baseline;
    if (!base) return selector();
    const defaults = selected?.overrides ?? {};
    const units = vehicles().map(vehicle => [vehicle.id, `${vehicle.unit}${vehicle.archived ? " · archived" : ""}`]);
    const oldVehicle = selected?.vehicle_override;
    if (oldVehicle && !units.some(item => item[0] === oldVehicle.id)) units.push([oldVehicle.id, `${oldVehicle.unit} · saved snapshot`]);
    const baselineRoute = base.base?.route;
    const routeOptions = base.route_options.map(route => [route.id, `Route ${route.id} · ${(route.distance_m / 1000).toFixed(2)} km`]);
    const savedTimes = [...new Set(base.forecasts.map(item => item.departure_local))];
    const num = (label, key, current) => input(label, key, defaults[key], "number",
      `step="any" min="0" ${current != null ? `placeholder="${esc(current)}"` : ""}`);
    return section(selected ? "Edit assumptions" : "Create a hypothetical scenario", esc(baselineLabel(base)),
      `<p>Blank overrides retain the captured inputs. Selecting a different vehicle uses its saved company rates where available.</p>
       <form id="scenario-form">
       <div class="fields">
        ${input("Scenario name", "name", selected?.name, "text", "maxlength=100 required")}
        <label>Route<select name="route">${options([["", baselineRoute ? `Baseline route ${baselineRoute}` : "No route"],
          ...routeOptions], defaults.route ?? "")}</select></label>
        <label>Vehicle<select name="vehicle_id">${options([["", base.vehicle ? `Baseline vehicle ${base.vehicle.unit}` : "No fleet assignment"],
          ...units], oldVehicle?.id ?? "")}</select></label>
        ${input("Departure override (Québec)", "departure_local", fmtTime(defaults.departure_local), "datetime-local")}
        ${savedTimes.length ? `<label>Use a tested departure<select id="scenario-tested"><option value="">Choose saved forecast time</option>
          ${options(savedTimes.map(time => [time, dateTime(time)]), "")}</select></label>` : ""}
        ${input("Delivery window opens (Québec)", "delivery_start", fmtTime(defaults.delivery_start), "datetime-local")}
        ${input("Delivery window closes (Québec)", "delivery_end", fmtTime(defaults.delivery_end), "datetime-local")}
        ${rates.map(([label, key]) => num(label, key, base.rates[key])).join("")}
        ${num("Cargo weight (kg)", "cargo_kg", base.cargo_kg)}
        ${num("Hypothetical payload capacity (kg)", "max_payload_kg", base.vehicle?.max_payload_kg)}
        <label>Weather evidence<select name="weather_mode">${options([["forecast", "Match saved forecast"],
          ["hypothetical", "Hypothetical condition"]], defaults.weather_mode ?? "forecast")}</select></label>
        ${input("Hypothetical weather condition", "condition", defaults.condition, "text",
          'maxlength="120" placeholder="For example, heavy snow"')}
       </div>
       ${base.delivery_start && base.delivery_end ? `<p>Saved delivery window · ${esc(dateTime(base.delivery_start))}–${esc(dateTime(base.delivery_end))}</p>` : ""}
       <div class="shipment-actions">
        <button class="button primary">Save and compare</button>
        ${!selected ? '<button type="button" id="scenario-change-base" class="button quiet">Change baseline</button>' : ""}
        ${base.run_id ? '<button type="button" id="scenario-open-trip" class="button quiet">Open source trip</button>' : ""}
       </div></form>`);
  }

  function comparisons() {
    if (!selected) return "";
    const result = selected.result;
    const extra = peer?.result;
    const table = dataTable(["Metric", "Baseline", selected.name, "Change vs baseline",
      ...(peer ? [peer.name, "Change vs its baseline"] : [])],
      metrics.map(([label, key, units]) => [label, fmt(result.baseline[key], units),
        fmt(result.metrics[key], units), fmt(result.delta[key], units, true),
        ...(extra ? [fmt(extra.metrics[key], units), fmt(extra.delta[key], units, true)] : [])]));
    const check = [
      `Delivery · ${formatBasis(result.delivery_status)}`,
      `Road evidence · ${formatBasis(result.road_status)}`,
      `Weather · ${result.weather.kind}${result.weather.condition ? ` · ${result.weather.condition}` : ""}`,
      `Diesel basis · ${formatBasis(result.diesel_basis)}`,
      `Arrival · ${result.arrival_local ? dateTime(result.arrival_local) : "Unknown"}`
    ];
    const breakEven = result.break_even;
    return section("Scenario comparison", "Estimated differences and evidence quality",
      `${peer ? `<p>Second baseline · ${esc(baselineLabel(peer.baseline))}. Each change uses its own baseline.</p>` : ""}
       ${table}<p>${check.map(esc).join(" · ")}</p>
       ${extra ? `<p>${esc(peer.name)} · weather ${esc(extra.weather.kind)} · delivery ${esc(formatBasis(extra.delivery_status))}
         · road evidence ${esc(formatBasis(extra.road_status))}.</p>` : ""}
       <p>Weather difference · ${esc(result.weather_delta_basis)}.
       ${result.weather.coverage_pct != null ? ` · ${esc(result.weather.coverage_pct)}% classified coverage` : ""}
       ${result.weather.kind === "hypothetical" ? ` · ${esc(result.weather.severity)} severity` : ""}
       ${result.weather.hazards?.length ? ` · ${esc(result.weather.hazards.join(", "))}` : ""}</p>
       <details><summary>Effective financial inputs and their sources</summary>
        ${dataTable(["Input", "Value", "Source"], rates.map(([label, key]) =>
          [label, result.rates[key] ?? "Unknown", result.rate_provenance[key]]))}
        ${result.diesel_source ? `<p>Diesel source · ${esc(result.diesel_source)}</p>` : ""}
       </details>
       <ul>${[...result.vehicle_checks, ...result.gaps].map(note => `<li>${esc(note)}</li>`).join("")}</ul>`) +
      section("Profit sensitivity", "Change one input by ±10% while holding the others fixed",
        result.sensitivity.length ? dataTable(["Input", "Profit at −10%", "Profit at +10%", "Profit swing"],
          result.sensitivity.map(item => [item.label, money(item.profit_minus_10_cad),
            money(item.profit_plus_10_cad), money(item.profit_swing_cad)]))
          : "<p>Complete cost inputs and route evidence are required for this calculation.</p>") +
      section("Break-even", "Thresholds for zero estimated trip contribution",
        dataTable(["Threshold", "Amount"], [
          ["Required shipment revenue", money(breakEven.revenue_cad)],
          ["Maximum diesel price", breakEven.diesel_cad_per_l == null ? "Unavailable" : `${breakEven.diesel_cad_per_l} CAD/L`],
          ["Maximum fuel consumption", breakEven.consumption_l_100km == null ? "Unavailable" : `${breakEven.consumption_l_100km} L/100 km`]
        ]) + (breakEven.nonfuel_exceeds_revenue ? "<p>Non-fuel costs already exceed revenue.</p>" : ""));
  }

  function render() {
    const node = root();
    if (!node) return;
    node.innerHTML = `<p id="scenario-status" role="status">${esc(status)}</p>${libraryPanel()}${editor()}${comparisons()}`;
    const bind = (id, event, handler) => node.querySelector(`#${id}`)?.addEventListener(event, handler);
    bind("scenario-selected", "change", event => perform(async () => {
      selected = event.target.value ? await api(`/api/simulations/${event.target.value}`) : null;
      baseline = null; baselineRequest = null;
      if (selected?.id === peer?.id) peer = null;
    }));
    bind("scenario-peer", "change", event => perform(async () => {
      peer = event.target.value ? await api(`/api/simulations/${event.target.value}`) : null;
    }));
    bind("scenario-new", "click", () => {
      selected = null; peer = null; baseline = null; baselineRequest = null; status = "";
      render();
    });
    bind("scenario-copy", "click", () => perform(async () => {
      selected = await api(`/api/simulations/${selected.id}/duplicate`, write("POST", {}));
      library = await api("/api/simulations");
      status = "Independent copy saved.";
    }));
    bind("scenario-kind", "change", event => { setup = { kind: event.target.value, shipment: "", run: "", row: "" }; render(); });
    bind("scenario-shipment", "change", event => { setup.shipment = event.target.value; });
    bind("scenario-run", "change", event => perform(async () => {
      setup.run = event.target.value; setup.row = "";
      tripRows = setup.run && setup.kind === "trip" ? (await api(`/api/runs/${setup.run}`)).comparisons : [];
    }));
    bind("scenario-row", "change", event => { setup.row = event.target.value; });
    bind("scenario-tested", "change", event => {
      if (event.target.value) node.querySelector('[name="departure_local"]').value = fmtTime(event.target.value);
    });
    bind("scenario-preview", "click", () => perform(async () => {
      const request = setup.kind === "trip" ? { run_id: setup.run } : { shipment_id: setup.shipment, run_id: setup.run || null };
      if (setup.kind === "shipment" && !setup.shipment) throw new Error("Choose a shipment.");
      const row = setup.row === "" ? null : tripRows[Number(setup.row)];
      if (setup.kind === "trip" && row) Object.assign(request, { route: row.route, departure: row.departure_local });
      await preview(request);
    }));
    bind("scenario-open-trip", "click", () => perform(async () => {
      const base = selected?.baseline ?? baseline;
      await openRun(base.run_id, base.base);
    }));
    bind("scenario-change-base", "click", () => { baseline = null; baselineRequest = null; render(); });
    bind("scenario-form", "submit", event => {
      event.preventDefault();
      const form = new FormData(event.target);
      void perform(async () => {
        const values = Object.fromEntries([...rates.map(item => item[1]), "cargo_kg", "max_payload_kg", "route"]
          .map(key => [key, number(form, key)]));
        for (const key of ["name", "vehicle_id", "departure_local", "delivery_start", "delivery_end", "weather_mode", "condition"])
          values[key] = form.get(key) || null;
        const preset = node.querySelector("#scenario-tested")?.value;
        if (preset && fmtTime(preset) === values.departure_local) values.departure_local = preset;
        if (selected) {
          // Keep an exact saved timestamp when the minute-resolution editor has not changed it.
          if (!preset && fmtTime(selected.overrides.departure_local) === values.departure_local)
            values.departure_local = selected.overrides.departure_local;
          values.version = selected.version;
          selected = await api(`/api/simulations/${selected.id}`, write("PUT", values));
        } else {
          values.baseline = baselineRequest;
          selected = await api("/api/simulations", write("POST", values));
        }
        library = await api("/api/simulations");
        status = "Simulation saved.";
      });
    });
  }

  let busy = false;
  async function perform(operation) {
    if (busy) return;
    busy = true;
    status = "";
    try {
      await operation();
      render();
    } catch (error) {
      status = error.message;
      const message = root()?.querySelector("#scenario-status");
      if (message) message.textContent = status;
    } finally {
      busy = false;
    }
  }

  return { open };
}
