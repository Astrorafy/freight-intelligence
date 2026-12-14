"""Read-only operational snapshots and isolated what-if calculations."""

import json
from datetime import timedelta
from uuid import uuid4

from .analysis import delivery_status, estimate_trip_costs, weather_eligible
from .config import LOCAL, number, timestamp
from .fleet import clean_text, vehicle_rates
from .shipments import analysis_summary
from .weather_policy import classify, severity_policy

VEHICLE_FIELDS = ("id", "unit", "version", "archived", "availability", "max_payload_kg",
                  "max_gross_kg", "tare_kg", "tank_l", "axles", "fuel_type", "liters_per_100km",
                  "winter_equipment", "weight_notes")
RATES = {"revenue_cad": "Shipment revenue", "diesel_cad_per_l": "Diesel price",
         "liters_per_100km": "Fuel consumption", "labor_cad_per_hour": "Labour rate",
         "nonfuel_cad_per_km": "Non-fuel cost per kilometre", "fixed_trip_cad": "Fixed trip expenses"}
LIMITS = {**dict.fromkeys(RATES, 1_000_000), "cargo_kg": 100_000, "max_payload_kg": 100_000}
METRICS = ("profit_cad", "margin_pct", "total_cost_cad", "operating_excluding_fuel_cad", "drive_minutes",
           "elapsed_minutes", "fuel_l", "weather_flagged_km")
EVIDENCE_FIELDS = ("route", "departure_local", "arrival_local", "arrival_earliest_local", "arrival_latest_local",
                   "distance_km", "drive_minutes", "road_status", "delivery_status", "weather_flagged_km",
                   "weather_known_flagged_km", "weather_coverage_pct", "weather_tier", "weather_fresh_until",
                   "weather_km_by_severity", "weather_missing_grid_fields", "weather_hazard_complete", "hazards", "profit_cad",
                   "total_cost_cad", "operating_excluding_fuel_cad", "fuel_l", "revenue_cad")


class ScenarioConflict(ValueError):
    pass


def recorded_vehicle(vehicle, fuel_profile=None):
    return {**{key: vehicle.get(key) for key in VEHICLE_FIELDS},
            "rates": vehicle_rates(vehicle), "fuel": fuel_profile} if vehicle else None


def compact(row):
    return {key: row.get(key) for key in EVIDENCE_FIELDS} if row else None


def snapshot(report, now, shipment=None, vehicle=None, route=None, departure=None, route_source_only=False):
    inputs = (report or {}).get("inputs") or {}
    rows = (report or {}).get("comparisons", [])
    if (route is None) != (departure is None):
        raise ValueError("Choose both the baseline route and departure.")
    if route is not None:
        selected = next((item for item in rows if item["route"] == route and
                         timestamp(item["departure_local"]) == timestamp(departure)), None)
        if selected is None:
            raise ValueError("The selected baseline trip was not found.")
    elif rows and not route_source_only:
        representative = analysis_summary(report)["scenario"]
        selected = next((item for item in rows if (item["route"], item["departure_local"]) ==
                         (representative["route"], representative["departure_local"])), None)
    else:
        selected = None
    if not shipment and not selected:
        raise ValueError("Select a trip with saved comparison evidence.")

    rates = {key: inputs.get("costs", {}).get(key) for key in RATES if key not in {"diesel_cad_per_l", "liters_per_100km"}}
    diesel = (report or {}).get("diesel")
    rates.update(diesel_cad_per_l=(diesel or {}).get("cad_per_l"),
                 liters_per_100km=inputs.get("truck", {}).get("liters_per_100km"))
    saved_vehicle = inputs.get("vehicle_context")
    if route_source_only:
        rates = dict.fromkeys(rates)
        diesel = None
        saved_vehicle = None
    if not selected and vehicle:
        rates.update(vehicle["rates"], liters_per_100km=(vehicle.get("fuel") or {}).get("consumption_l_100km")
                     or vehicle["liters_per_100km"])
        company = vehicle.get("fuel") or {}
        if company.get("company_price") is not None:
            diesel = {"kind": "company_reported", "source": company["company_price_source"],
                      "cad_per_l": company["company_price"]}
            rates["diesel_cad_per_l"] = company["company_price"]
    if shipment:
        rates["revenue_cad"] = shipment["revenue_cad"]

    return {
        "kind": "shipment" if shipment else "trip",
        "label": shipment["reference"] if shipment else f"Route {selected['route']} · saved trip",
        "shipment_id": shipment["id"] if shipment else None,
        "shipment_version": shipment["version"] if shipment else None,
        "shipment_run_id": shipment["run_id"] if shipment else None,
        "run_id": (report or {}).get("run_id"), "run_started_utc": (report or {}).get("started_utc"),
        "captured_utc": now.isoformat(),
        "base": compact(selected), "diesel": diesel, "rates": rates,
        "route_options": [{key: item[key] for key in ("id", "distance_m", "duration_s", "timing")}
                          for item in (report or {}).get("routes", [])],
        "forecasts": [compact(row) for row in rows],
        "weather_policy": (report or {}).get("weather_severity_policy") or severity_policy({}),
        "vehicle": saved_vehicle or vehicle,
        "cargo_kg": shipment["cargo_kg"] if shipment else None,
        "pickup_at": shipment["pickup_at"] if shipment else None,
        "delivery_start": (None if route_source_only else inputs.get("delivery_start"))
                          or (shipment["pickup_at"] if shipment else None),
        "delivery_end": (None if route_source_only else inputs.get("delivery_end"))
                        or (shipment["deadline"] if shipment else None),
        "stop_minutes": inputs.get("stop_minutes", 0),
        "eta_buffer_minutes": saved_buffer(selected, inputs),
    }


def saved_buffer(row, inputs):
    # Archived CLI reports serialize timedeltas as strings. Saved ETA bounds preserve their actual width.
    if row and row.get("arrival_latest_local") and row.get("arrival_local"):
        return max(0, (timestamp(row["arrival_latest_local"]) - timestamp(row["arrival_local"])).total_seconds() / 60)
    return inputs.get("eta_buffer_minutes", 0)


def scenario_inputs(values):
    name = clean_text(values["name"], "Scenario name", 100)
    result = {}
    for key, limit in LIMITS.items():
        if values.get(key) is not None:
            value = number(values[key], key.replace("_", " "), .01 if key == "liters_per_100km" else 0)
            if value > limit:
                raise ValueError(f"{key.replace('_', ' ')} exceeds the supported input range.")
            result[key] = value
    if values.get("route") is not None:
        if type(values["route"]) is not int or values["route"] < 1:
            raise ValueError("Choose a saved route.")
        result["route"] = values["route"]
    for key in ("departure_local", "delivery_start", "delivery_end"):
        if values.get(key):
            result[key] = timestamp(values[key]).astimezone(LOCAL).isoformat()
    mode = values.get("weather_mode", "forecast")
    if mode not in {"forecast", "hypothetical"}:
        raise ValueError("Choose saved forecasts or a hypothetical condition.")
    result["weather_mode"] = mode
    if mode == "hypothetical":
        result["condition"] = clean_text(values.get("condition"), "Hypothetical condition", 120)
    return name, result


def weather_evidence(row, now):
    if not row:
        return {"kind": "unknown", "reason": "No saved passage forecast matches this route and departure.",
                "weather_flagged_km": None}
    if (row.get("weather_tier") in {None, "unknown"} and row.get("weather_flagged_km") is None
            and not row.get("weather_known_flagged_km") and not row.get("weather_coverage_pct")):
        return {"kind": "unknown", "reason": "The saved route and departure have no usable forecast coverage.",
                "weather_flagged_km": None}
    expiry = row.get("weather_fresh_until")
    historical = not expiry or timestamp(expiry) <= now or timestamp(row["departure_local"]) <= now
    complete = weather_eligible(row)
    return {"kind": "historical forecast" if historical else "saved forecast",
            "weather_flagged_km": row.get("weather_flagged_km") if complete else None,
            "known_flagged_km": row.get("weather_known_flagged_km"),
            "coverage_pct": row.get("weather_coverage_pct"), "tier": row.get("weather_tier"),
            "fresh_until": expiry, "hazards": row.get("hazards") or [],
            "severity_km": row.get("weather_km_by_severity"),
            "missing_fields": row.get("weather_missing_grid_fields"),
            "reason": "The saved forecast has incomplete passage or hazard coverage." if not complete
            else "Evidence comes from the original estimated passage times."}


def economics(km, minutes, rates):
    result = estimate_trip_costs(km, minutes, rates.get("liters_per_100km"), rates.get("diesel_cad_per_l"), rates)
    profit, revenue = result["profit_cad"], result["revenue_cad"]
    result["margin_pct"] = round(profit / revenue * 100, 2) if profit is not None and revenue else None
    return result


def sensitivity(km, minutes, rates, current):
    if current is None:
        return []
    impacts = []
    for key, label in RATES.items():
        value = rates.get(key)
        if value is None:
            continue
        low, high = (economics(km, minutes, {**rates, key: value * factor})["profit_cad"]
                     for factor in (.9, 1.1))
        impacts.append({"variable": key, "label": label, "input": value, "profit_minus_10_cad": low,
                        "profit_plus_10_cad": high, "profit_swing_cad": round(abs(high - low), 2)})
    return sorted(impacts, key=lambda item: (-item["profit_swing_cad"], item["label"]))


def break_even(km, rates, financial):
    revenue = financial["revenue_cad"]
    nonfuel = financial["operating_excluding_fuel_cad"]
    fuel = financial["fuel_l"]
    headroom = revenue - nonfuel if revenue is not None and nonfuel is not None else None
    price = rates.get("diesel_cad_per_l")
    return {"revenue_cad": financial["total_cost_cad"],
            "diesel_cad_per_l": round(headroom / fuel, 4) if headroom is not None and headroom >= 0 and fuel else None,
            "consumption_l_100km": round(headroom / price / km * 100, 3)
            if headroom is not None and headroom >= 0 and price and km else None,
            "nonfuel_exceeds_revenue": headroom is not None and headroom < 0}


def evaluate(base, overrides, vehicle, now):
    original = base["base"] or {}
    selected = overrides.get("route", original.get("route"))
    route = next((item for item in base["route_options"] if item["id"] == selected), None)
    if selected is not None and not route:
        raise ValueError("Choose a route from this scenario's saved evidence.")
    rates = dict(base["rates"])
    price_record = base["diesel"] or {}
    pricing = price_record.get("kind", "unknown")
    price_source = price_record.get("source")
    provenance = {key: "Captured baseline input" if rates[key] is not None else "Unknown" for key in RATES}
    if base["kind"] == "shipment":
        provenance["revenue_cad"] = "Captured shipment record"
    if pricing != "unknown":
        provenance["diesel_cad_per_l"] = pricing.replace("_", " ")
    if vehicle:
        company = vehicle.get("fuel") or {}
        rates.update(vehicle["rates"], liters_per_100km=company.get("consumption_l_100km") or vehicle["liters_per_100km"])
        for key in (*vehicle["rates"], "liters_per_100km"):
            provenance[key] = "Captured fleet/company input"
        if company.get("company_price") is not None:
            rates["diesel_cad_per_l"] = company["company_price"]
            pricing = "company_reported"
            price_source = company.get("company_price_source")
            provenance["diesel_cad_per_l"] = "Company price on captured vehicle"
    for key in RATES.keys() & overrides.keys():
        provenance[key] = "Hypothetical override"
    if "diesel_cad_per_l" in overrides:
        pricing = "hypothetical override"
        price_source = None
    rates.update({key: overrides[key] for key in RATES if key in overrides})
    chosen_vehicle = vehicle or base["vehicle"]
    capacity = overrides.get("max_payload_kg", (chosen_vehicle or {}).get("max_payload_kg"))
    cargo = overrides.get("cargo_kg", base["cargo_kg"])
    gaps = ["Simulation estimates are advisory. Actual operations and saved trip evidence are unchanged."]
    vehicle_checks = []
    if cargo is None or capacity is None:
        vehicle_checks.append("Cargo fit unknown from the available data.")
    elif cargo > capacity:
        vehicle_checks.append("Cargo exceeds the modeled payload capacity.")
    if "max_payload_kg" in overrides and chosen_vehicle and chosen_vehicle.get("max_payload_kg") is not None:
        if capacity > chosen_vehicle["max_payload_kg"]:
            vehicle_checks.append("Hypothetical payload capacity exceeds the fleet record.")
    if chosen_vehicle and cargo is not None:
        tare, gross = chosen_vehicle.get("tare_kg"), chosen_vehicle.get("max_gross_kg")
        if tare is not None and gross is not None and tare + cargo > gross:
            vehicle_checks.append("Cargo and tare exceed the vehicle's recorded maximum gross weight.")
    if chosen_vehicle and (chosen_vehicle.get("archived") or chosen_vehicle.get("availability") == "Unavailable"):
        vehicle_checks.append("Selected vehicle was archived or unavailable when captured.")
    if chosen_vehicle and (chosen_vehicle.get("axles") not in {None, 5}
                           or chosen_vehicle.get("fuel_type") not in {None, "Diesel"}):
        vehicle_checks.append("Selected vehicle is outside the pilot's five-axle diesel routing profile.")
    if vehicle:
        vehicle_checks.append(vehicle.get("schedule_at_save") or "Schedule overlap has not been checked.")
        vehicle_checks.append("Road fit requires verification for the hypothetical vehicle.")
        gaps.append("Vehicle or payload changes do not recalculate travel time or weather passage on the saved route.")
    if route:
        distance, drive = route["distance_m"] / 1000, route["duration_s"] / 60
        elapsed = drive + base["stop_minutes"]
    else:
        distance = drive = elapsed = None
        gaps.append("No saved route supplies distance or travel time. Trip costs and related break-even figures are incomplete.")
    departure_raw = overrides.get("departure_local") or original.get("departure_local") or base["pickup_at"]
    departure = timestamp(departure_raw) if departure_raw else None
    start_raw = overrides.get("delivery_start") or base["delivery_start"]
    end_raw = overrides.get("delivery_end") or base["delivery_end"]
    start = timestamp(start_raw) if start_raw else None
    end = timestamp(end_raw) if end_raw else None
    if start and end and start >= end:
        raise ValueError("Delivery window end must follow its start.")
    arrival = earliest = latest = None
    if departure and elapsed is not None:
        moving = departure + timedelta(minutes=base["stop_minutes"])
        arrival = departure + timedelta(minutes=elapsed)
        buffer = timedelta(minutes=base["eta_buffer_minutes"])
        earliest, latest = max(arrival - buffer, moving), arrival + buffer
    delivery = delivery_status(earliest, latest, start, end) if earliest and start and end else "unknown"
    pickup_conflict = bool(departure and base["pickup_at"] and departure < timestamp(base["pickup_at"]))
    if pickup_conflict:
        gaps.append("Modeled departure precedes the shipment's recorded pickup.")
    matched = next((row for row in base["forecasts"] if row["route"] == selected and departure
                    and timestamp(row["departure_local"]) == departure), None)
    if overrides.get("weather_mode") == "hypothetical":
        condition = overrides["condition"]
        severity, hazards = classify(condition, base["weather_policy"])
        weather = {"kind": "hypothetical", "condition": condition, "severity": severity,
                   "hazards": list(hazards), "weather_flagged_km": None if severity == "unknown" or distance is None
                   else round(distance if hazards else 0, 2),
                   "reason": "The entered condition is applied uniformly over the modeled route."}
    else:
        weather = weather_evidence(matched, now)
    if weather["weather_flagged_km"] is None:
        gaps.append(weather["reason"])
    if vehicle or {"cargo_kg", "max_payload_kg"} & overrides.keys() or not matched or not base["base"]:
        roads = "requires new verification"
    else:
        roads = matched["road_status"] or "unknown"
    if weather["kind"] == "historical forecast":
        gaps.append("Saved weather is historical. Refresh a live trip to assess current forecasts.")
    if roads != "requires new verification":
        gaps.append("Road status is from the historical saved checks and must be reviewed before dispatch.")
    else:
        gaps.append("Changed trip conditions or missing evidence require fresh road verification.")

    finances = economics(distance, elapsed, rates)
    baseline = baseline_metrics(base, now)
    metrics = {**finances, "drive_minutes": round(drive, 1) if drive is not None else None,
               "elapsed_minutes": round(elapsed, 2) if elapsed is not None else None,
               "weather_flagged_km": weather["weather_flagged_km"]}
    delta = {key: round(metrics[key] - baseline[key], 2)
             if metrics.get(key) is not None and baseline.get(key) is not None else None for key in METRICS}
    basis = baseline.get("weather") or {}
    comparable = (weather.get("kind") == basis.get("kind") and weather.get("tier") == basis.get("tier")
                  and weather.get("missing_fields") == basis.get("missing_fields"))
    if not comparable and weather["kind"] != "hypothetical":
        delta["weather_flagged_km"] = None
    return {
        "baseline": baseline, "metrics": metrics, "delta": delta, "weather": weather,
        "weather_delta_basis": "Hypothetical distance versus baseline forecast" if weather["kind"] == "hypothetical"
                               else "Same evidence type and forecast tier" if comparable else "Incomparable evidence",
        "rates": rates, "rate_provenance": provenance, "diesel_basis": pricing, "diesel_source": price_source,
        "vehicle": chosen_vehicle, "vehicle_checks": vehicle_checks,
        "route": selected, "distance_km": round(distance, 2) if distance is not None else None,
        "departure_local": local(departure), "arrival_local": local(arrival), "arrival_latest_local": local(latest),
        "delivery_status": delivery, "road_status": roads, "cargo_kg": cargo, "max_payload_kg": capacity,
        "gaps": gaps, "sensitivity": sensitivity(distance, elapsed, rates, finances["profit_cad"]),
        "break_even": break_even(distance, rates, finances),
    }


def baseline_metrics(base, now):
    row = base["base"]
    if not row:
        result = dict.fromkeys(METRICS)
        result.update(revenue_cad=base["rates"]["revenue_cad"], weather=weather_evidence(None, now))
        return result
    revenue, profit = row.get("revenue_cad"), row.get("profit_cad")
    # Keep the original persisted values for the comparison, including historical rounding.
    departure, arrival = row.get("departure_local"), row.get("arrival_local")
    elapsed = round((timestamp(arrival) - timestamp(departure)).total_seconds() / 60, 2) if departure and arrival else None
    weather = weather_evidence(row, now)
    return {**row, "elapsed_minutes": elapsed, "weather_flagged_km": weather["weather_flagged_km"],
            "margin_pct": round(profit / revenue * 100, 2) if profit is not None and revenue else None,
            "weather": weather}


def local(value):
    return value.astimezone(LOCAL).isoformat() if value else None


class ScenarioStore:
    def __init__(self, connect):
        self.connect = connect
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS business_scenarios (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, version INTEGER NOT NULL,
                created_utc TEXT NOT NULL, updated_utc TEXT NOT NULL, payload TEXT NOT NULL)""")

    def list(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("""SELECT id,name,version,created_utc,updated_utc,
                json_extract(payload,'$.baseline.label') AS baseline_label,
                json_extract(payload,'$.baseline.kind') AS baseline_kind
                FROM business_scenarios ORDER BY updated_utc DESC, id""")]

    def get(self, identifier):
        with self.connect() as db:
            row = db.execute("SELECT * FROM business_scenarios WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise KeyError("Scenario not found.")
        result = dict(row)
        return {**json.loads(result.pop("payload")), **result}

    def create(self, name, base, overrides, vehicle, now):
        identifier = uuid4().hex
        payload = {"baseline": base, "overrides": overrides, "vehicle_override": vehicle}
        with self.connect() as db:
            db.execute("INSERT INTO business_scenarios VALUES (?,?,1,?,?,?)",
                       (identifier, name, now.isoformat(), now.isoformat(), json.dumps(payload)))
        return self.get(identifier)

    def update(self, identifier, version, name, base, overrides, vehicle, now):
        payload = {"baseline": base, "overrides": overrides, "vehicle_override": vehicle}
        with self.connect() as db:
            if type(version) is not int or db.execute("""UPDATE business_scenarios SET name=?,updated_utc=?,
                 payload=?,version=version+1 WHERE id=? AND version=?""",
                 (name, now.isoformat(), json.dumps(payload), identifier, version)).rowcount != 1:
                raise ScenarioConflict("The scenario changed. Reopen it before saving.")
        return self.get(identifier)
