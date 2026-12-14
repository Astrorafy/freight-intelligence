const statuses = ["Draft", "Planned", "In Transit", "Delivered", "Cancelled"];
const allowed = { Draft: ["Draft", "Planned"], Planned: ["Draft", "Planned", "In Transit"], "In Transit": ["In Transit", "Delivered"] };
const quebec = new Intl.DateTimeFormat("sv-SE", { timeZone: "America/Toronto", dateStyle: "short", timeStyle: "short" });
export const quebecInput = value => quebec.format(new Date(value)).replace(" ", "T");
const dayKey = value => quebecInput(value).slice(0, 10);
const terminal = item => ["Delivered", "Cancelled"].includes(item.status);
const upcoming = item => !terminal(item) && Date.parse(item.deadline) >= Date.now();
const sortDay = value => new Date(value + "T12:00:00Z");

export function shipmentWorkspace(ui) {
  const { api, esc, tag, date, clock, money, section, input, numeric, fieldset, notice } = ui;
  const root = document.getElementById("shipments");
  const dialog = document.getElementById("shipment-editor");
  const form = document.getElementById("shipment-form");
  const error = document.getElementById("shipment-error");
  let records = [], selected = null, failed = false, mode = "table", query = "", filter = "", scope = "upcoming", editing = null;
  let month = dayKey(Date.now()).slice(0, 7);

  function weather(item) {
    const sample = item.analysis?.scenario;
    if (!sample) return "No trip forecast";
    if (Date.parse(sample.departure_local) <= Date.now()) return "Historical trip forecast";
    if (stale(item)) return "Forecast refresh needed";
    if (sample.weather_flagged_km == null) return "Hazard exposure unknown";
    if (!sample.weather_fresh_until) return "Saved forecast freshness unknown";
    const tier = sample.weather_tier === "hourly" ? "hourly" : "extended guidance";
    return `${tier} · ${sample.weather_flagged_km} km flagged · ${sample.weather_coverage_pct ?? "Unknown"}% core coverage`;
  }

  function road(item) {
    const sample = item.analysis?.scenario;
    if (sample?.road_status === "excluded") return tag("Route excluded", "danger");
    if (item.analysis?.verified) return tag("Passed pilot checks", "good");
    return tag(item.analysis ? "No verified option" : "Unverified", "warn");
  }

  function stale(item) {
    const sample = item.analysis?.scenario;
    return Date.parse(sample?.departure_local) > Date.now() && Date.parse(sample?.weather_fresh_until) <= Date.now();
  }

  function filters() {
    const needle = query.trim().toLocaleLowerCase();
    return records.filter(item => (scope === "all" || upcoming(item) === (scope === "upcoming"))
      && (!filter || item.status === filter) && [
      item.reference, item.customer, item.pickup_label, item.delivery_label, item.status, dayKey(item.pickup_at)
    ].some(value => value.toLocaleLowerCase().includes(needle)));
  }

  function pick(id) {
    selected = id;
    renderDetails();
    root.querySelectorAll("[data-pick]").forEach(btn => btn.setAttribute("aria-pressed", String(btn.dataset.pick === id)));
  }

  async function refresh() {
    try {
      records = await api("/api/shipments");
      failed = false;
    } catch {
      failed = true;
    }
  }

  function statusTag(status) {
    return tag(status, status === "Delivered" ? "good" : status === "Cancelled" ? "danger" : "neutral");
  }

  function table(items) {
    if (!items.length) return '<p class="empty">No shipments match this view.</p>';
    return `<div class="table-wrap" role="region" aria-label="Shipment schedule table" tabindex="0"><table><thead><tr>
      <th scope="col">Shipment / customer</th><th scope="col">Pickup / deadline</th><th scope="col">Manual status</th>
      <th scope="col">Vehicle</th><th scope="col">Forecast</th><th scope="col">Est. profit</th><th scope="col">Road verification</th>
      </tr></thead><tbody>${items.map(item => `<tr>
        <td><button type="button" class="row-button" data-pick="${item.id}" aria-pressed="${selected === item.id}">${esc(item.reference)}</button><span class="shipment-secondary">${esc(item.customer)}</span></td>
        <td>${date(item.pickup_at)} · ${clock(item.pickup_at)}<span class="shipment-secondary">Due ${date(item.deadline)} · ${clock(item.deadline)}</span></td>
        <td>${statusTag(item.status)}</td><td>${esc(item.vehicle?.unit ?? "Unassigned")}</td>
        <td>${esc(weather(item))}${stale(item) ? '<span class="shipment-secondary">Forecast refresh needed</span>' : ""}</td>
        <td>${money(item.analysis?.scenario?.profit_cad)}</td><td>${road(item)}</td></tr>`).join("")}</tbody></table></div>`;
  }

  function calendar(items) {
    const first = sortDay(month + "-01");
    const cursor = new Date(first);
    cursor.setUTCDate(first.getUTCDate() - first.getUTCDay());
    const days = Array.from({ length: 42 }, (_, index) => {
      const d = new Date(cursor);
      d.setUTCDate(cursor.getUTCDate() + index);
      return d;
    });
    const title = new Intl.DateTimeFormat("en-CA", { month: "long", year: "numeric", timeZone: "UTC" }).format(first);
    return `<div class="calendar-tools"><button class="button quiet small" data-month="-1">Previous</button>
      <strong>${title}</strong><button class="button quiet small" data-month="1">Next</button></div>
      <div class="calendar-scroll" role="region" aria-label="Shipment pickup calendar" tabindex="0"><div class="shipment-calendar">
      ${["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map(day => `<div class="calendar-weekday">${day}</div>`).join("")}
      ${days.map(day => {
        const key = day.toISOString().slice(0, 10);
        return `<div class="calendar-day ${key.startsWith(month) ? "" : "outside"}"><span>${day.getUTCDate()}</span>
          ${items.filter(item => dayKey(item.pickup_at) === key).map(item =>
            `<button type="button" data-pick="${item.id}" aria-pressed="${selected === item.id}" title="${esc(item.customer)}">${clock(item.pickup_at)} · ${esc(item.reference)}</button>`).join("")}</div>`;
      }).join("")}</div></div>`;
  }

  function renderResults() {
    const target = root.querySelector("#shipment-results");
    if (!target) return;
    target.innerHTML = failed ? '<p class="empty">Shipment storage could not be loaded. Reload the page to retry.</p>'
      : mode === "calendar" ? calendar(filters()) : table(filters());
    target.querySelectorAll("[data-pick]").forEach(btn => btn.onclick = () => pick(btn.dataset.pick));
    target.querySelectorAll("[data-month]").forEach(button => button.onclick = () => {
      const d = sortDay(month + "-01");
      d.setUTCMonth(d.getUTCMonth() + Number(button.dataset.month));
      month = d.toISOString().slice(0, 7);
      renderResults();
    });
  }

  function render() {
    root.innerHTML = `<div class="panel shipment-shell">
      <div class="panel-head"><div><h2>Shipment schedule</h2><p>Statuses are assigned by dispatch. GPS tracking is unavailable.</p></div>
        <div class="shipment-actions">${["table","calendar"].map(view => `<button class="button quiet small" aria-pressed="${mode === view}" data-view="${view}">${view === "table" ? "Table" : "Calendar"}</button>`).join("")}</div></div>
      <div class="shipment-filters"><label>Search shipments<input type="search" id="shipment-search" value="${esc(query)}" placeholder="Reference, customer, location or date"></label>
      <label>Schedule<select id="shipment-scope">${[["upcoming", "Upcoming"], ["all", "All shipments"], ["past", "Past or closed"]]
        .map(([value, label]) => `<option value="${value}" ${value === scope ? "selected" : ""}>${label}</option>`).join("")}</select></label>
      <label>Status<select id="shipment-filter"><option value="">All statuses</option>${statuses.map(status => `<option ${filter === status ? "selected" : ""}>${status}</option>`).join("")}</select></label></div>
      <div id="shipment-results"></div></div><div id="shipment-details"></div>`;
    root.querySelector("#shipment-search").oninput = event => { query = event.target.value; renderResults(); };
    root.querySelector("#shipment-filter").onchange = event => { filter = event.target.value; renderResults(); };
    root.querySelector("#shipment-scope").onchange = event => { scope = event.target.value; renderResults(); };
    root.querySelectorAll("[data-view]").forEach(button => button.onclick = () => { mode = button.dataset.view; render(); });
    renderResults();
    renderDetails();
  }

  function renderDetails() {
    const item = records.find(record => record.id === selected);
    const target = root.querySelector("#shipment-details");
    if (!target) return;
    if (!item) { target.innerHTML = ""; return; }
    const scenario = item.analysis?.scenario;
    const canPlan = ["Draft", "Planned"].includes(item.status) && Date.parse(item.deadline) > Date.now();
    const canAssign = ["Draft", "Planned"].includes(item.status);
    target.innerHTML = section(esc(item.reference), esc(item.customer), `
      <div class="shipment-details-grid"><div><strong>Pickup</strong><p>${esc(item.pickup_label)} · ${date(item.pickup_at)} ${clock(item.pickup_at)}</p>
      <strong>Delivery</strong><p>${esc(item.delivery_label)} · due ${date(item.deadline)} ${clock(item.deadline)}</p></div>
      <div><strong>Cargo and revenue</strong><p>${esc(item.cargo_kg)} kg · ${money(item.revenue_cad)} CAD</p>
      <strong>Customer contact</strong><p>${esc(item.customer_email || "No email recorded")}</p></div>
      <div><strong>Analysis</strong><p>${road(item)} · ${esc(weather(item))}</p>
      <p>Est. cost ${money(scenario?.total_cost_cad)} · Est. profit ${money(scenario?.profit_cad)}</p>
      <p>${scenario ? `Route ${scenario.route} · ${date(scenario.departure_local)} ${clock(scenario.departure_local)}` : "No comparison scenario available."}${stale(item) ? " · Forecast refresh needed" : ""}</p></div></div>
      <div class="shipment-assignment"><p><strong>Assigned vehicle</strong> · ${esc(item.vehicle?.unit ?? "Unassigned")}</p>
      ${item.vehicle_suitability ? `<p>Weather suitability · ${esc(item.vehicle_suitability.status)}. ${esc(item.vehicle_suitability.reason)}</p>` : ""}
      ${canAssign ? `<div class="shipment-actions"><select id="shipment-vehicle" aria-label="Vehicle to assign">
        <option value="">Unassigned</option>${ui.vehicles().filter(v => !v.archived && (v.availability === "Available" || v.id === item.vehicle_id))
          .map(v => `<option value="${v.id}" ${v.id === item.vehicle_id ? "selected" : ""}>${esc(v.unit)} · ${esc(v.manufacturer)} ${esc(v.model)}</option>`).join("")}
      </select><button class="button quiet" data-action="assign">Save assignment</button></div>` : ""}</div>
      <div class="shipment-actions">
       ${canPlan ? '<button class="button primary" data-action="plan">Analyze in Trip Planner</button>' : ""}
       ${item.analysis ? '<button class="button quiet" data-action="run">Open saved analysis</button><button class="button quiet" data-action="weather">Weather timeline</button>' : ""}
       <button class="button quiet" data-action="simulate">Simulate shipment</button>
       ${item.analysis || item.vehicle_id ? '<button class="button quiet" data-action="fuel">Fuel planning</button>' : ""}
       ${terminal(item) ? "" : '<button class="button quiet" data-action="edit">Edit</button>'}
       <button class="button quiet" data-action="duplicate">Duplicate</button>
       ${terminal(item) ? "" : '<button class="button quiet" data-action="cancel">Cancel shipment</button>'}
      </div><p class="shipment-secondary" id="shipment-action-status" role="status"></p>`);
    target.querySelectorAll("[data-action]").forEach(button => button.onclick = () => action(button, item));
  }

  async function action(button, item) {
    const kind = button.dataset.action;
    if (kind === "simulate") { ui.simulate(item); return; }
    if (kind === "plan") { ui.openPlan(item); return; }
    if (kind === "edit") { edit(item); return; }
    if (kind === "cancel" && !window.confirm(`Cancel shipment ${item.reference}?`)) return;
    button.disabled = true;
    try {
      if (kind === "fuel") {
        if (item.analysis?.scenario) await ui.openRun(item.analysis.run_id, "fuel", item.analysis.scenario);
        else if (item.vehicle_id) ui.openFuel(item.vehicle_id);
        return;
      }
      if (kind === "run" || kind === "weather") {
        await ui.openRun(item.analysis.run_id, kind === "weather" ? "weather" : "planner", item.analysis.scenario);
        return;
      }
      const record = kind === "assign"
        ? await api(`/api/shipments/${item.id}/vehicle`, write("PUT", {
          version: item.version, vehicle_id: root.querySelector("#shipment-vehicle").value || null
        }))
        : await api(`/api/shipments/${item.id}/${kind}`, write("POST", { version: item.version }));
      selected = record.id;
      query = ""; filter = "";
      if (!upcoming(record)) scope = "all";
      await refresh();
      await ui.refreshFleet();
      render();
    } catch (err) {
      root.querySelector("#shipment-action-status").textContent = err.message;
    } finally {
      button.disabled = false;
    }
  }

  function stopForm(side, item, defaults) {
    const stop = item?.[side] ?? defaults[side];
    const evidence = stop.evidence ?? {};
    return fieldset(side === "pickup" ? "Pickup" : "Delivery",
      input("Location or address", `${side}_label`, item?.[`${side}_label`], "text", "required maxlength=160")
      + input(side === "pickup" ? "Pickup time (Québec)" : "Delivery deadline (Québec)", side === "pickup" ? "pickup_at" : "deadline",
        item ? quebecInput(item[side === "pickup" ? "pickup_at" : "deadline"]) : defaults.delivery_window[side === "pickup" ? 0 : 1],
        "datetime-local", "required")
      + numeric("Longitude", `${side}_lon`, stop.coordinates[0], "step=any required")
      + numeric("Latitude", `${side}_lat`, stop.coordinates[1], "step=any required")
      + `<label class="wide">Access<select name="${side}_access"><option value="through">Through traffic</option>
        <option value="local_service" ${stop.access === "local_service" ? "selected" : ""}>Local service with evidence</option></select></label>
        <div class="wide fields" id="ship-${side}-evidence" ${stop.access === "local_service" ? "" : "hidden"}>
        ${input("Official HTTPS rule", `${side}_source`, evidence.official_source, "url")}
        ${input("Regulation", `${side}_regulation`, evidence.regulation, "text")}
        ${input("Access basis", `${side}_basis`, evidence.basis, "text")}
        ${input("MTMD segment IDs (comma separated)", `${side}_ids`, evidence.segment_ids?.join(", "), "text")}</div>`);
  }

  function edit(item = null) {
    const defaults = ui.defaults();
    if (!defaults) return;
    editing = item;
    document.getElementById("shipment-title").textContent = item ? "Edit shipment" : "New shipment";
    const choices = item ? allowed[item.status] : ["Draft", "Planned"];
    document.getElementById("shipment-fields").innerHTML = fieldset("Shipment",
      input("Reference", "reference", item?.reference, "text", "required maxlength=80")
      + input("Customer", "customer", item?.customer, "text", "required maxlength=160")
      + input("Customer email", "customer_email", item?.customer_email, "email", "maxlength=254")
      + `<label>Manual status<select name="status">${choices.map(s => `<option ${item?.status === s ? "selected" : ""}>${s}</option>`).join("")}</select></label>`
      + numeric("Cargo weight (kg)", "cargo_kg", item?.cargo_kg, "step=any min=.01 required")
      + numeric("Shipment revenue (CAD)", "revenue_cad", item?.revenue_cad))
      + stopForm("pickup", item, defaults) + stopForm("delivery", item, defaults);
    for (const side of ["pickup", "delivery"]) {
      const access = form.elements.namedItem(`${side}_access`);
      access.onchange = () => { document.getElementById(`ship-${side}-evidence`).hidden = access.value !== "local_service"; };
    }
    error.textContent = "";
    dialog.showModal();
  }

  const write = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  form.onsubmit = async event => {
    event.preventDefault();
    const button = form.querySelector('[type="submit"]');
    const values = Object.fromEntries(new FormData(form));
    const payload = Object.fromEntries(["reference", "customer", "customer_email", "status", "pickup_label",
      "delivery_label", "pickup_at", "deadline"].map(k => [k, values[k]]));
    for (const key of ["cargo_kg", "revenue_cad"]) payload[key] = Number(values[key]);
    for (const side of ["pickup", "delivery"]) {
      const access = values[`${side}_access`];
      payload[side] = { coordinates: [Number(values[`${side}_lon`]), Number(values[`${side}_lat`])], access };
      if (access === "local_service") payload[side].evidence = {
        official_source: values[`${side}_source`], regulation: values[`${side}_regulation`], basis: values[`${side}_basis`],
        segment_ids: values[`${side}_ids`].split(",").map(s => s.trim()).filter(Boolean)
      };
    }
    if (editing) payload.version = editing.version;
    button.disabled = true;
    try {
      const item = await api(editing ? `/api/shipments/${editing.id}` : "/api/shipments",
        write(editing ? "PUT" : "POST", payload));
      selected = item.id;
      query = ""; filter = "";
      if (!upcoming(item)) scope = "all";
      month = dayKey(item.pickup_at).slice(0, 7);
      await refresh();
      await ui.refreshFleet();
      dialog.close();
      render();
    } catch (err) {
      error.textContent = err.message;
    } finally {
      button.disabled = false;
    }
  };

  function overview() {
    const active = records.filter(item => !terminal(item));
    const scheduled = active.filter(upcoming).slice(0, 5);
    return section("Upcoming shipments", "Active shipments ordered by pickup, in Québec time",
      failed ? "<p>Shipment storage is unavailable.</p>" : (scheduled.length ? scheduled.map(item =>
        `<button class="history-row" data-overview-shipment="${item.id}"><span>${esc(item.reference)} · ${esc(item.customer)}
        <small>${date(item.pickup_at)} · ${clock(item.pickup_at)}</small></span>${statusTag(item.status)}</button>`).join("")
        : '<p>No upcoming shipments. <a class="button quiet small" href="#shipments">Open Shipments</a></p>'));
  }

  function open(id) {
    selected = id;
    query = ""; filter = "";
    scope = "all";
    location.hash = "shipments";
    render();
  }

  function bindOverview() {
    document.querySelectorAll("[data-overview-shipment]").forEach(button => button.onclick = () =>
      open(button.dataset.overviewShipment));
  }

  return { render, refresh, overview, bindOverview, edit, open, list: () => records };
}
