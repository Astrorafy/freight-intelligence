import { quebecInput } from "./shipments.js";

const identity = [["Unit identifier", "unit"], ["Plate", "plate"], ["Manufacturer", "manufacturer"],
  ["Model", "model"], ["Vehicle type", "vehicle_type"]];
const specs = [["Length (m)", "length_m", 21], ["Width (m)", "width_m", 2.6],
  ["Height (m)", "height_m", 4.1], ["Tare (kg)", "tare_kg", 15000], ["Maximum gross (kg)", "max_gross_kg", 40000],
  ["Maximum payload (kg)", "max_payload_kg", 25000], ["Maximum axle load (t)", "max_axle_load_t", 9],
  ["Tank (L)", "tank_l", 400], ["Fuel consumption (L/100 km)", "liters_per_100km", 35]];
const rates = [["Labor (CAD/h)", "labor_cad_per_hour", 38], ["Operating costs excluding fuel and maintenance (CAD/km)", "nonfuel_cad_per_km", .55],
  ["Maintenance allocation (CAD/km)", "maintenance_cad_per_km", .12], ["Fixed cost per trip (CAD)", "fixed_trip_cad", 45]];
const choices = [["Fuel type", "fuel_type", ["Diesel", "Gasoline", "Other"]],
  ["Manual availability", "availability", ["Available", "Unavailable"]],
  ["Winter equipment", "winter_equipment", ["Unknown", "Confirmed", "Not equipped"]]];

export function fleetWorkspace(ui) {
  const { api, esc, tag, date, clock, money, section, input, numeric, fieldset, dataTable } = ui;
  const root = document.getElementById("fleet");
  const dialog = document.getElementById("fleet-editor");
  const form = document.getElementById("fleet-form");
  const error = document.getElementById("fleet-error");
  let vehicles = [], selected = null, editing = null, operation = "vehicle", failed = false;
  const write = (method, data) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  const when = value => `${date(value)} · ${clock(value)}`;
  const select = (label, name, values, current) => `<label>${label}<select name="${name}">${values.map(v =>
    `<option ${v === current ? "selected" : ""}>${v}</option>`).join("")}</select></label>`;
  const list = () => vehicles;

  async function refresh() {
    try {
      vehicles = await api("/api/fleet");
      failed = false;
    } catch {
      failed = true;
    }
  }

  function status(v) {
    return tag(v.current_availability, v.current_availability === "Available" ? "good" : "neutral");
  }

  function render() {
    root.innerHTML = `<section class="panel shipment-shell"><header class="panel-head"><div><h2>Vehicle registry</h2>
      <p>Manual specifications, availability and observations</p></div></header>
      ${failed ? '<p class="empty">Fleet records could not be loaded.</p>' : vehicles.length ? `
      <div class="table-wrap" role="region" aria-label="Vehicle registry table" tabindex="0"><table><thead><tr><th>Unit</th><th>Vehicle</th><th>Availability</th><th>Odometer</th>
      <th>Reserved next 7 days</th><th>Est. shipment profit</th></tr></thead><tbody>
      ${vehicles.map(v => `<tr><td><button class="row-button" data-unit="${v.id}" aria-pressed="${v.id === selected}">${esc(v.unit)}</button></td>
      <td>${esc(v.year)} ${esc(v.manufacturer)} ${esc(v.model)}</td><td>${status(v)}</td>
      <td>${v.odometer.length ? `${esc(v.odometer[0].km)} km<span class="shipment-secondary">${esc(v.odometer[0].source)}</span>` : "Unknown"}</td>
      <td>${v.metrics.scheduled_hours} h · ${v.metrics.utilization_pct}%</td><td>${money(v.metrics.estimated_profit_cad)}</td></tr>`).join("")}
      </tbody></table></div>` : '<p class="empty">No vehicles yet. Add a vehicle to start assigning shipments.</p>'}</section><div id="fleet-details"></div>`;
    root.querySelectorAll("[data-unit]").forEach(button => button.onclick = () => {
      selected = button.dataset.unit;
      root.querySelectorAll("[data-unit]").forEach(btn => btn.setAttribute("aria-pressed", String(btn.dataset.unit === selected)));
      renderDetails();
    });
    renderDetails();
  }

  function renderDetails() {
    const v = vehicles.find(item => item.id === selected);
    const target = document.getElementById("fleet-details");
    if (!v) { target.innerHTML = ""; return; }
    target.innerHTML = `<div class="insight-stack">${section(esc(v.unit), `${esc(v.vehicle_type)} · ${v.axles} axles`, `
      <p>${status(v)} · Maximum payload ${v.max_payload_kg} kg · Maximum gross ${v.max_gross_kg} kg · ${v.max_axle_load_t} t max axle load</p>
      <p>Axle layout · ${esc(v.axle_layout || "Unknown")}</p>
      <p>${v.length_m} × ${v.width_m} × ${v.height_m} m · Tare ${v.tare_kg} kg · Plate ${esc(v.plate || "Unknown")}<br>
      ${esc(v.fuel_type)} · ${v.tank_l} L tank · ${v.liters_per_100km} L/100 km assumption · Winter equipment ${esc(v.winter_equipment)}<br>
      ${money(v.labor_cad_per_hour)}/h labor · ${money(v.nonfuel_cad_per_km)}/km operating · ${money(v.maintenance_cad_per_km)}/km maintenance allocation · ${money(v.fixed_trip_cad)} fixed</p>
      <p>${v.weight_notes ? `Manual weight notes for review · ${esc(v.weight_notes)}` : "No additional weight notes recorded."}</p>
      <div class="shipment-actions">${v.archived ? "" : `<button class="button quiet" data-action="edit">Edit</button>
      ${v.availability === "Available" && v.axles === 5 && v.fuel_type === "Diesel" ? '<button class="button primary" data-action="plan">Use in Trip Planner</button>' : ""}
      ${v.fuel_type === "Diesel" ? '<button class="button quiet" data-action="fuel">Fuel inputs</button>' : ""}
      <button class="button quiet" data-action="maintenance">Schedule maintenance</button><button class="button quiet" data-action="odometer">Log odometer</button>
      <button class="button quiet" data-action="archive">Archive</button>`}
      <button class="button quiet" data-action="duplicate">Duplicate</button></div><p id="fleet-action-status" role="status"></p>`)}
      ${section("Maintenance schedule", "Manually scheduled work and entered estimates", v.maintenance.length
        ? v.maintenance.map(m => `<div class="fleet-record"><span><strong>${esc(m.description)}</strong><br>${when(m.starts)}–${when(m.ends)} · Est. ${money(m.estimated_cad)} · ${["Scheduled", "Completed manually", "Cancelled"][m.completed]}</span>
          ${m.completed || v.archived ? "" : `<div class="shipment-actions"><button class="button quiet small" data-maintenance="${m.id}/complete">Mark complete</button>
          <button class="button quiet small" data-maintenance="${m.id}/cancel">Cancel schedule</button></div>`}</div>`).join("")
        : "<p>No maintenance recorded.</p>")}
      ${section("Odometer history", "Observed readings and manual estimates are recorded separately", dataTable(["Recorded", "Kilometres", "Source"],
        v.odometer.map(o => [when(o.recorded_at), o.km, o.source])))}
      ${section("Shipment assignments", "Weather suitability uses the associated plan. Dispatch status is manual.",
        dataTable(["Shipment", "Status", "Pickup", "Weather suitability"], v.assignments.map(a =>
          [a.reference, a.status, when(a.pickup_at), `${a.suitability.status} · ${a.suitability.reason}`])))}</div>`;
    target.querySelectorAll("[data-action]").forEach(btn => btn.onclick = () => action(btn, v));
    target.querySelectorAll("[data-maintenance]").forEach(btn => btn.onclick = () => action(btn, v));
  }

  async function sync() {
    await refresh();
    await ui.refreshShipments();
    render();
  }

  async function action(button, v) {
    const kind = button.dataset.action;
    if (kind === "fuel") { ui.openFuel(v); return; }
    if (kind === "plan") { ui.openPlan(v); return; }
    if (["edit", "maintenance", "odometer"].includes(kind)) { edit(v, kind === "edit" ? "vehicle" : kind); return; }
    if (kind === "archive" && !window.confirm(`Archive vehicle ${v.unit}?`)) return;
    button.disabled = true;
    try {
      const suffix = button.dataset.maintenance ? `maintenance/${button.dataset.maintenance}` : kind;
      const result = await api(`/api/fleet/${v.id}/${suffix}`, write("POST", { version: v.version }));
      selected = result.id ?? v.id;
      await sync();
    } catch (err) {
      document.getElementById("fleet-action-status").textContent = err.message;
    } finally { button.disabled = false; }
  }

  function edit(v = null, kind = "vehicle") {
    editing = v;
    operation = kind;
    const now = Date.now();
    document.getElementById("fleet-title").textContent = {
      vehicle: v ? "Edit vehicle" : "New vehicle", maintenance: "Schedule maintenance", odometer: "Log odometer"
    }[kind];
    let html = "";
    if (kind === "vehicle") {
      html = fieldset("Identification", identity.map(([label,key]) => input(label,key,v?.[key],"text",key === "plate" ? "maxlength=25" : "required maxlength=100")).join("")
        + numeric("Year","year",v?.year ?? new Date().getFullYear(),"required step=1 min=1900"))
        + fieldset("Truck specifications", specs.map(([label,key,value]) => numeric(label,key,v?.[key] ?? value,"required step=any min=.01")).join("")
          + numeric("Axles","axles",v?.axles ?? 5,"required step=1 min=2 max=12")
          + input("Axle layout","axle_layout",v?.axle_layout,"text","maxlength=120")
          + input("Additional weight restrictions","weight_notes",v?.weight_notes,"text","maxlength=500")
          + choices.map(([label,key,values]) => select(label,key,values,v?.[key])).join(""))
        + fieldset("Estimated operating costs", rates.map(([label,key,value]) => numeric(label,key,v?.[key] ?? value)).join(""));
    } else if (kind === "maintenance") {
      html = fieldset("Maintenance", input("Description","description","","text","required maxlength=250")
        + input("Starts (Québec)","starts",quebecInput(now+3600000),"datetime-local","required")
        + input("Ends (Québec)","ends",quebecInput(now+7200000),"datetime-local","required")
        + numeric("Estimated cost (CAD)","estimated_cad","","step=any min=0"));
    } else {
      html = fieldset("Odometer", input("Recorded at (Québec)","recorded_at",quebecInput(now),"datetime-local","required")
        + numeric("Kilometres","km","") + select("Source","source",["Observed reading","Manual estimate"]));
    }
    document.getElementById("fleet-fields").innerHTML = html;
    error.textContent = "";
    dialog.showModal();
  }

  form.onsubmit = async event => {
    event.preventDefault();
    const button = form.querySelector('[type="submit"]');
    const data = Object.fromEntries(new FormData(form));
    for (const element of form.querySelectorAll('input[type="number"]')) {
      data[element.name] = element.value === "" ? null : Number(element.value);
    }
    button.disabled = true;
    try {
      const endpoint = editing ? `/api/fleet/${editing.id}${operation === "vehicle" ? "" : "/" + operation}` : "/api/fleet";
      if (editing && operation === "vehicle") data.version = editing.version;
      const result = await api(endpoint, write(editing && operation === "vehicle" ? "PUT" : "POST", data));
      selected = result.id ?? editing?.id;
      await sync();
      dialog.close();
    } catch (err) {
      error.textContent = err.message;
    } finally { button.disabled = false; }
  };

  function analytics() {
    return section("Vehicle profitability and utilization", "Saved shipment estimates and reserved hours over the next seven days",
      dataTable(["Vehicle", "Reserved hours", "Scheduled utilization", "Estimated profit", "Costed shipments"],
        vehicles.map(v => [v.unit, `${v.metrics.scheduled_hours} h`, `${v.metrics.utilization_pct}%`,
          money(v.metrics.estimated_profit_cad), `${v.metrics.profit_coverage} of ${v.metrics.assigned_count}`])));
  }

  function overview() {
    const now = Date.now();
    const active = vehicles.filter(v => !v.archived);
    const maintenance = active.flatMap(v => v.maintenance.filter(m => !m.completed)
      .map(m => [v.unit, m.description, when(m.starts), Date.parse(m.ends) < now ? "Past due" : "Scheduled"]));
    return section("Fleet availability", "", `<p>${active.filter(v => v.current_availability === "Available").length} of ${active.length} active vehicles available now based on manual status and recorded schedules.</p>
      ${dataTable(["Vehicle", "Open maintenance", "Starts", "Status"], maintenance)}`);
  }
  function open(id) {
    selected = id;
    location.hash = "fleet";
    render();
  }

  return { list, refresh, render, edit, analytics, overview, open };
}
