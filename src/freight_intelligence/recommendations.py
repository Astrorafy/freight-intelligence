"""Evidence-based operational recommendations and their SQLite lifecycle."""

import json
from datetime import timedelta
from hashlib import sha256

from .config import timestamp
from .analysis import severity_thresholds
from .fleet import conflicts, maintenance_conflict
from .fuel import get_profile, reserve_check, schema as fuel_schema

HORIZON = timedelta(days=7)
ROAD_MAX_AGE = timedelta(hours=24)
IMPACT = {"dispatch": 0, "margin": 1, "planning": 2}
QUALITY = {"recorded": 0, "hourly forecast": 1, "extended forecast": 2,
           "estimated": 3, "incomplete": 4}
STATES = {"acknowledged", "dismissed", "resolved"}


def current(row, now):
    return bool(row and row.get("weather_fresh_until") and timestamp(row["weather_fresh_until"]) > now
                and timestamp(row["departure_local"]) > now)


def same_resolution(row, other):
    return (row.get("weather_tier") == other.get("weather_tier")
            and row.get("weather_tier") in {"hourly", "gdps"}
            and not (set(row.get("weather_missing_grid_fields") or []) - {"visibility_km"})
            and not (set(other.get("weather_missing_grid_fields") or []) - {"visibility_km"}))


def alternative(baseline, report, now):
    if (not current(baseline, now) or baseline["weather_flagged_km"] is None or not report
            or now - timestamp(report["started_utc"]) >= ROAD_MAX_AGE):
        return None
    verified = {(option["route"], option["departure_local"]) for option in report.get("verified_options", [])}
    baseline_key = baseline["route"], baseline["departure_local"]
    eligible = []
    for row in report["comparisons"]:
        key = row["route"], row["departure_local"]
        if (key == baseline_key or key not in verified or not current(row, now)
                or not same_resolution(row, baseline) or row["weather_flagged_km"] is None):
            continue
        axes = (row["weather_flagged_km"], *severity_thresholds(row))
        before = (baseline["weather_flagged_km"], *severity_thresholds(baseline))
        weather_improves = (all(a <= b for a, b in zip(axes, before)) and axes != before
                            and all(km <= baseline["weather_km_by_hazard"].get(hazard, 0)
                                    for hazard, km in row["weather_km_by_hazard"].items()))
        weather_equal = axes == before and row["weather_km_by_hazard"] == baseline["weather_km_by_hazard"]
        margin_improves = (row["profit_cad"] is not None and baseline["profit_cad"] is not None
                           and row["profit_cad"] > baseline["profit_cad"])
        if weather_improves or (weather_equal and margin_improves) or baseline_key not in verified:
            eligible.append((row, weather_improves, margin_improves))
    # Present one defensible option. Ordering is explicit and remaining choices stay in the planner.
    return min(eligible, key=lambda item: (
        *reversed(severity_thresholds(item[0])), item[0]["weather_flagged_km"],
        -(item[0]["profit_cad"] if item[0]["profit_cad"] is not None else float("-inf")),
        timestamp(item[0]["departure_local"]), item[0]["route"]
    ), default=None)


def assessment(db, shipments, vehicles, reports, now):
    """Evaluate current operational records and the shipment's linked passage forecasts."""
    fuel_schema(db)
    units = {vehicle["id"]: vehicle for vehicle in vehicles}
    results = []
    for shipment in shipments:
        if shipment["status"] in {"Delivered", "Cancelled"}:
            continue
        sid = shipment["id"]
        due = timestamp(shipment["deadline"])
        pickup = timestamp(shipment["pickup_at"])
        vehicle = units.get(shipment["vehicle_id"])
        report = reports.get(shipment["run_id"])
        scenario = (shipment.get("analysis") or {}).get("scenario")
        if report and scenario:
            scenario = next((row for row in report["comparisons"]
                             if (row["route"], row["departure_local"]) ==
                             (scenario["route"], scenario["departure_local"])), scenario)
        hours_to_pickup = (pickup - now).total_seconds() / 3600

        def add(rule, title, why, evidence, business, uncertainty, impact="planning", quality="recorded",
                unit=None, use_analysis=False, urgent=False):
            urgency = "Immediate" if urgent or hours_to_pickup <= 12 else "Soon" if hours_to_pickup <= 48 else "Upcoming"
            action = {"shipment_id": sid}
            if unit:
                action["vehicle_id"] = unit["id"]
            if use_analysis and report:
                action["run_id"] = report["run_id"]
                if scenario:
                    action.update(route=scenario["route"], departure_local=scenario["departure_local"])
            results.append({"key": f"{sid}:{rule}", "rule": rule, "title": title,
                            "reference": shipment["reference"], "why": why, "evidence": evidence,
                            "business_impact": business, "uncertainty": uncertainty, "impact": impact,
                            "quality": quality, "urgency": urgency, "action": action})

        if due <= now:
            add("overdue", "Delivery deadline passed", "The shipment still has an active status.",
                {"status": shipment["status"], "deadline": shipment["deadline"]},
                "Confirm delivery and contact the customer if the shipment is delayed.",
                "Shipment status is entered manually. GPS position and actual delivery are unavailable.",
                "dispatch", urgent=True)
            continue

        schedule = {}
        if vehicle:
            vid = vehicle["id"]
            schedule["unavailable"] = vehicle["archived"] or vehicle["availability"] != "Available"
            schedule["maintenance_overlap"] = maintenance_conflict(db, vid, shipment["pickup_at"], shipment["deadline"])
            schedule["reservation_overlap"] = conflicts(db, vid, shipment["pickup_at"], shipment["deadline"], sid)
            schedule["payload_exceeded"] = (shipment["cargo_kg"] > vehicle["max_payload_kg"]
                                            or vehicle["tare_kg"] + shipment["cargo_kg"] > vehicle["max_gross_kg"])
            schedule["unsupported_profile"] = vehicle["axles"] != 5 or vehicle["fuel_type"] != "Diesel"
            for reason, title in (("unavailable", "Assigned vehicle unavailable"),
                                  ("maintenance_overlap", "Maintenance overlaps shipment"),
                                  ("reservation_overlap", "Vehicle reservation overlaps shipment"),
                                  ("payload_exceeded", "Assignment exceeds recorded weight limits"),
                                  ("unsupported_profile", "Assignment outside pilot truck profile")):
                if schedule[reason]:
                    add(reason, title, "The saved assignment conflicts with the current fleet records.",
                        {"vehicle": vehicle["unit"], "pickup": shipment["pickup_at"], "deadline": shipment["deadline"],
                         "cargo_kg": shipment["cargo_kg"], "max_payload_kg": vehicle["max_payload_kg"],
                         "max_gross_kg": vehicle["max_gross_kg"], "recorded_availability": vehicle["availability"],
                         "axles": vehicle["axles"], "fuel": vehicle["fuel_type"], "detected_issue": reason},
                        "Review the reservation or choose another vehicle to avoid disrupting pickup.",
                        "Availability, maintenance and shipment reservations are manually recorded.",
                        "dispatch", unit=vehicle)
        elif shipment["status"] != "Draft" or pickup <= now + HORIZON:
            add("unassigned", "Shipment needs a vehicle", "No vehicle is saved on the shipment.",
                {"pickup": shipment["pickup_at"], "status": shipment["status"]},
                "Reserve a compatible unit before pickup.", "Fleet calendars reflect recorded reservations.",
                "dispatch")

        if pickup > now + HORIZON:
            continue
        fresh = current(scenario, now)
        if not scenario:
            refresh_reason = "No saved trip scenario covers this shipment."
        elif timestamp(scenario["departure_local"]) <= now:
            refresh_reason = "The departure in the saved scenario has passed."
        elif not scenario.get("weather_fresh_until"):
            refresh_reason = "The saved scenario has no recorded forecast freshness deadline."
        elif not fresh:
            refresh_reason = "The matched forecast passed its refresh deadline."
        elif scenario["weather_flagged_km"] is None:
            refresh_reason = "The forecast did not cover the complete estimated passage."
        elif set(scenario.get("weather_missing_grid_fields") or []) - {"visibility_km"}:
            refresh_reason = "The extended forecast is missing fields used for route comparison."
        else:
            refresh_reason = None
        if refresh_reason:
            in_transit = shipment["status"] == "In Transit"
            add("refresh", "Check current conditions" if in_transit else "Refresh shipment analysis", refresh_reason,
                {"run": shipment["run_id"], "coverage_pct": scenario.get("weather_coverage_pct") if scenario else None,
                 "forecast_refresh_by": scenario.get("weather_fresh_until") if scenario else None,
                 "missing_fields": scenario.get("weather_missing_grid_fields") if scenario else None},
                "Confirm current route and conditions with dispatch." if in_transit
                else "Run the Trip Planner to reassess the route, departure and weather trade-offs.",
                "Provider responses can leave gaps. Actual truck position is unavailable.",
                quality="incomplete", use_analysis=True)

        if vehicle and scenario:
            profile = get_profile(db, vehicle["id"])
            reserve_margin = reserve_check(vehicle, profile, scenario, now)
            if reserve_margin is not None and reserve_margin < 0:
                add("fuel_reserve", "Estimated fuel below reserve", "The saved route burn and recorded fuel level indicate a reserve shortfall.",
                    {"recorded_level_l": profile["level_l"], "recorded_at": profile["observed_at"],
                     "reserve_l": profile["reserve_l"], "estimated_route_fuel_l":
                         round(profile["level_l"] - profile["reserve_l"] - reserve_margin, 2),
                     "estimated_shortfall_l": round(-reserve_margin, 2), "source": profile["source"]},
                    "Check the current tank reading and compare refuelling scenarios before dispatch.",
                    "Fuel quantity is manually recorded and route burn is an estimate. Weather contingencies are excluded.",
                    "dispatch", "estimated", unit=vehicle, use_analysis=True)
                results[-1]["action"]["page"] = "fuel"

        if report and (now - timestamp(report["started_utc"]) >= ROAD_MAX_AGE or not report.get("verified_options", [])):
            road_aged = now - timestamp(report["started_utc"]) >= ROAD_MAX_AGE
            add("road_review", "Recheck road evidence", "Road evidence is over 24 hours old." if road_aged
                else "No option in the linked run passed the pilot checks.",
                {"run": report["run_id"], "analysis_started": report["started_utc"],
                 "road_status": scenario.get("road_status") if scenario else None},
                "Review official road restrictions and rerun the analysis before relying on the route.",
                "Coverage gaps, delivery constraints and ambiguous road matches can prevent verification.",
                "dispatch", "incomplete", use_analysis=True)

        if scenario and scenario.get("profit_cad") is not None and scenario["profit_cad"] < 0:
            add("margin", "Estimated shipment loss", "Estimated trip costs exceed recorded revenue in the linked scenario.",
                {"estimated_profit_cad": scenario["profit_cad"], "estimated_total_cost_cad": scenario.get("total_cost_cad"),
                 "revenue_cad": shipment["revenue_cad"], "route": scenario["route"],
                 "departure": scenario["departure_local"], "diesel_basis": ((report or {}).get("diesel") or {}).get("kind")},
                "Review rates and cost assumptions before accepting a loss-making trip.",
                "Contribution is an estimate. An older or unverified candidate may need a new comparison.",
                "margin", "estimated", use_analysis=True)

        winter = False
        if fresh:
            bands = scenario.get("weather_km_by_severity") or {}
            high = (bands.get("severe") or 0) + (bands.get("high") or 0)
            flags = scenario.get("hazards") or []
            winter = bool({"snow", "freezing precipitation"} & set(flags))
            distance = scenario.get("weather_flagged_km")
            known = scenario.get("weather_known_flagged_km")
            quality = "hourly forecast" if scenario.get("weather_tier") == "hourly" else "extended forecast"
            if distance or known:
                add("exposure", "Review weather exposure", "Forecast hazards overlap the projected passage.",
                    {"hazards": flags, "flagged_distance_km": distance, "known_lower_bound_km": known,
                     "high_or_severe_km": high, "tier": scenario.get("weather_tier"),
                     "coverage_pct": scenario.get("weather_coverage_pct")},
                    "Review departure choices and vehicle equipment before dispatch.",
                    "Passage times are estimates and forecast flags are advisory. Unknown fields can hide additional exposure.",
                    "dispatch" if high else "planning", quality, use_analysis=True,
                    urgent=bool(high and hours_to_pickup <= 24))
            candidate = alternative(scenario, report, now)
            if candidate and shipment["status"] != "In Transit":
                row, weather_better, margin_better = candidate
                add("alternative", "Review a tested " + ("route" if row["route"] != scenario["route"] else "departure"),
                    "A tested option passed the pilot checks. "
                    + ("It reduced forecast exposure versus the representative saved scenario." if weather_better else "It improved estimated contribution."
                       if margin_better else "The linked baseline did not pass the pilot checks."),
                    {"route": row["route"], "departure": row["departure_local"], "arrival": row["arrival_local"],
                     "flagged_km": row["weather_flagged_km"], "baseline_flagged_km": distance,
                     "estimated_profit_cad": row["profit_cad"], "baseline_profit_cad": scenario["profit_cad"],
                     "tier": row["weather_tier"], "forecast_refresh_by": row["weather_fresh_until"]},
                    "Compare exposure, delivery timing and estimated margin before changing the booking.",
                    "Only tested candidates were assessed. Confirm posted restrictions and refreshed forecasts.",
                    quality=quality, use_analysis=True)
                results[-1]["action"].update(route=row["route"], departure_local=row["departure_local"])

        if winter and vehicle and vehicle["winter_equipment"] != "Confirmed":
            add("winter_equipment", "Confirm winter equipment",
                "Snow or freezing precipitation is flagged and the assigned unit lacks a confirmed equipment record.",
                {"vehicle": vehicle["unit"], "winter_equipment": vehicle["winter_equipment"], "hazards": flags},
                "Confirm the vehicle's winter equipment or review eligible replacement units.",
                "A blank or unconfirmed record describes an evidence gap. Conditions and equipment need manual confirmation.",
                "dispatch", quality, unit=vehicle, use_analysis=True)

        if (shipment["status"] in {"Draft", "Planned"} and (not vehicle or any(schedule.values())
                or (winter and vehicle["winter_equipment"] != "Confirmed"))):
            for unit in vehicles:
                if (unit["id"] == shipment["vehicle_id"] or unit["archived"] or unit["availability"] != "Available"
                        or unit["axles"] != 5 or unit["fuel_type"] != "Diesel"
                        or shipment["cargo_kg"] > unit["max_payload_kg"]
                        or unit["tare_kg"] + shipment["cargo_kg"] > unit["max_gross_kg"]
                        or (winter and unit["winter_equipment"] != "Confirmed")
                        or conflicts(db, unit["id"], shipment["pickup_at"], shipment["deadline"], sid)
                        or maintenance_conflict(db, unit["id"], shipment["pickup_at"], shipment["deadline"])):
                    continue
                add("assignment_candidate", "Review vehicle " + unit["unit"],
                    "The unit meets the recorded payload and schedule checks."
                    + (" Its winter equipment is recorded as confirmed and snow or freezing precipitation is flagged."
                       if winter else ""),
                    {"unit": unit["unit"], "max_payload_kg": unit["max_payload_kg"],
                     "winter_equipment": unit["winter_equipment"], "forecast_hazards": flags if fresh else None,
                     "pickup": shipment["pickup_at"], "deadline": shipment["deadline"]},
                    "Review the vehicle and rerun the trip with its dimensions and operating costs before assigning.",
                    "Shortlist only. Equipment is manually recorded, weather can change and road fit is unverified.",
                    quality=quality if winter else "recorded", unit=unit)
                break
    for unit in vehicles:
        if unit["archived"]:
            continue
        for maintenance in unit["maintenance"]:
            start, end = (timestamp(maintenance[field]) for field in ("starts", "ends"))
            if maintenance["completed"] or end <= now or start > now + HORIZON:
                continue
            hours = (start - now).total_seconds() / 3600
            results.append({
                "key": "maintenance:" + maintenance["id"], "rule": "maintenance",
                "title": "Vehicle in maintenance window" if start <= now else "Upcoming vehicle maintenance",
                "reference": unit["unit"], "why": "The vehicle has an open maintenance entry on its calendar.",
                "evidence": {"starts": maintenance["starts"], "ends": maintenance["ends"],
                             "description": maintenance["description"]},
                "business_impact": "Keep this window clear of shipment reservations and confirm the service appointment.",
                "uncertainty": "The entry is manually scheduled. Actual service progress and vehicle condition are unavailable.",
                "impact": "planning", "quality": "recorded",
                "urgency": "Immediate" if hours <= 12 else "Soon" if hours <= 48 else "Upcoming",
                "action": {"vehicle_id": unit["id"]},
            })
    return results


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS recommendations (
        id INTEGER PRIMARY KEY, rule_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
        state TEXT NOT NULL, condition_active INTEGER NOT NULL, created_utc TEXT NOT NULL,
        updated_utc TEXT NOT NULL, payload TEXT NOT NULL)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS recommendation_current
        ON recommendations(rule_key) WHERE condition_active = 1""")
    db.execute("""CREATE TABLE IF NOT EXISTS recommendation_events (
        id INTEGER PRIMARY KEY, recommendation_id INTEGER NOT NULL REFERENCES recommendations(id),
        state TEXT NOT NULL, at_utc TEXT NOT NULL, reason TEXT NOT NULL)""")


def event(db, identifier, state, now, reason):
    db.execute("INSERT INTO recommendation_events(recommendation_id,state,at_utc,reason) VALUES(?,?,?,?)",
               (identifier, state, now, reason))


def reconcile(db, recommendations, now):
    now = now.isoformat()
    schema(db)
    existing = {row["rule_key"]: row for row in db.execute(
        "SELECT * FROM recommendations WHERE condition_active=1")}
    for payload in recommendations:
        key = payload["key"]
        previous = existing.pop(key, None)
        evidence = {name: payload[name] for name in ("title", "why", "evidence", "action")}
        fingerprint = sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()
        if previous and previous["fingerprint"] == fingerprint:
            if previous["payload"] != json.dumps(payload):
                db.execute("UPDATE recommendations SET payload=?, updated_utc=? WHERE id=?",
                           (json.dumps(payload), now, previous["id"]))
            continue
        if previous:
            close(db, previous, now, "Replaced by changed evidence.")
        cursor = db.execute("""INSERT INTO recommendations
            (rule_key,fingerprint,state,condition_active,created_utc,updated_utc,payload)
            VALUES(?,?,'open',1,?,?,?)""", (key, fingerprint, now, now, json.dumps(payload)))
        event(db, cursor.lastrowid, "open", now, "Condition detected.")
    for previous in existing.values():
        close(db, previous, now, "Condition cleared or moved outside the assessment scope.")
    active, history = [], []
    rows = db.execute("""SELECT * FROM recommendations WHERE condition_active=1
        AND state IN ('open','acknowledged') UNION ALL SELECT * FROM (
        SELECT * FROM recommendations WHERE condition_active=0 OR state IN ('dismissed','resolved')
        ORDER BY updated_utc DESC, id DESC LIMIT 100)""")
    for row in rows:
        entry = {**json.loads(row["payload"]), **{key: row[key] for key in (
            "id", "state", "condition_active", "created_utc", "updated_utc")}}
        entry["events"] = [dict(item) for item in db.execute(
            "SELECT state, at_utc, reason FROM recommendation_events WHERE recommendation_id=? ORDER BY id",
            (row["id"],))]
        (active if row["condition_active"] and row["state"] in {"open", "acknowledged"} else history).append(entry)
    active.sort(key=lambda item: (("Immediate", "Soon", "Upcoming").index(item["urgency"]),
                                  IMPACT[item["impact"]], QUALITY[item["quality"]], item["reference"], item["id"]))
    return {"active": active, "history": history, "assessed_utc": now}


def close(db, previous, now, reason):
    state = "resolved" if previous["state"] in {"open", "acknowledged"} else previous["state"]
    db.execute("UPDATE recommendations SET state=?,condition_active=0,updated_utc=? WHERE id=?",
               (state, now, previous["id"]))
    event(db, previous["id"], state, now, reason)


def transition(db, identifier, state, now):
    if state not in STATES:
        raise ValueError("Invalid recommendation state.")
    schema(db)
    row = db.execute("SELECT state,condition_active FROM recommendations WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise KeyError("Recommendation not found.")
    if not row["condition_active"] or row["state"] in {"dismissed", "resolved"} or row["state"] == state:
        raise ValueError("Recommendation has already changed. Reload Overview.")
    now = now.isoformat()
    db.execute("UPDATE recommendations SET state=?, updated_utc=? WHERE id=?", (state, now, identifier))
    event(db, identifier, state, now, "Manually marked " + state + ".")
