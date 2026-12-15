"""Local API for the existing trip engine and SQLite run history."""

import argparse
import asyncio
import json
import logging
import os
import re
import sqlite3
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from uuid import uuid4

import uvicorn
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .analysis import review_saved_weather
from .config import LOCAL, Config, timestamp
from .fuel import QUOTE_MAX_AGE, STATION_URL, FuelStore, compare_stop, get_profile, route_stations, save_profile
from .fleet import (FleetConflict, FleetStore, apply_vehicle_to_plan, check_assignment, conflicts,
                    fleet_metrics, maintenance_conflict, suitability)
from .pipeline import run
from .recommendations import STATES, assessment, reconcile, transition
from .shipments import ShipmentConflict, ShipmentStore, analysis_summary, apply_shipment_to_plan, local_to_iso
from .simulations import (ScenarioConflict, ScenarioStore, evaluate, recorded_vehicle,
                          scenario_inputs, snapshot)
from .weather_policy import severity_policy

STATIC = Path(__file__).with_name("static")
RUN_ID = re.compile(r"[a-f0-9]{32}")
MAX_REQUEST_BYTES = 24_000


def read_db(path: Path):
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return closing(connection)


def history_files(data: Path):
    return [path for path in sorted(data.glob("*.sqlite")) + sorted(data.glob("*/pilot.sqlite"))
            if path.is_file() and path.resolve().is_relative_to(data)]


def defaults():
    first = (datetime.now(UTC) + timedelta(hours=2)).replace(second=0, microsecond=0)
    times = [(first + timedelta(hours=h)).astimezone(LOCAL).strftime("%Y-%m-%dT%H:%M") for h in (0, 2, 5)]
    return {
        "pickup": {"coordinates": [-73.4279832, 45.5538582], "access": "through"},
        "delivery": {"coordinates": [-72.9788657, 45.6452753], "access": "through"},
        "truck": {"axles": 5, "length_m": 21.0, "width_m": 2.6, "height_m": 4.1, "weight_t": 35.0,
                  "max_axle_load_t": 9.0, "hazmat": False, "liters_per_100km": 35.0},
        "costs": {"revenue_cad": 400.0, "labor_cad_per_hour": 40.0, "nonfuel_cad_per_km": 0.35,
                  "fixed_trip_cad": 30.0, "diesel_fallback_cad_per_l": None, "company_diesel_cad_per_l": None,
                  "company_diesel_source": None, "use_public_diesel_benchmark": False},
        "departures": times[:2], "delivery_window": [times[0], times[2]],
        "eta_buffer_minutes": 15, "pre_departure_stop_minutes": 0,
        "weather_severity": severity_policy({}),
    }


async def read_inputs(request):
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, "Write requests must come from the local application.")
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Expected JSON inputs.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_REQUEST_BYTES:
            raise HTTPException(413, "Inputs exceed the local request limit.")
    try:
        result = json.loads(body)
        if not isinstance(result, dict):
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(422, "Expected a JSON object.") from None
    return result


def get_history(data):
    data = data.resolve()
    items = {}
    for path in history_files(data):
        try:
            with read_db(path) as db:
                for row in db.execute("""
                    SELECT r.id, r.started_utc, r.status,
                           (SELECT count(*) FROM comparisons c WHERE c.run_id = r.id) AS comparisons
                    FROM runs r WHERE r.summary_json IS NOT NULL
                    ORDER BY r.started_utc DESC LIMIT 50
                """):
                    items.setdefault(row["id"], dict(row, database=path.relative_to(data).as_posix()))
        except sqlite3.DatabaseError:
            continue
    return sorted(items.values(), key=lambda item: item["started_utc"], reverse=True)[:50]


def get_evidence(data, run_id):
    if not RUN_ID.fullmatch(run_id):
        return None
    data = data.resolve()
    for path in history_files(data):
        try:
            with read_db(path) as db:
                row = db.execute("""
                    SELECT started_utc, summary_json FROM runs
                    WHERE id = ? AND summary_json IS NOT NULL
                """, (run_id,)).fetchone()
                if not row:
                    continue
                routes = [
                    {"id": match["candidate"], "geometry": json.loads(match["geometry_json"]),
                     "snapshot_id": match["snapshot_id"], "distance_m": match["meters"],
                     "duration_s": match["seconds"], "timing": match["timing_method"]}
                    for match in db.execute("SELECT * FROM route_candidates WHERE run_id = ? ORDER BY candidate", (run_id,))
                ]
                comparisons = [json.loads(item[0]) for item in db.execute("""
                    SELECT evidence_json FROM comparisons WHERE run_id = ?
                    ORDER BY departure_local, candidate
                """, (run_id,))]
                summary = json.loads(row["summary_json"])
                return review_saved_weather({**summary, "run_id": run_id, "started_utc": row["started_utc"],
                                             "routes": routes, "comparisons": comparisons,
                                             "database": path.relative_to(data).as_posix()})
        except sqlite3.DatabaseError:
            continue
    return None


def create_app(data: Path, *, public_host: str | None = None) -> FastAPI:
    data = data.resolve()
    @asynccontextmanager
    async def lifespan(_):
        stop = asyncio.Event()

        async def assess_regularly():
            while not stop.is_set():
                try:
                    await asyncio.to_thread(recommendations)
                except (sqlite3.Error, ValueError, KeyError, TypeError):
                    logging.getLogger(__name__).warning("Proactive assessment failed. The next cycle will retry.")
                try:
                    await asyncio.wait_for(stop.wait(), timeout=60)
                except TimeoutError:
                    pass

        worker = None if public_host else asyncio.create_task(assess_regularly())
        try:
            yield
        finally:
            stop.set()
            if worker:
                await worker

    app = FastAPI(title="FreightIntel", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[public_host] if public_host else
                       ["127.0.0.1", "localhost", "testserver"])
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")
    jobs = {}
    lock = Lock()
    assessment_lock = Lock()
    shipments = ShipmentStore(data / "web.sqlite")
    fleet = FleetStore(shipments.connect, local_to_iso)
    fuel = FuelStore(shipments.connect)
    simulations = ScenarioStore(shipments.connect)
    fuel_refresh_lock = Lock()

    def shipment_operation(operation, *args):
        try:
            return operation(*args)
        except (ShipmentConflict, FleetConflict, ScenarioConflict) as exc:
            raise HTTPException(409, str(exc)) from None
        except KeyError as exc:
            if exc.args in (("Shipment not found.",), ("Vehicle not found.",), ("Scenario not found.",)):
                raise HTTPException(404, exc.args[0]) from None
            raise HTTPException(422, f"Missing input: {exc}") from None
        except (ValueError, TypeError, AttributeError, OverflowError) as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/bootstrap")
    def bootstrap():
        return {"runs": get_history(data), "defaults": defaults(),
                "live_available": not public_host and bool(os.environ.get("ORS_API_KEY", "").strip()),
                "public_demo": bool(public_host)}

    def shipment_records():
        records = shipments.list()
        return [dict(record, analysis=analysis_summary(get_evidence(data, record["run_id"]))
                     if record["run_id"] else None) for record in records]

    @app.get("/api/shipments")
    def shipment_list():
        records = shipment_records()
        vehicles = {vehicle["id"]: vehicle for vehicle in fleet.list()}
        now = datetime.now(UTC)
        for record in records:
            vehicle = vehicles.get(record["vehicle_id"])
            if vehicle:
                record["vehicle"] = {"id": vehicle["id"], "unit": vehicle["unit"], "version": vehicle["version"]}
                record["vehicle_suitability"] = suitability(vehicle, (record["analysis"] or {}).get("scenario"), now)
        return records

    @app.get("/api/fleet")
    def fleet_list():
        records, now = shipment_records(), datetime.now(UTC)
        vehicles = fleet.list()
        for vehicle in vehicles:
            vehicle["metrics"] = fleet_metrics(vehicle["id"], records, now)
            vehicle["assignments"] = [
                {"id": record["id"], "reference": record["reference"], "status": record["status"],
                 "pickup_at": record["pickup_at"], "deadline": record["deadline"],
                 "suitability": suitability(vehicle, (record["analysis"] or {}).get("scenario"), now)}
                for record in records if record["vehicle_id"] == vehicle["id"]
            ]
            instant = now.isoformat()
            if vehicle["archived"]:
                current = "Archived"
            elif vehicle["availability"] == "Unavailable":
                current = "Unavailable"
            elif any(not m["completed"] and m["starts"] <= instant < m["ends"] for m in vehicle["maintenance"]):
                current = "In maintenance window"
            elif any(a["status"] in ("Planned", "In Transit") and a["pickup_at"] <= instant < a["deadline"]
                     for a in vehicle["assignments"]):
                current = "Reserved now"
            else:
                current = "Available"
            vehicle["current_availability"] = current
        return vehicles

    def simulation_vehicle(identifier):
        vehicle = shipment_operation(fleet.get, identifier)
        with shipments.connect() as db:
            return recorded_vehicle(vehicle, get_profile(db, identifier))

    def simulation_base(values, now):
        shipment_id, run_id = values.get("shipment_id"), values.get("run_id")
        if not shipment_id and not run_id:
            raise ValueError("Choose a shipment or a saved trip as the baseline.")
        if (shipment_id and not isinstance(shipment_id, str)) or (run_id and not isinstance(run_id, str)):
            raise ValueError("Invalid baseline identifier.")
        shipment = shipments.get(shipment_id) if shipment_id else None
        linked = shipment["run_id"] if shipment else None
        if shipment and "expected_shipment_version" in values and (
                shipment["version"] != values["expected_shipment_version"] or linked != values.get("expected_shipment_run")):
            raise ScenarioConflict("The shipment changed after preview. Choose its baseline again.")
        source = run_id or linked
        report = get_evidence(data, source) if source else None
        if run_id and report is None:
            raise ValueError("Saved trip evidence is unavailable.")
        route_source_only = bool(shipment and report and source != linked)
        if route_source_only:
            endpoints = report.get("corridor") or {}
            if any(tuple(endpoints.get(field, ())) != tuple(shipment[stop]["coordinates"])
                   for field, stop in (("origin_lon_lat", "pickup"), ("destination_lon_lat", "delivery"))):
                raise ValueError("Supplementary trip evidence must match both shipment coordinates exactly.")
            if values.get("route") is not None or values.get("departure") is not None:
                raise ValueError("Choose supplementary route and departure within the simulation.")
        vehicle = simulation_vehicle(shipment["vehicle_id"]) if shipment and shipment["vehicle_id"] else None
        return snapshot(report, now, shipment, vehicle, values.get("route"), values.get("departure"), route_source_only)

    def simulation_details(record):
        return {**record, "result": evaluate(record["baseline"], record["overrides"],
                                           record["vehicle_override"], datetime.now(UTC))}

    def simulation_values(values):
        values = dict(values)
        for field in ("departure_local", "delivery_start", "delivery_end"):
            if values.get(field):
                values[field] = local_to_iso(values[field])
        return scenario_inputs(values)

    def capture_simulation_vehicle(values, previous=None):
        identifier = values.get("vehicle_id")
        if identifier is not None and not isinstance(identifier, str):
            raise ValueError("Choose a fleet vehicle or use the baseline vehicle.")
        if previous and identifier == previous["id"]:
            return dict(previous)
        return simulation_vehicle(identifier) if identifier else None

    def check_simulation_vehicle(base, overrides, vehicle, now):
        result = evaluate(base, overrides, vehicle, now)
        if not vehicle:
            return
        start, end = result["departure_local"], result["arrival_latest_local"]
        if not start or not end:
            vehicle["schedule_at_save"] = "Schedule fit unknown without a modeled passage."
            return
        start, end = timestamp(start).isoformat(), timestamp(end).isoformat()
        with shipments.connect() as db:
            overlap = conflicts(db, vehicle["id"], start, end, base["shipment_id"] or "")
            service = maintenance_conflict(db, vehicle["id"], start, end)
        vehicle["schedule_at_save"] = (
            "Recorded reservation overlaps this modeled passage." if overlap else
            "Recorded maintenance overlaps this modeled passage." if service else
            "No recorded reservation or maintenance overlapped the modeled passage at save time."
        )
        vehicle["schedule_checked_utc"] = now.isoformat()

    @app.get("/api/simulations")
    def simulation_list():
        return simulations.list()

    @app.get("/api/simulations/{identifier}")
    def simulation_get(identifier: str):
        return shipment_operation(simulation_details, shipment_operation(simulations.get, identifier))

    @app.post("/api/simulations/baseline")
    async def simulation_preview(request: Request):
        values = await read_inputs(request)
        return shipment_operation(simulation_base, values, datetime.now(UTC))

    @app.post("/api/simulations", status_code=201)
    async def simulation_create(request: Request):
        values = await read_inputs(request)
        now = datetime.now(UTC)
        baseline = shipment_operation(simulation_base, values["baseline"], now) if "baseline" in values else None
        if baseline is None:
            raise HTTPException(422, "Choose baseline evidence before saving a scenario.")
        name, overrides = shipment_operation(simulation_values, values)
        vehicle = shipment_operation(capture_simulation_vehicle, values)
        shipment_operation(check_simulation_vehicle, baseline, overrides, vehicle, now)
        return simulation_details(simulations.create(name, baseline, overrides, vehicle, now))

    @app.put("/api/simulations/{identifier}")
    async def simulation_update(identifier: str, request: Request):
        values = await read_inputs(request)
        now = datetime.now(UTC)
        previous = shipment_operation(simulations.get, identifier)
        name, overrides = shipment_operation(simulation_values, values)
        vehicle = shipment_operation(capture_simulation_vehicle, values, previous["vehicle_override"])
        base = previous["baseline"]
        shipment_operation(check_simulation_vehicle, base, overrides, vehicle, now)
        return simulation_details(shipment_operation(simulations.update, identifier, values.get("version"),
                                                      name, base, overrides, vehicle, now))

    @app.post("/api/simulations/{identifier}/duplicate", status_code=201)
    async def simulation_duplicate(identifier: str, request: Request):
        await read_inputs(request)
        previous = shipment_operation(simulations.get, identifier)
        return simulation_details(simulations.create(previous["name"][:93] + " (copy)", previous["baseline"],
                                     previous["overrides"], previous["vehicle_override"], datetime.now(UTC)))

    @app.get("/api/fuel/resources")
    def fuel_resources():
        return {**fuel.resources(datetime.now(UTC)), "refresh_available": not public_host}

    def refresh_fuel_resources():
        with fuel_refresh_lock:
            return fuel.resources(datetime.now(UTC), refresh=True)

    @app.post("/api/fuel/resources")
    async def update_fuel_resources(request: Request):
        if public_host:
            raise HTTPException(403, "Public price refresh is disabled in the hosted demo.")
        await read_inputs(request)
        return await asyncio.to_thread(refresh_fuel_resources)

    @app.get("/api/fleet/{vehicle_id}/fuel")
    def vehicle_fuel(vehicle_id: str):
        shipment_operation(fleet.get, vehicle_id)
        with shipments.connect() as db:
            return get_profile(db, vehicle_id)

    @app.put("/api/fleet/{vehicle_id}/fuel")
    async def update_vehicle_fuel(vehicle_id: str, request: Request):
        values = await read_inputs(request)
        if values.get("level_l") is not None:
            values["observed_at"] = shipment_operation(local_to_iso, values.get("observed_at"))
        vehicle = shipment_operation(fleet.get, vehicle_id)
        with shipments.connect() as db:
            return shipment_operation(save_profile, db, vehicle, values, datetime.now(UTC))

    def fuel_evidence(run_id, route, departure):
        report = get_evidence(data, run_id)
        if not report:
            raise HTTPException(404, "Run not found.")
        row = next((item for item in report["comparisons"] if item["route"] == route
                    and item["departure_local"] == departure), None)
        candidate = next((item for item in report["routes"] if item["id"] == route), None)
        if not row or not candidate:
            raise HTTPException(404, "Trip scenario not found.")
        return report, row, candidate

    @app.get("/api/fuel/scenarios")
    def fuel_scenarios(run_id: str, route: int, departure: str):
        report, row, candidate = fuel_evidence(run_id, route, departure)
        now = datetime.now(UTC)
        resources = fuel.resources(now)
        stations = route_stations({"geometry": candidate["geometry"]}, resources["stations"], row["distance_km"])
        return {"stations": stations, "station_source": resources["sources"]["stations"],
                "scenarios": fuel.list_scenarios(run_id, route, departure),
                "vehicle": (report.get("inputs") or {}).get("vehicle_context"), "diesel": report.get("diesel")}

    @app.post("/api/fuel/scenarios", status_code=201)
    async def create_fuel_scenario(request: Request):
        values = await read_inputs(request)
        if (not isinstance(values.get("run_id"), str) or type(values.get("route")) is not int
                or not isinstance(values.get("departure"), str)):
            raise HTTPException(422, "Choose a saved route and departure.")
        run_id, route, departure = (values[key] for key in ("run_id", "route", "departure"))
        report, row, candidate = fuel_evidence(run_id, route, departure)
        inputs = report.get("inputs") or {}
        if not all(key in inputs for key in ("delivery_end", "truck", "costs")):
            raise HTTPException(422, "This saved route lacks the inputs needed for a fuel comparison.")
        now = datetime.now(UTC)
        resources = fuel.resources(now)
        station = None
        if values.get("station_id"):
            stations = route_stations({"geometry": candidate["geometry"]}, resources["stations"], row["distance_km"])
            station = next((item for item in stations if item["id"] == values["station_id"]), None)
            if not station:
                raise HTTPException(422, "Choose a station near this route or enter a stop manually.")
        vehicle = inputs.get("vehicle_context")
        profile = None
        if vehicle:
            with shipments.connect() as db:
                profile = get_profile(db, vehicle["id"])
        elif values.get("vehicle_id"):
            vehicle = shipment_operation(fleet.get, values["vehicle_id"])
            if vehicle["fuel_type"] != "Diesel":
                raise HTTPException(422, "Select a diesel vehicle.")
            with shipments.connect() as db:
                profile = get_profile(db, vehicle["id"])
        if values.get("reference_kind") == "regional":
            region = next((item for item in resources["regional"] if item["code"] == values.get("region")
                           and item["status"] == "published"), None)
            if not region:
                raise HTTPException(422, "No recent published price for this region. Enter a labeled assumption.")
            values.update(reference_price=region["latest"]["cad_per_l"],
                          reference_source=region["latest"]["source"], reference_observed_on=region["latest"]["date"])
        elif values.get("reference_kind") == "company":
            historical = report.get("diesel") or {}
            if values.get("reference_price") is not None:
                source = values.get("company_ref_source")
            elif profile and profile.get("company_price") is not None:
                values["reference_price"] = profile["company_price"]
                source = profile.get("company_price_source")
            elif historical.get("kind") == "company_reported":
                values["reference_price"] = historical["cad_per_l"]
                source = historical.get("source")
            else:
                raise HTTPException(422, "Enter a company diesel price or save one for this vehicle.")
            if not isinstance(source, str) or not source.strip() or len(source.strip()) > 250:
                raise HTTPException(422, "Provide a source for the company reference price.")
            values.update(reference_source=source.strip(), reference_observed_on=None)
        elif values.get("reference_kind") == "assumption":
            values.update(reference_source="User-configured reference price", reference_observed_on=None)
        else:
            raise HTTPException(422, "Select a company price, optional regional benchmark or a reference price assumption.")
        if values.get("price_kind") == "published station price":
            if (not station or station["posted_price_cad_per_l"] is None
                    or now - timestamp(station["published_utc"]) >= QUOTE_MAX_AGE):
                raise HTTPException(422, "No recent posted diesel price for this station. Enter your actual quote or a labeled assumption.")
            values.update(station_price=station["posted_price_cad_per_l"],
                          quote_at=station["published_utc"], price_source=STATION_URL)
        elif values.get("quote_at"):
            values["quote_at"] = shipment_operation(local_to_iso, values["quote_at"])
        result = shipment_operation(compare_stop, row, inputs, vehicle, profile, station, values, now)
        result["station_source"] = resources["sources"]["stations"] if station else None
        result["vehicle_id"] = vehicle["id"] if vehicle else None
        result["reference_kind"] = values["reference_kind"]
        if vehicle and not inputs.get("vehicle_context"):
            result["gaps"].append("The saved route was checked for its original truck profile. The selected unit supplies tank and fuel readings only.")
        return fuel.add_scenario(run_id, row, result, now)

    @app.get("/api/recommendations")
    def recommendations():
        with assessment_lock, shipments.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = datetime.now(UTC)
            records = shipments.list(db)
            vehicles = fleet.list(db)
            reports = {run_id: get_evidence(data, run_id) for run_id in
                       {row["run_id"] for row in records if row["run_id"] and
                        row["status"] not in {"Delivered", "Cancelled"}}}
            for record in records:
                record["analysis"] = analysis_summary(reports.get(record["run_id"]))
            return reconcile(db, assessment(db, records, vehicles, reports, now), now)

    @app.put("/api/recommendations/{identifier}")
    async def update_recommendation(identifier: int, request: Request):
        values = await read_inputs(request)
        state = values.get("state")
        if not isinstance(state, str) or state not in STATES:
            raise HTTPException(422, "Choose a recommendation state.")
        with shipments.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                transition(db, identifier, state, datetime.now(UTC))
            except KeyError as exc:
                raise HTTPException(404, exc.args[0]) from None
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
        return {"ok": True}

    @app.post("/api/fleet", status_code=201)
    async def create_vehicle(request: Request):
        return shipment_operation(fleet.create, await read_inputs(request))

    @app.put("/api/fleet/{vehicle_id}")
    async def update_vehicle(vehicle_id: str, request: Request):
        values = await read_inputs(request)
        return shipment_operation(fleet.update, vehicle_id, values.get("version"), values)

    @app.post("/api/fleet/{vehicle_id}/duplicate", status_code=201)
    async def duplicate_vehicle(vehicle_id: str, request: Request):
        await read_inputs(request)
        return shipment_operation(fleet.duplicate, vehicle_id)

    @app.post("/api/fleet/{vehicle_id}/archive")
    async def archive_vehicle(vehicle_id: str, request: Request):
        values = await read_inputs(request)
        return shipment_operation(fleet.update, vehicle_id, values.get("version"))

    @app.post("/api/fleet/{vehicle_id}/maintenance", status_code=201)
    async def add_maintenance(vehicle_id: str, request: Request):
        shipment_operation(fleet.add_maintenance, vehicle_id, await read_inputs(request))
        return {"ok": True}

    @app.post("/api/fleet/{vehicle_id}/maintenance/{record_id}/complete")
    async def complete_maintenance(vehicle_id: str, record_id: str, request: Request):
        await read_inputs(request)
        shipment_operation(fleet.close_maintenance, vehicle_id, record_id)
        return {"ok": True}

    @app.post("/api/fleet/{vehicle_id}/maintenance/{record_id}/cancel")
    async def cancel_maintenance(vehicle_id: str, record_id: str, request: Request):
        await read_inputs(request)
        shipment_operation(fleet.close_maintenance, vehicle_id, record_id, True)
        return {"ok": True}

    @app.post("/api/fleet/{vehicle_id}/odometer", status_code=201)
    async def add_odometer(vehicle_id: str, request: Request):
        shipment_operation(fleet.log_odometer, vehicle_id, await read_inputs(request))
        return {"ok": True}

    @app.put("/api/shipments/{shipment_id}/vehicle")
    async def assign_vehicle(shipment_id: str, request: Request):
        values = await read_inputs(request)
        if "vehicle_id" not in values or (values["vehicle_id"] is not None
                                         and not isinstance(values["vehicle_id"], str)):
            raise HTTPException(422, "Provide a vehicle identifier or null to remove assignment.")
        shipment_operation(fleet.assign, shipment_id, values["vehicle_id"], values.get("version"))
        return shipment_operation(shipments.get, shipment_id)

    @app.post("/api/shipments", status_code=201)
    async def create_shipment(request: Request):
        return shipment_operation(shipments.create, await read_inputs(request))

    @app.put("/api/shipments/{shipment_id}")
    async def update_shipment(shipment_id: str, request: Request):
        values = await read_inputs(request)
        return shipment_operation(shipments.update, shipment_id, values.get("version"), values)

    @app.post("/api/shipments/{shipment_id}/duplicate", status_code=201)
    async def duplicate_shipment(shipment_id: str, request: Request):
        await read_inputs(request)
        return shipment_operation(shipments.duplicate, shipment_id)

    @app.post("/api/shipments/{shipment_id}/cancel")
    async def cancel_shipment(shipment_id: str, request: Request):
        values = await read_inputs(request)
        return shipment_operation(shipments.update, shipment_id, values.get("version"))

    @app.get("/api/runs/{run_id}")
    def evidence(run_id: str):
        result = get_evidence(data, run_id)
        if result is None:
            raise HTTPException(404, "Run not found.")
        return result

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        with lock:
            if job_id not in jobs:
                raise HTTPException(404, "This run status is unavailable. Check Run history for a saved result before retrying.")
            return jobs[job_id].copy()

    def execute_job(job_id, config, key, now, shipment):
        def progress(stage):
            with lock:
                jobs[job_id]["stage"] = stage

        try:
            report = run(config, data / "web.sqlite", data / "web-reports", key, now, progress=progress)
            result = {"status": "complete", "run_id": report["run_id"]}
        except Exception:
            result = {"status": "failed", "message": "The comparison stopped before a result could be confirmed. Check Run history, then review the trip inputs before retrying."}
        if shipment and result["status"] == "complete":
            try:
                result["shipment_linked"] = shipments.link_run(
                    shipment["id"], shipment["planning_version"], report["run_id"]
                )
            except sqlite3.Error:
                result["shipment_linked"] = False
        with lock:
            jobs[job_id] = result

    @app.post("/api/runs", status_code=202)
    async def start_run(request: Request, background: BackgroundTasks):
        if public_host:
            raise HTTPException(403, "The hosted demo uses archived routing evidence.")
        values = await read_inputs(request)
        key = os.environ.get("ORS_API_KEY", "").strip()
        if not key:
            raise HTTPException(503, "Set ORS_API_KEY in the server environment to run a live comparison.")
        shipment = None
        vehicle = None
        try:
            if (any(not isinstance(values.get(field), list) for field in ("departures", "delivery_window"))
                    or len(values["delivery_window"]) != 2):
                raise ValueError("Provide departure times and a delivery window.")
            for field in ("departures", "delivery_window"):
                try:
                    values[field] = [local_to_iso(value) for value in values[field]]
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Check {field.replace('_', ' ')}. {exc}") from None
            now = datetime.now(UTC)
            if values.get("shipment_id"):
                shipment = shipment_operation(shipments.get, values["shipment_id"])
                if shipment["planning_version"] != values.get("shipment_planning_version"):
                    raise ShipmentConflict("Shipment planning inputs changed. Reopen it from Shipments.")
            vehicle_id = shipment["vehicle_id"] if shipment else values.get("vehicle_id")
            if shipment and values.get("vehicle_id") != vehicle_id:
                raise FleetConflict("Shipment vehicle changed. Reopen the planner.")
            if vehicle_id:
                vehicle = shipment_operation(fleet.get, vehicle_id)
                if values.get("vehicle_version") != vehicle["version"] or values.get("vehicle_id") != vehicle_id:
                    raise FleetConflict("Assigned vehicle changed. Reopen the planner to refresh its specifications.")
                if shipment:
                    with shipments.connect() as db:
                        check_assignment(db, vehicle, shipment, shipment["id"])
                        profile = get_profile(db, vehicle_id)
                else:
                    start = min(values["departures"])
                    end = values["delivery_window"][1]
                    with shipments.connect() as db:
                        if conflicts(db, vehicle_id, start, end) or maintenance_conflict(db, vehicle_id, start, end):
                            raise FleetConflict("Vehicle has a reservation or maintenance during this comparison window.")
                    profile = get_profile(db, vehicle_id)
                values = apply_vehicle_to_plan(values, vehicle, shipment["cargo_kg"] if shipment else values.get("vehicle_cargo_kg", 0))
                if profile:
                    if profile.get("consumption_l_100km") is not None:
                        values["truck"]["liters_per_100km"] = profile["consumption_l_100km"]
                    if values["costs"].get("company_diesel_cad_per_l") is None and profile.get("company_price") is not None:
                        values["costs"].update(company_diesel_cad_per_l=profile["company_price"],
                                               company_diesel_source=profile["company_price_source"])
            if shipment:
                values = apply_shipment_to_plan(values, shipment)
            config = Config.from_dict(values, now)
            if vehicle:
                config = replace(config, vehicle_context={k: vehicle[k] for k in
                    ("id", "unit", "version", "archived", "availability", "winter_equipment", "weight_notes",
                     "tare_kg", "max_gross_kg", "max_payload_kg", "tank_l", "fuel_type", "axle_layout")})
        except (ShipmentConflict, FleetConflict) as exc:
            raise HTTPException(409, str(exc)) from None
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            raise HTTPException(422, str(exc)) from None
        with lock:
            if any(value["status"] == "running" for value in jobs.values()):
                raise HTTPException(409, "Another comparison is running.")
            if len(jobs) >= 30:
                del jobs[next(iter(jobs))]
            job_id = uuid4().hex
            jobs[job_id] = {"status": "running", "stage": "starting"}
        background.add_task(execute_job, job_id, config, key, now, shipment)
        return {"job_id": job_id}

    return app


def main():
    parser = argparse.ArgumentParser(description="Run the local FreightIntel application.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    uvicorn.run(create_app(args.data), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
