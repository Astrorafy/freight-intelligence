"""Create a separate keyless portfolio demonstration from packaged public evidence."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from .analysis import estimate_trip_costs, prioritize, review_saved_weather
from .fleet import FleetStore
from .fuel import FuelStore, save_profile
from .pipeline import SCHEMA, encode
from .shipments import ShipmentStore, local_to_iso

PRICE = 1.82
RATES = {"revenue_cad": 440, "labor_cad_per_hour": 41, "nonfuel_cad_per_km": .47, "fixed_trip_cad": 28}
VEHICLE = {
    "unit": "DEMO-05", "manufacturer": "Freightliner", "model": "Cascadia", "vehicle_type": "Tractor-trailer",
    "year": 2021, "axles": 5, "length_m": 21, "width_m": 2.6, "height_m": 4.1, "tare_kg": 15_000,
    "max_payload_kg": 23_000, "max_gross_kg": 38_000, "max_axle_load_t": 9, "fuel_type": "Diesel",
    "tank_l": 450, "liters_per_100km": 35, "labor_cad_per_hour": 41, "nonfuel_cad_per_km": .35,
    "maintenance_cad_per_km": .12, "fixed_trip_cad": 28, "availability": "Available",
    "winter_equipment": "Confirmed",
}


def seed_archive(directory):
    archive = json.loads(files("freight_intelligence").joinpath("demo_data/pilot-archive.json").read_text("utf-8"))
    original = archive["original_run_id"]
    run_id = uuid5(NAMESPACE_URL, f"freight-intelligence/archive/{original}").hex
    inputs = {**archive["inputs"], "costs": RATES, "vehicle_context": None}
    routes = archive["routes"]
    rows = archive["comparisons"]
    for row in rows:
        route = next(route for route in routes if route["id"] == row["route"])
        minutes = route["duration_s"] / 60 + inputs["stop_minutes"]
        row.update(estimate_trip_costs(route["distance_m"] / 1000, minutes, inputs["truck"]["liters_per_100km"],
                                       PRICE, RATES))
        row.update(road_status="review", network_overlap_pct=None, restrictions=[], warnings=[],
                   gaps=["Road screening was unavailable in the archived replay. Forecast timestamps are historical."])
    rows = prioritize(review_saved_weather({"comparisons": rows})["comparisons"])
    report = {
        "archived_demo": True, "archive_run_id": original, "corridor": archive["corridor"], "inputs": inputs,
        "status": "compared", "verified_options": [], "favorable_windows": [], "routing_attempts": [],
        "weather_severity_policy": archive["weather_severity_policy"],
        "source_snapshots": {"archive_manifest": [1]},
        "sources": {"routing": "© openrouteservice by HeiGIT | Map data © OpenStreetMap contributors",
                    "weather": "Environment and Climate Change Canada (MSC GeoMet)"},
        "diesel": {"kind": "company_reported", "cad_per_l": PRICE, "source": "Fictional demo company price"},
        "issues": ["Historical route and weather excerpts with fictional company economics.",
                   "No verified option. Road screening was unavailable in the archived replay."],
    }
    with closing(sqlite3.connect(directory / "pilot.sqlite")) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        with db:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?)", (run_id, archive["started_utc"], encode(inputs),
                                                            "compared", encode(report)))
            db.execute("""INSERT INTO snapshots(id,run_id,source,url,fetched_utc,error) VALUES (1,?,?,?,?,?)""",
                       (run_id, "archived_excerpt", "https://account.heigit.org/info/tos", archive["started_utc"],
                        "Packaged derived excerpt. No raw provider response is included."))
            db.executemany("INSERT INTO route_candidates VALUES(?,?,?,?,?,?,?)",
                           [(run_id, item["id"], 1, encode(item["geometry"]), item["distance_m"],
                             item["duration_s"], item["timing"]) for item in routes])
            db.executemany("INSERT INTO comparisons VALUES(?,?,?,?,?,?,?,?)",
                           [(run_id, row["route"], row["departure_local"], row["road_status"], row["delivery_status"],
                             row["profit_cad"], row["weather_coverage_pct"], encode(row)) for row in rows])
    return archive["corridor"]


def create_demo(directory: Path, now=None):
    """Require a new directory so the demo cannot replace operational data."""
    now = now or datetime.now(UTC)
    directory.mkdir(parents=True, exist_ok=False)
    corridor = seed_archive(directory)
    shipments = ShipmentStore(directory / "web.sqlite")
    fleet = FleetStore(shipments.connect, local_to_iso)
    unit = fleet.create(VEHICLE)
    schedule = {"pickup_label": "Demo industrial pickup", "delivery_label": "Demo industrial delivery",
                "pickup": {"coordinates": corridor["origin_lon_lat"]},
                "delivery": {"coordinates": corridor["destination_lon_lat"]}}
    for index, cargo, revenue in ((1, 11_500, 440), (2, 8_200, 365)):
        start = now + timedelta(hours=index * 3)
        shipment = shipments.create({
            **schedule, "reference": f"DEMO-{index:03d}", "customer": "Example Freight Customer",
            "status": "Planned" if index == 1 else "Draft", "cargo_kg": cargo, "revenue_cad": revenue,
            "pickup_at": start.isoformat(), "deadline": (start + timedelta(hours=3)).isoformat(),
        })
        if index == 1:
            fleet.assign(shipment["id"], unit["id"], shipment["version"])
    FuelStore(shipments.connect)
    with shipments.connect() as db:
        save_profile(db, unit, {"reserve_l": 25, "level_l": 115, "source": "Manual estimate",
                                "observed_at": now.isoformat(), "company_price": PRICE,
                                "company_price_source": "Fictional demo company price",
                                "consumption_l_100km": 35}, now)


def main():
    parser = argparse.ArgumentParser(description="Initialize a new keyless Freight Intelligence demo directory.")
    parser.add_argument("--data", type=Path, default=Path("data/demo"))
    args = parser.parse_args()
    try:
        create_demo(args.data)
    except FileExistsError:
        parser.error("Demo directory already exists. Choose a new directory to preserve existing records.")
    print(f"Demo initialized in {args.data}. Run the web app with --data pointing to this directory.")


if __name__ == "__main__":
    main()
