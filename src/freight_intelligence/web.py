"""Local API for the existing trip engine and SQLite run history."""

import argparse
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from uuid import uuid4

import uvicorn
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import LOCAL, Config
from .pipeline import run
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
                  "fixed_trip_cad": 30.0, "diesel_fallback_cad_per_l": None},
        "departures": times[:2], "delivery_window": [times[0], times[2]],
        "eta_buffer_minutes": 15, "pre_departure_stop_minutes": 0,
        "weather_severity": severity_policy({}),
    }


def local_to_iso(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        return parsed.isoformat()
    candidates = {parsed.replace(tzinfo=LOCAL, fold=fold).astimezone(UTC) for fold in (0, 1)}
    valid = [candidate for candidate in candidates
             if candidate.astimezone(LOCAL).replace(tzinfo=None) == parsed]
    if len(valid) != 1:
        raise ValueError("Use an unambiguous Québec local time outside the daylight-saving transition.")
    return valid[0].isoformat()


def get_history(data):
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
                return {**summary, "run_id": run_id, "started_utc": row["started_utc"],
                        "routes": routes, "comparisons": comparisons,
                        "database": path.relative_to(data).as_posix()}
        except sqlite3.DatabaseError:
            continue
    return None


def create_app(data: Path) -> FastAPI:
    data = data.resolve()
    app = FastAPI(title="Freight Intelligence", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")
    jobs = {}
    lock = Lock()

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/bootstrap")
    def bootstrap():
        return {"runs": get_history(data), "defaults": defaults(),
                "live_available": bool(os.environ.get("ORS_API_KEY", "").strip())}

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
                raise HTTPException(404, "Run request not found.")
            return jobs[job_id].copy()

    def execute_job(job_id, config, key, now):
        try:
            report = run(config, data / "web.sqlite", data / "web-reports", key, now)
            result = {"status": "complete", "run_id": report["run_id"]}
        except Exception:
            result = {"status": "failed", "message": "The pipeline stopped unexpectedly. Check the local data directory and retry."}
        with lock:
            jobs[job_id] = result

    @app.post("/api/runs", status_code=202)
    async def start_run(request: Request, background: BackgroundTasks):
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, "Run requests must come from the local application.")
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415, "Expected JSON trip inputs.")
        key = os.environ.get("ORS_API_KEY", "").strip()
        if not key:
            raise HTTPException(503, "Set ORS_API_KEY in the server environment to run a live comparison.")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_REQUEST_BYTES:
                raise HTTPException(413, "Trip inputs exceed the local request limit.")
        try:
            values = json.loads(body)
            if not isinstance(values, dict) or any(not isinstance(values.get(field), list)
                                                   for field in ("departures", "delivery_window")):
                raise ValueError("Provide departure times and a delivery window.")
            for field in ("departures", "delivery_window"):
                try:
                    values[field] = [local_to_iso(value) for value in values[field]]
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Check {field.replace('_', ' ')}. {exc}") from None
            now = datetime.now(UTC)
            config = Config.from_dict(values, now)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            raise HTTPException(422, str(exc)) from None
        with lock:
            if any(value["status"] == "running" for value in jobs.values()):
                raise HTTPException(409, "Another comparison is running.")
            if len(jobs) >= 30:
                del jobs[next(iter(jobs))]
            job_id = uuid4().hex
            jobs[job_id] = {"status": "running"}
        background.add_task(execute_job, job_id, config, key, now)
        return {"job_id": job_id}

    return app


def main():
    parser = argparse.ArgumentParser(description="Run the local Freight Intelligence application.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    uvicorn.run(create_app(args.data), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
