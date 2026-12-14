"""Persistent shipment records and links to analytical runs."""

import json
import re
import sqlite3
from contextlib import nullcontext, closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .config import DELIVERY_BOUNDS, LOCAL, PICKUP_BOUNDS, Stop, number, timestamp
from .fleet import ACTIVE, FLEET_SCHEMA, assigned_id, check_assignment, get_vehicle

STATUSES = ("Draft", "Planned", "In Transit", "Delivered", "Cancelled")
TRANSITIONS = {
    "Draft": ("Draft", "Planned"), "Planned": ("Draft", "Planned", "In Transit"),
    "In Transit": ("In Transit", "Delivered"),
}
PLANNING_FIELDS = ("pickup", "delivery", "pickup_at", "deadline", "cargo_kg", "revenue_cad")


class ShipmentConflict(ValueError):
    pass


def local_to_iso(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        return parsed.astimezone(UTC).isoformat()
    candidates = {parsed.replace(tzinfo=LOCAL, fold=fold).astimezone(UTC) for fold in (0, 1)}
    valid = [candidate for candidate in candidates
             if candidate.astimezone(LOCAL).replace(tzinfo=None) == parsed]
    if len(valid) != 1:
        raise ValueError("Use an unambiguous Québec local time outside the daylight-saving transition.")
    return valid[0].isoformat()


def shipment_inputs(values):
    def text(key, limit, required=True):
        value = values.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
            raise ValueError(f"Check {key.replace('_', ' ')} (maximum {limit} characters).")
        return value.strip()

    email = text("customer_email", 254, required=False)
    if email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Enter a valid customer email.")
    pickup_at, deadline = (local_to_iso(values[key]) for key in ("pickup_at", "deadline"))
    if deadline <= pickup_at:
        raise ValueError("Delivery deadline must follow pickup.")
    stops = {}
    for name, bounds in (("pickup", PICKUP_BOUNDS), ("delivery", DELIVERY_BOUNDS)):
        stop = Stop.load(values[name], bounds, name.capitalize())
        stops[name] = {"coordinates": list(stop.coordinates), "access": stop.access, "evidence": stop.evidence}
    return {
        "reference": text("reference", 80), "customer": text("customer", 160), "customer_email": email,
        "pickup_label": text("pickup_label", 160), "delivery_label": text("delivery_label", 160),
        **stops, "pickup_at": pickup_at, "deadline": deadline,
        "cargo_kg": number(values["cargo_kg"], "cargo weight (kg)", .01),
        "revenue_cad": number(values["revenue_cad"], "shipment revenue (CAD)"),
    }


class ShipmentStore:
    def __init__(self, database: Path):
        self.database = database

    @contextmanager
    def connect(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.database, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("""CREATE TABLE IF NOT EXISTS shipments (
                id TEXT PRIMARY KEY, status TEXT NOT NULL, pickup_at TEXT NOT NULL,
                payload TEXT NOT NULL, version INTEGER NOT NULL, planning_version INTEGER NOT NULL,
                run_id TEXT, updated_utc TEXT NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS shipments_pickup ON shipments(pickup_at)")
            for statement in FLEET_SCHEMA:
                db.execute(statement)
            with db:
                yield db

    @staticmethod
    def row(record):
        result = dict(record)
        return {**json.loads(result.pop("payload")), **result}

    def get(self, shipment_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
            if row is None:
                raise KeyError("Shipment not found.")
            return {**self.row(row), "vehicle_id": assigned_id(db, shipment_id)}

    def list(self, connection=None):
        with (self.connect() if connection is None else nullcontext(connection)) as db:
            return [self.row(row) for row in db.execute("""SELECT s.*, a.vehicle_id FROM shipments s
                LEFT JOIN fleet_assignments a ON s.id=a.shipment_id ORDER BY s.pickup_at, s.id""")]

    def create(self, values):
        payload = shipment_inputs(values)
        status = values.get("status", "Draft")
        if status not in ("Draft", "Planned"):
            raise ValueError("New shipments start as Draft or Planned.")
        identifier = uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO shipments VALUES (?, ?, ?, ?, 1, 1, NULL, ?)",
                       (identifier, status, payload["pickup_at"], json.dumps(payload), datetime.now(UTC).isoformat()))
        return self.get(identifier)

    def update(self, identifier, version, values=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            record = db.execute("SELECT * FROM shipments WHERE id = ?", (identifier,)).fetchone()
            if record is None:
                raise KeyError("Shipment not found.")
            current = self.row(record)
            if type(version) is not int or version != current["version"]:
                raise ShipmentConflict("Shipment changed. Reload it before editing.")
            old_status = current["status"]
            if old_status not in TRANSITIONS:
                raise ShipmentConflict("Delivered and cancelled shipments are closed.")
            payload = json.loads(record["payload"]) if values is None else shipment_inputs(values)
            status = "Cancelled" if values is None else values["status"]
            if values is not None and status not in TRANSITIONS[old_status]:
                raise ValueError(f"Status change from {old_status} is unavailable.")
            vehicle_id = assigned_id(db, identifier)
            if vehicle_id and status in ("Draft", *ACTIVE):
                check_assignment(db, get_vehicle(db, vehicle_id), payload, identifier, reserve=status in ACTIVE)
            changed = any(current[key] != payload[key] for key in PLANNING_FIELDS)
            db.execute("""UPDATE shipments SET status = ?, pickup_at = ?, payload = ?, version = version + 1,
                       planning_version = planning_version + ?, run_id = ?, updated_utc = ? WHERE id = ?""",
                       (status, payload["pickup_at"], json.dumps(payload), int(changed),
                        None if changed else current["run_id"], datetime.now(UTC).isoformat(), identifier))
        return self.get(identifier)

    def duplicate(self, identifier):
        values = self.get(identifier)
        # Local access evidence belongs to the original shipment.
        for name in ("pickup", "delivery"):
            values[name] = {"coordinates": values[name]["coordinates"], "access": "through"}
        return self.create({**values, "status": "Draft", "reference": values["reference"][:73] + " (copy)"})

    def link_run(self, identifier, planning_version, run_id):
        with self.connect() as db:
            return db.execute("""UPDATE shipments SET run_id = ? WHERE id = ? AND planning_version = ?
                              AND status NOT IN ('Cancelled', 'Delivered')""",
                              (run_id, identifier, planning_version)).rowcount == 1


def apply_shipment_to_plan(values, shipment):
    if shipment["status"] not in ("Draft", "Planned"):
        raise ShipmentConflict("Only draft or planned shipments can start a new comparison.")
    if any(timestamp(value) < timestamp(shipment["pickup_at"]) for value in values["departures"]):
        raise ValueError("Departures must follow the shipment's scheduled pickup.")
    if (timestamp(values["delivery_window"][0]) < timestamp(shipment["pickup_at"])
            or timestamp(values["delivery_window"][1]) > timestamp(shipment["deadline"])):
        raise ValueError("The comparison window must fit between shipment pickup and deadline.")
    if number(values["truck"]["weight_t"], "gross vehicle weight") * 1000 <= shipment["cargo_kg"]:
        raise ValueError("Gross vehicle weight must exceed cargo weight and include the truck and trailer.")
    return {**values, "pickup": shipment["pickup"], "delivery": shipment["delivery"],
            "costs": {**values["costs"], "revenue_cad": shipment["revenue_cad"]}}


def analysis_summary(report):
    if report is None:
        return None
    rows = report["comparisons"]
    verified = {(row["route"], row["departure_local"]) for row in report.get("verified_options", [])}
    checked = [row for row in rows if (row["route"], row["departure_local"]) in verified]
    row = next((row for row in checked if row["trade_off"] == "nondominated"), None) or (
        checked[0] if checked else next((row for row in rows if row["priority"] == "requires_review"
                                        and row["trade_off"] == "nondominated"), rows[0] if rows else None))
    fields = ("route", "departure_local", "road_status", "weather_flagged_km", "weather_coverage_pct",
              "weather_km_by_severity", "hazards", "weather_tier", "weather_fresh_until",
              "weather_missing_grid_fields",
              "total_cost_cad", "profit_cad")
    return {"run_id": report["run_id"], "started_utc": report["started_utc"], "verified": bool(checked),
            "favorable_windows": report.get("favorable_windows", []),
            "scenario": {key: row.get(key) for key in fields} if row else None}
