"""Fleet registry, manual observations and conflict-aware reservations."""

import json
from contextlib import nullcontext
import sqlite3
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from .config import number, timestamp

ACTIVE = ("Planned", "In Transit")
FLEET_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS vehicles (
      id TEXT PRIMARY KEY, unit TEXT NOT NULL COLLATE NOCASE UNIQUE, payload TEXT NOT NULL,
      version INTEGER NOT NULL, archived INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS fleet_assignments (
      shipment_id TEXT PRIMARY KEY REFERENCES shipments(id), vehicle_id TEXT NOT NULL REFERENCES vehicles(id))""",
    "CREATE INDEX IF NOT EXISTS fleet_assignments_vehicle ON fleet_assignments(vehicle_id)",
    """CREATE TABLE IF NOT EXISTS fleet_maintenance (
      id TEXT PRIMARY KEY, vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
      starts TEXT NOT NULL, ends TEXT NOT NULL, description TEXT NOT NULL, estimated_cad REAL,
      completed INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS fleet_odometer (
      vehicle_id TEXT NOT NULL REFERENCES vehicles(id), recorded_at TEXT NOT NULL,
      km REAL NOT NULL, source TEXT NOT NULL, PRIMARY KEY (vehicle_id, recorded_at))""",
)


class FleetConflict(ValueError):
    pass


def clean_text(value, label, limit=100, required=True):
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        raise ValueError(f"Check {label} (maximum {limit} characters).")
    return value.strip()


def vehicle_inputs(data):
    result = {key: clean_text(data.get(key, ""), key) for key in ("unit", "manufacturer", "model", "vehicle_type")}
    result["plate"] = clean_text(data.get("plate", ""), "plate", 25, False)
    result["axle_layout"] = clean_text(data.get("axle_layout", ""), "axle layout", 120, False)
    result["weight_notes"] = clean_text(data.get("weight_notes", ""), "weight restrictions", 500, False)
    for key, lower, upper in (("year", 1900, datetime.now(UTC).year + 1), ("axles", 2, 12)):
        val = data[key]
        if type(val) is not int or not lower <= val <= upper:
            raise ValueError(f"{key.capitalize()} must be a whole number from {lower} to {upper}.")
        result[key] = val
    for key in ("length_m", "width_m", "height_m", "tare_kg", "max_gross_kg", "max_axle_load_t",
                "max_payload_kg", "tank_l", "liters_per_100km"):
        result[key] = number(data[key], key, .01)
    for key in ("labor_cad_per_hour", "nonfuel_cad_per_km", "maintenance_cad_per_km", "fixed_trip_cad"):
        result[key] = number(data[key], key)
    for key, choices in (
        ("fuel_type", ("Diesel", "Gasoline", "Other")),
        ("availability", ("Available", "Unavailable")),
        ("winter_equipment", ("Unknown", "Confirmed", "Not equipped")),
    ):
        if data.get(key) not in choices:
            raise ValueError(f"Check {key.replace('_', ' ')}.")
        result[key] = data[key]
    if result["tare_kg"] + result["max_payload_kg"] > result["max_gross_kg"]:
        raise ValueError("Tare plus maximum payload must fit within maximum gross weight.")
    if result["max_axle_load_t"] * 1000 > result["max_gross_kg"]:
        raise ValueError("Maximum axle load exceeds maximum gross weight.")
    return result


def vehicle_row(row):
    return {**json.loads(row["payload"]), "id": row["id"], "version": row["version"],
            "archived": bool(row["archived"])}


def get_vehicle(db, identifier):
    row = db.execute("SELECT * FROM vehicles WHERE id = ?", (identifier,)).fetchone()
    if row is None:
        raise KeyError("Vehicle not found.")
    return vehicle_row(row)


def assigned_id(db, shipment_id):
    row = db.execute("SELECT vehicle_id FROM fleet_assignments WHERE shipment_id = ?", (shipment_id,)).fetchone()
    return row[0] if row else None


def conflicts(db, vehicle_id, start, end, except_shipment=""):
    return db.execute("""SELECT s.id FROM shipments s JOIN fleet_assignments a ON a.shipment_id = s.id
        WHERE a.vehicle_id = ? AND s.id != ? AND s.status IN ('Planned', 'In Transit')
        AND s.pickup_at < ? AND json_extract(s.payload, '$.deadline') > ? LIMIT 1""",
        (vehicle_id, except_shipment, end, start)).fetchone() is not None


def maintenance_conflict(db, identifier, start, end):
    return db.execute("""SELECT 1 FROM fleet_maintenance WHERE vehicle_id = ? AND completed = 0
        AND starts < ? AND ends > ? LIMIT 1""", (identifier, end, start)).fetchone() is not None


def check_assignment(db, vehicle, shipment, identifier, reserve=True):
    if vehicle["archived"] or vehicle["availability"] != "Available":
        raise FleetConflict("Vehicle is archived or unavailable.")
    if shipment["cargo_kg"] > vehicle["max_payload_kg"]:
        raise FleetConflict("Shipment exceeds the vehicle's maximum payload.")
    start, end = shipment["pickup_at"], shipment["deadline"]
    if reserve and (conflicts(db, vehicle["id"], start, end, identifier)
                    or maintenance_conflict(db, vehicle["id"], start, end)):
        raise FleetConflict("The vehicle has an overlapping shipment or scheduled maintenance.")


class FleetStore:
    def __init__(self, connect, to_iso):
        self.connect = connect
        self.to_iso = to_iso

    def get(self, identifier):
        with self.connect() as db:
            return get_vehicle(db, identifier)

    def list(self, connection=None):
        with (self.connect() if connection is None else nullcontext(connection)) as db:
            vehicles = [vehicle_row(row) for row in db.execute("SELECT * FROM vehicles ORDER BY unit")]
            for v in vehicles:
                v["maintenance"] = [dict(row) for row in db.execute(
                    "SELECT * FROM fleet_maintenance WHERE vehicle_id = ? ORDER BY starts DESC", (v["id"],))]
                v["odometer"] = [dict(row) for row in db.execute(
                    "SELECT * FROM fleet_odometer WHERE vehicle_id = ? ORDER BY recorded_at DESC", (v["id"],))]
        return vehicles

    def create(self, data):
        payload = vehicle_inputs(data)
        identifier = uuid4().hex
        try:
            with self.connect() as db:
                db.execute("INSERT INTO vehicles VALUES (?, ?, ?, 1, 0)",
                           (identifier, payload["unit"], json.dumps(payload)))
        except sqlite3.IntegrityError:
            raise FleetConflict("Vehicle unit identifier already exists.") from None
        return self.get(identifier)

    def update(self, identifier, version, data=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = get_vehicle(db, identifier)
            if type(version) is not int or current["version"] != version or current["archived"]:
                raise FleetConflict("Vehicle changed or is archived. Reload the fleet.")
            payload = vehicle_inputs(data) if data is not None else current
            active = db.execute("""SELECT s.status, s.payload FROM shipments s JOIN fleet_assignments a
                ON a.shipment_id = s.id WHERE a.vehicle_id = ? AND s.status IN ('Draft', 'Planned', 'In Transit')""",
                (identifier,)).fetchall()
            if data is None and active:
                raise FleetConflict("Remove or close open shipment assignments before archiving.")
            if any(payload["availability"] != "Available" or
                   json.loads(row["payload"])["cargo_kg"] > payload["max_payload_kg"] for row in active):
                raise FleetConflict("This change conflicts with an open shipment assignment.")
            try:
                db.execute("UPDATE vehicles SET unit=?, payload=?, version=version+1, archived=? WHERE id=?",
                           (payload["unit"], json.dumps(payload), int(data is None), identifier))
            except sqlite3.IntegrityError:
                raise FleetConflict("Vehicle unit identifier already exists.") from None
            invalidate_planning(db, identifier)
        return self.get(identifier)

    def duplicate(self, identifier):
        v = self.get(identifier)
        # Avoid copying plates, odometer history, maintenance or reservations.
        return self.create({**v, "unit": f"{v['unit'][:85]}-copy-{uuid4().hex[:6]}", "plate": ""})

    def assign(self, shipment_id, vehicle_id, version):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM shipments WHERE id=?", (shipment_id,)).fetchone()
            if row is None:
                raise KeyError("Shipment not found.")
            if row["status"] not in ("Draft", "Planned") or type(version) is not int or row["version"] != version:
                raise FleetConflict("Only current draft or planned shipments can change assignment.")
            if vehicle_id is not None:
                check_assignment(db, get_vehicle(db, vehicle_id), json.loads(row["payload"]),
                                 shipment_id)
            if assigned_id(db, shipment_id) == vehicle_id:
                return
            if vehicle_id is None:
                db.execute("DELETE FROM fleet_assignments WHERE shipment_id=?", (shipment_id,))
            else:
                db.execute("""INSERT INTO fleet_assignments VALUES (?, ?) ON CONFLICT(shipment_id)
                    DO UPDATE SET vehicle_id=excluded.vehicle_id""", (shipment_id, vehicle_id))
            db.execute("UPDATE shipments SET version=version+1, planning_version=planning_version+1, run_id=NULL WHERE id=?",
                       (shipment_id,))

    def add_maintenance(self, identifier, values):
        start, end = (self.to_iso(values[key]) for key in ("starts", "ends"))
        if end <= start:
            raise ValueError("Maintenance end must follow its start.")
        amount = values.get("estimated_cad")
        cost = None if amount is None else number(amount, "estimated maintenance cost")
        description = clean_text(values.get("description", ""), "maintenance description", 250)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if get_vehicle(db, identifier)["archived"]:
                raise FleetConflict("Vehicle is archived.")
            if conflicts(db, identifier, start, end) or maintenance_conflict(db, identifier, start, end):
                raise FleetConflict("Maintenance overlaps a shipment reservation or another open schedule.")
            db.execute("INSERT INTO fleet_maintenance VALUES (?, ?, ?, ?, ?, ?, 0)",
                       (uuid4().hex, identifier, start, end, description, cost))
            invalidate_planning(db, identifier)

    def close_maintenance(self, identifier, record_id, cancel=False):
        with self.connect() as db:
            if db.execute("UPDATE fleet_maintenance SET completed=? WHERE id=? AND vehicle_id=? AND completed=0",
                          (2 if cancel else 1, record_id, identifier)).rowcount != 1:
                raise FleetConflict("Open maintenance record not found.")

    def log_odometer(self, identifier, values):
        at = self.to_iso(values["recorded_at"])
        km = number(values["km"], "odometer reading")
        source = values.get("source")
        if source not in ("Observed reading", "Manual estimate") or timestamp(at) > datetime.now(UTC):
            raise ValueError("Enter a past or current reading with an observation source.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if get_vehicle(db, identifier)["archived"]:
                raise FleetConflict("Vehicle is archived.")
            if db.execute("""SELECT 1 FROM fleet_odometer WHERE vehicle_id=? AND
                (recorded_at=? OR (recorded_at < ? AND km > ?) OR (recorded_at > ? AND km < ?)) LIMIT 1""",
                (identifier, at, at, km, at, km)).fetchone():
                raise FleetConflict("Reading conflicts with the existing odometer timeline.")
            db.execute("INSERT INTO fleet_odometer VALUES (?, ?, ?, ?)", (identifier, at, km, source))


def invalidate_planning(db, vehicle_id):
    db.execute("""UPDATE shipments SET planning_version=planning_version+1, run_id=NULL
        WHERE status IN ('Draft','Planned','In Transit') AND id IN
        (SELECT shipment_id FROM fleet_assignments WHERE vehicle_id=?)""", (vehicle_id,))


def vehicle_rates(vehicle):
    return {"labor_cad_per_hour": vehicle["labor_cad_per_hour"],
            "nonfuel_cad_per_km": vehicle["nonfuel_cad_per_km"] + vehicle["maintenance_cad_per_km"],
            "fixed_trip_cad": vehicle["fixed_trip_cad"]}


def apply_vehicle_to_plan(values, vehicle, cargo_kg):
    cargo_kg = number(cargo_kg, "cargo weight")
    if vehicle["archived"] or vehicle["availability"] != "Available":
        raise FleetConflict("Vehicle is unavailable.")
    if vehicle["axles"] != 5 or vehicle["fuel_type"] != "Diesel":
        raise ValueError("Live planning supports saved five-axle diesel vehicles.")
    if cargo_kg > vehicle["max_payload_kg"]:
        raise ValueError("Cargo exceeds the maximum payload.")
    gross_t = (vehicle["tare_kg"] + cargo_kg) / 1000
    truck = {key: vehicle[key] for key in ("axles", "length_m", "width_m", "height_m",
                                         "max_axle_load_t", "liters_per_100km")}
    truck.update(weight_t=gross_t, max_axle_load_t=min(truck["max_axle_load_t"], gross_t),
                 hazmat=values["truck"]["hazmat"])
    costs = {**values["costs"], **vehicle_rates(vehicle)}
    return {**values, "truck": truck, "costs": costs}


def suitability(vehicle, scenario, now):
    if vehicle["archived"] or vehicle["availability"] != "Available":
        return {"status": "Unavailable", "reason": "Vehicle availability is recorded manually."}
    if (not scenario or scenario["weather_flagged_km"] is None or scenario.get("weather_coverage_pct") != 100
            or timestamp(scenario["departure_local"]) <= now):
        return {"status": "Unknown", "reason": "Current, complete forecast assessment is unavailable."}
    if scenario.get("weather_fresh_until") and timestamp(scenario["weather_fresh_until"]) <= now:
        return {"status": "Unknown", "reason": "The saved forecast is outdated. Refresh the shipment analysis."}
    bands = scenario.get("weather_km_by_severity") or {}
    if bands.get("high", 0) or bands.get("severe", 0):
        return {"status": "Review", "reason": "High or severe exposure. Review conditions and vehicle equipment."}
    snow = any(key in (scenario.get("hazards") or []) for key in ("snow", "freezing precipitation"))
    if snow and vehicle["winter_equipment"] != "Confirmed":
        return {"status": "Review", "reason": f"Winter exposure. Winter equipment: {vehicle['winter_equipment']}."}
    if scenario["weather_flagged_km"] > 0:
        return {"status": "Review", "reason": "Forecast flags present. Review the passage forecast."}
    if not scenario.get("weather_fresh_until"):
        return {"status": "Unknown", "reason": "The saved scenario has no recorded freshness limit."}
    if scenario.get("weather_tier") in {"gdps", "mixed"}:
        return {"status": "Review", "reason": "Coarse GDPS guidance and possible field gaps. Check updated forecasts and equipment before departure."}
    return {"status": "No forecast flags", "reason": "Matched hourly conditions were unflagged under the pilot policy."}


def fleet_metrics(vehicle_id, shipments, now):
    assigned = [s for s in shipments if s.get("vehicle_id") == vehicle_id and s["status"] != "Cancelled"]
    end = now + timedelta(days=7)
    windows = sorted((max(now, timestamp(s["pickup_at"])), min(end, timestamp(s["deadline"])))
                     for s in assigned if s["status"] in ACTIVE)
    cursor, seconds = now, 0
    for left, right in windows:
        if right > max(cursor, left):
            seconds += (right - max(cursor, left)).total_seconds()
            cursor = right
    scenarios = [(s.get("analysis") or {}).get("scenario") or {} for s in assigned]
    profits = [row["profit_cad"] for row in scenarios if row.get("profit_cad") is not None]
    return {"scheduled_hours": round(seconds / 3600, 2),
            "utilization_pct": round(100 * seconds / (end - now).total_seconds(), 1),
            "estimated_profit_cad": round(sum(profits), 2) if profits else None,
            "profit_coverage": len(profits), "assigned_count": len(assigned)}
