"""Fetch real pilot inputs, persist their lineage and produce a comparison."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from shapely.affinity import scale
from shapely.geometry import Point, mapping
from shapely.ops import substring, unary_union

from .analysis import (LONGITUDE_SCALE, METERS_PER_DEGREE, compare, match_roads, project,
                       departure_windows, prioritize, road_geometries, routes_from, weather_exposure, weather_sites)
from .config import DESTINATION, LOCAL, ORIGIN, Config, timestamp
from .providers import ProviderError, Providers
from .fleet import suitability
from .forecast import GRID_MAX_AGE, GRID_START, ForecastCache, GridForecast, grid_point, six_hour_ends

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, started_utc TEXT NOT NULL, config_json TEXT NOT NULL,
    status TEXT NOT NULL, summary_json TEXT
);
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
    source TEXT NOT NULL, url TEXT NOT NULL, fetched_utc TEXT NOT NULL,
    http_status INTEGER, sha256 TEXT, body BLOB, error TEXT
);
CREATE TABLE IF NOT EXISTS route_candidates (
    run_id TEXT NOT NULL REFERENCES runs(id), candidate INTEGER NOT NULL,
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id), geometry_json TEXT NOT NULL,
    meters REAL NOT NULL, seconds REAL NOT NULL, timing_method TEXT NOT NULL,
    PRIMARY KEY (run_id, candidate)
);
CREATE TABLE IF NOT EXISTS comparisons (
    run_id TEXT NOT NULL, candidate INTEGER NOT NULL, departure_local TEXT NOT NULL,
    road_status TEXT NOT NULL, delivery_status TEXT NOT NULL, profit_cad REAL,
    weather_coverage_pct REAL NOT NULL, evidence_json TEXT NOT NULL,
    PRIMARY KEY (run_id, candidate, departure_local),
    FOREIGN KEY (run_id, candidate) REFERENCES route_candidates(run_id, candidate)
);
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=str)


def corridor_bounds(routes, padding, endpoints=(ORIGIN, DESTINATION)):
    bounds = [
        route.feature["geometry"]["coordinates"] for route in routes
    ] or [endpoints]
    x, y = zip(*[point[:2] for candidate in bounds for point in candidate])
    return min(x) - padding, min(y) - padding, max(x) + padding, max(y) + padding


def trucking_boxes(routes, endpoints=(ORIGIN, DESTINATION)):
    if not routes:
        return [corridor_bounds([], .007, endpoints)]
    boxes = []
    for route in routes:
        for start in range(0, int(route.line.length) + 1, 8000):
            piece = substring(route.line, start, min(start + 8000, route.line.length))
            geometry = scale(piece, xfact=1 / LONGITUDE_SCALE, yfact=1 / METERS_PER_DEGREE, origin=ORIGIN)
            gap = .002
            west, south, east, north = geometry.bounds
            boxes.append((west - gap, south - gap, east + gap, north + gap))
    return boxes


def read_roads(provider, routes, endpoints, issues):
    data, coverage, snapshots = {}, {}, {}
    for layer, boxes in (
        ("aq_camion", trucking_boxes(routes, endpoints)),
        ("evenements", [corridor_bounds(routes, .007, endpoints)]),
    ):
        batch = provider.road_features(layer, boxes)
        snapshots[layer] = batch.snapshots
        data[layer], invalid = road_geometries(batch.features, warning=layer == "evenements")
        complete = not batch.issues and not invalid and (bool(batch.features) or layer == "evenements")
        coverage[layer] = {
            "status": "complete" if complete else "partial" if data[layer] else "unavailable",
            "records": len(batch.features), "invalid_geometries": invalid,
            "tiles_completed": batch.tiles_completed, "logical_requests": batch.requests,
            "body_bytes": batch.body_bytes,
        }
        issues.extend(batch.issues)
        if invalid or (not batch.features and layer == "aq_camion"):
            issues.append(f"{layer}: {invalid} invalid geometries and {len(batch.features)} records returned.")
    return data, coverage, snapshots


def avoidance_polygon(blocked, endpoints):
    area = unary_union([line.buffer(12) for line in blocked.values()]).simplify(1, preserve_topology=True)
    if any(area.covers(project(Point(point))) for point in endpoints):
        raise ProviderError("A stop is inside a restricted-road avoidance area. Verify its access or use its lawful truck entrance.")
    parts = list(area.geoms) if area.geom_type == "MultiPolygon" else [area]
    if (area.is_empty or area.area > 200_000_000
        or any(max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]) > 20_000 for p in parts)):
        raise ProviderError("Restriction avoidance geometry exceeds the hosted API limits.")
    return mapping(scale(area, xfact=1 / LONGITUDE_SCALE, yfact=1 / METERS_PER_DEGREE, origin=ORIGIN))


def search_routes(provider, config, key, issues):
    stops = (config.pickup, config.delivery)
    endpoints = tuple(stop.coordinates for stop in stops)
    routes, attempts, assessments = [], [], {}
    blocked, seen, tried = {}, set(), set()
    avoid = None
    for attempt_index in range(4):
        attempt = {"mode": "initial" if avoid is None else "avoid_restrictions",
                   "avoid_record_keys": sorted(blocked), "avoid_geometry": avoid, "candidates": []}
        attempts.append(attempt)
        candidates = []
        try:
            document, snapshot, note = provider.routing(config.truck, key, endpoints, avoid)
            attempt["routing_snapshot"] = snapshot
            candidates, gaps = routes_from(document, endpoints, snapshot)
            issues.extend(gaps)
            if note:
                issues.append(note)
        except ProviderError as exc:
            attempt["issue"] = str(exc)
            if exc.snapshot_id is not None:
                attempt["routing_snapshot"] = exc.snapshot_id
            issues.append(str(exc))
            if attempt_index:
                break
        new = []
        for route in candidates:
            fingerprint = route.line.wkb
            if fingerprint not in seen:
                seen.add(fingerprint)
                route.identifier = len(routes) + len(new) + 1
                new.append(route)
        if attempt_index and not new:
            attempt["issue"] = "Provider returned no new distinct candidate."
            break
        road_data, coverage, snapshots = read_roads(provider, new, endpoints, issues)
        attempt.update(candidates=[route.identifier for route in new],
                       road_source_coverage=coverage, road_snapshots=snapshots)
        routes.extend(new)
        complete = all(item["status"] == "complete" for item in coverage.values())
        blocked_keys = set()
        for route in new:
            matches = match_roads(route, road_data["aq_camion"], road_data["evenements"], stops)
            assessments[route.identifier] = (matches, complete)
            blocked_keys.update(m["network_record_key"] for m in matches[0] if m["classification"] == "excluded")
        if not blocked_keys:
            break
        blocked.update({
            str(props.get("objectid") or props.get("idrte") or ""): line
            for line, props in road_data["aq_camion"]
            if str(props.get("objectid") or props.get("idrte") or "") in blocked_keys
            and (props.get("objectid") or props.get("idrte"))
        })
        mask_keys = frozenset(blocked)
        if not mask_keys or mask_keys in tried:
            attempt["search_stop"] = "No new identifiable restricted segments to avoid."
            break
        if attempt_index == 3:
            attempt["search_stop"] = "Reached the three-reroute limit."
            break
        try:
            avoid = avoidance_polygon(blocked, endpoints)
        except ProviderError as exc:
            attempt["search_stop"] = str(exc)
            issues.append(str(exc))
            break
        tried.add(mask_keys)
    return routes, attempts, assessments


def collect(provider, config, now, key, progress=None):
    issues, sites, source_ids = [], [], {}
    endpoints = (config.pickup.coordinates, config.delivery.coordinates)
    if progress:
        progress("routing_and_roads")
    routes, attempts, assessments = search_routes(provider, config, key, issues)
    source_ids["routing"] = [a["routing_snapshot"] for a in attempts if "routing_snapshot" in a]
    for layer in ("aq_camion", "evenements"):
        source_ids[layer] = [i for a in attempts for i in a.get("road_snapshots", {}).get(layer, [])]

    if progress:
        progress("weather_and_prices")
    try:
        features, source_ids["weather"] = provider.weather(corridor_bounds(routes, .35, endpoints))
        sites, rejected = weather_sites(features, datetime.now(UTC))
        if rejected:
            issues.append(f"Discarded {rejected} invalid or stale weather site/hour records.")
        if not sites:
            issues.append("No usable hourly forecast locations in the corridor.")
    except ProviderError as exc:
        issues.append(str(exc))

    company_price = config.costs.get("company_diesel_cad_per_l")
    diesel = None
    if company_price is not None:
        diesel = {"kind": "company_reported", "cad_per_l": company_price,
                  "source": config.costs["company_diesel_source"]}
    elif config.costs.get("use_public_diesel_benchmark", False):
        try:
            diesel = provider.diesel(now.astimezone(LOCAL).date())
            source_ids["diesel"] = diesel["snapshot_id"]
        except ProviderError as exc:
            issues.append(str(exc))
    if diesel is None and (fallback := config.costs.get("diesel_fallback_cad_per_l")) is not None:
        diesel = {"kind": "configured_assumption", "cad_per_l": fallback}
        issues.append("Costs use the configured diesel assumption.")

    hourly = {}
    requested_cells = set()
    for route in routes:
        for departure in config.departures:
            moving_at = departure + timedelta(minutes=config.stop_minutes)
            exposure = weather_exposure(route, moving_at, config.eta_buffer, sites, config.weather_severity)
            hourly[route.identifier, departure] = exposure
            for segment in exposure["segments"]:
                end = timestamp(segment["to_utc"])
                if segment["coverage"] != "full" and end > now + GRID_START:
                    start = max(timestamp(segment["from_utc"]), now + GRID_START)
                    requested_cells.update((grid_point(segment["lon_lat"]), valid)
                                           for valid in six_hour_ends(start, end))
    grid = GridForecast(provider, now)
    grid.load(requested_cells)
    if requested_cells and grid.issued is None:
        issues.append("No current GDPS model run was confirmed. Extended forecast coverage is unknown.")
    if grid.skipped:
        issues.append(f"{grid.skipped} GDPS field requests fell outside the per-comparison request budget.")
    source_ids["weather_grid"] = grid.snapshots

    if progress:
        progress("comparison")
    rows = []
    for route in routes:
        matches, roads_complete = assessments[route.identifier]
        rows.extend(compare(route, t, config, diesel, sites, matches, roads_complete,
                            grid if grid.fields and hourly[route.identifier, t]["fully_covered_pct"] < 100 else None,
                            hourly[route.identifier, t])
                    for t in config.departures)
    rows = prioritize(rows)
    verified = [row for row in rows if row["priority"] == "within_checked_constraints"]
    if not verified:
        issues.append("No suitable route/departure was verified within the checked layers. "
                      "See candidate restrictions, delivery and coverage evidence, and routing attempts.")
    return routes, {
        "status": "compared" if rows else "routing_unavailable",
        "corridor": {"origin": "Boucherville", "destination": "Saint-Hyacinthe",
                     "origin_lon_lat": endpoints[0], "destination_lon_lat": endpoints[1]},
        "source_snapshots": source_ids,
        "routing_attempts": attempts,
        "verified_options": [{"route": row["route"], "departure_local": row["departure_local"]} for row in verified],
        "weather_policy_version": "citypage-gdps-v2",
        "favorable_windows": departure_windows(rows, datetime.now(UTC)),
        "forecast_refresh": {
            "requests": provider.forecast_updates + grid.updates,
            "grid_run_utc": grid.issued.isoformat() if grid.issued else None,
            "grid_refresh_by_utc": (grid.issued + GRID_MAX_AGE).isoformat() if grid.issued else None,
            "checked_utc": datetime.now(UTC).isoformat(),
        },
        "weather_severity_policy": config.weather_severity,
        "sources": {
            "routing": "openrouteservice by HeiGIT | Data from OpenStreetMap contributors",
            "weather": "Environment and Climate Change Canada, Meteorological Service of Canada",
            "roads": "Ministère des Transports et de la Mobilité durable, Données Québec (CC BY 4.0)",
            "diesel": "Régie de l’énergie du Québec when a published benchmark is available",
        },
        "diesel": diesel, "issues": issues, "comparisons": rows,
        "limitations": [
            "Weather evidence combines local hourly conditions with lower-confidence 15 km GDPS guidance "
            "where usable. Six-hour intervals can hide variations within the passage window.",
            "Forecasts are advisory. Road surfaces, numeric visibility and future road restrictions "
            "require additional evidence.",
            "Road layer matches are geometric approximations. Posted restrictions take precedence. "
            "Separate planned works, seasonal load limits, sign-level clearances and forecast road conditions "
            "are outside this pilot.",
            "Road warnings are snapshot evidence. Direction, schedule and future applicability require verification.",
            "Delivery uses estimated arrival. Waiting to meet an early booking and unloading are outside the estimate.",
            "Profit is estimated shipment contribution after configured trip costs.",
        ],
    }


def run(config: Config, database: Path, out_dir: Path, key: str | None, now: datetime, progress=None) -> dict:
    database.parent.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_id = uuid4().hex
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        with connection:
            connection.execute("INSERT INTO runs VALUES (?, ?, ?, 'running', NULL)",
                               (run_id, now.isoformat(), encode(asdict(config))))

        def record(source, url, status, body, error):
            with connection:
                cursor = connection.execute(
                    """INSERT INTO snapshots
                    (run_id, source, url, fetched_utc, http_status, sha256, body, error)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (run_id, source, url, datetime.now(UTC).isoformat(), status,
                     sha256(body).hexdigest() if body is not None else None, body, error),
                )
                return cursor.lastrowid

        try:
            routes, report = collect(Providers(record, ForecastCache(connection)), config, now, key, progress)
            if config.vehicle_context:
                for row in report["comparisons"]:
                    row["vehicle_suitability"] = suitability(config.vehicle_context, row, now)
                    if row.get("fuel_l") is not None and row["fuel_l"] > config.vehicle_context["tank_l"]:
                        row["gaps"].append("Estimated fuel exceeds recorded tank capacity. Review the fuel stop plan.")
            report.update(run_id=run_id, started_utc=now.isoformat(), inputs=asdict(config))
            if progress:
                progress("saving")
            report_json = encode(report)
            with connection:
                connection.executemany(
                    "INSERT INTO route_candidates VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [(run_id, r.identifier, r.snapshot_id, encode(r.feature["geometry"]),
                      r.meters, r.seconds, r.timing_method) for r in routes],
                )
                connection.executemany(
                    "INSERT INTO comparisons VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [(run_id, row["route"], row["departure_local"], row["road_status"],
                      row["delivery_status"], row["profit_cad"], row["weather_coverage_pct"], encode(row))
                     for row in report["comparisons"]],
                )
                summary = {k: v for k, v in report.items() if k != "comparisons"}
                connection.execute("UPDATE runs SET status = ?, summary_json = ? WHERE id = ?",
                                   (report["status"], encode(summary), run_id))
        except Exception:
            with connection:
                connection.execute("UPDATE runs SET status = 'failed' WHERE id = ?", (run_id,))
            raise
    output = out_dir / f"comparison-{run_id}.json"
    temp = output.with_suffix(".tmp")
    temp.write_text(json.dumps(json.loads(report_json), ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    temp.replace(output)
    return {**report, "output": output}
