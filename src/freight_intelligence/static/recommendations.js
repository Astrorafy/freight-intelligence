export function recommendationCenter({ api, esc, section, tag, localDateTime, openShipment, openVehicle, openRun }) {
  let view = "active", result = null, error = "", pending = null, actionError = "";

  const label = key => key.replaceAll("_", " ").replace("cad", "CAD").replace("pct", "%");
  const display = value => value == null ? "Unknown" : Array.isArray(value) ? value.join(", ") || "None recorded"
    : typeof value === "string" && /^\d{4}-\d{2}-\d{2}T/.test(value) ? localDateTime(value) : String(value);
  const actions = (item, key, text) => `<button class="button quiet small" data-action="${key}" data-item="${item.id}">${text}</button>`;
  const card = item => `<details class="recommendation-card" data-recommendation="${item.id}">
    <summary><span><strong>${esc(item.title)}</strong><small>${esc(item.reference)} · ${esc(item.quality)} evidence${item.state === "acknowledged" && view === "active" ? " · Acknowledged" : ""}</small></span>
    ${tag(view === "active" ? item.urgency : label(item.state), item.urgency === "Immediate" && view === "active" ? "danger" : "neutral")}</summary>
    <div class="recommendation-body">
      <p>${esc(item.why)}</p>
      <dl>${Object.entries(item.evidence).map(([key, value]) => `<div><dt>${esc(label(key))}</dt><dd>${esc(display(value))}</dd></div>`).join("")}</dl>
      <p><strong>Business impact</strong> · ${esc(item.business_impact)}</p>
      <p><strong>Uncertainty</strong> · ${esc(item.uncertainty)}</p>
      <p><small>${item.events.map(event => esc(`${localDateTime(event.at_utc)} · ${event.reason}`)).join(" · ")}</small></p>
      ${view === "history" && item.condition_active ? "<p>The underlying condition is still detected.</p>" : ""}
      <div class="shipment-actions">
        ${item.action.shipment_id ? actions(item, "shipment", "Open shipment") : ""}
        ${item.action.vehicle_id ? actions(item, "vehicle", "Open vehicle") : ""}
        ${item.action.run_id ? actions(item, "analysis", "Open trip analysis") : ""}
        ${view === "active" && item.state === "open" ? actions(item, "acknowledged", "Acknowledge") : ""}
        ${view === "active" ? actions(item, "dismissed", "Dismiss") + actions(item, "resolved", "Mark resolved") : ""}
      </div>
    </div>
  </details>`;

  function render() {
    const root = document.getElementById("recommendation-center");
    if (!root) return;
    const expanded = new Set([...root.querySelectorAll("details[open]")].map(node => node.dataset.recommendation));
    const items = result?.[view] ?? [];
    root.innerHTML = section("Recommendations", "Operational alerts and suggested actions ordered by urgency, impact and evidence",
      `<div class="shipment-actions">
        <button class="button quiet small" data-view="active" aria-pressed="${view === "active"}">Active ${result?.active.length ?? ""}</button>
        <button class="button quiet small" data-view="history" aria-pressed="${view === "history"}">History</button>
        <button class="button quiet small" data-refresh>Reassess</button>
       </div>
       <p role="status">${esc(actionError || error || (result ? `Assessed ${localDateTime(result.assessed_utc)} Québec time` : "Assessing shipments and fleet records…"))}</p>
       ${items.map(card).join("") || (result ? `<p>${view === "active" ? "No active recommendations." : "No recommendation history."}</p>` : "")}`);
    root.querySelectorAll("details").forEach(node => { node.open = expanded.has(node.dataset.recommendation); });
    root.querySelectorAll("[data-view]").forEach(button => button.onclick = () => {
      view = button.dataset.view;
      actionError = "";
      render();
    });
    root.querySelector("[data-refresh]").onclick = refresh;
    root.querySelectorAll("[data-action]").forEach(button => button.onclick = async () => {
      const item = items.find(row => row.id === Number(button.dataset.item));
      const action = button.dataset.action;
      const target = item.action;
      button.disabled = true;
      actionError = "";
      try {
        if (action === "shipment") await openShipment(target.shipment_id);
        else if (action === "vehicle") await openVehicle(target.vehicle_id);
        else if (action === "analysis") await openRun(target);
        else {
          await api(`/api/recommendations/${item.id}`, {
            method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ state: action })
          });
          if (pending) await pending;
          await refresh();
        }
      } catch (failure) {
        actionError = failure.message;
        render();
      }
    });
  }

  function refresh() {
    if (pending) return pending;
    pending = (async () => {
      try {
        result = await api("/api/recommendations");
        error = "";
      } catch (failure) {
        error = `Assessment unavailable. ${failure.message}`;
      } finally {
        pending = null;
        render();
      }
    })();
    return pending;
  }

  return { refresh, render };
}
