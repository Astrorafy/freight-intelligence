import asyncio
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from freight_intelligence.config import LOCAL
from freight_intelligence.web import create_app
from freight_intelligence.fleet import FleetStore
from freight_intelligence.recommendations import assessment, reconcile, transition
from freight_intelligence.shipments import ShipmentStore, analysis_summary, local_to_iso
from test_fleet import shipment, truck

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)


def scenario(route=1, hours=3, exposure=9, **overrides):
    return {
        "route": route, "departure_local": (NOW + timedelta(hours=hours)).isoformat(),
        "arrival_local": (NOW + timedelta(hours=hours + 1)).isoformat(),
        "weather_fresh_until": (NOW + timedelta(hours=8)).isoformat(),
        "weather_tier": "hourly", "weather_missing_grid_fields": [],
        "weather_flagged_km": exposure, "weather_coverage_pct": 100,
        "weather_km_by_hazard": {"snow": exposure} if exposure else {},
        "weather_km_by_severity": {"low": 0, "moderate": exposure, "high": 0, "severe": 0},
        "hazards": ["snow"] if exposure else [], "profit_cad": -10, "total_cost_cad": 810,
        "priority": "within_checked_constraints", "trade_off": "nondominated",
        "road_status": "no_issue_found_in_checked_layers", **overrides,
    }


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.shipments = ShipmentStore(Path(temp.name) / "web.sqlite")
        self.fleet = FleetStore(self.shipments.connect, local_to_iso)
        self.shipment = self.shipments.create(shipment())

    def assess(self, rows=(), verified=None, now=NOW, started=NOW):
        reports = {}
        records = self.shipments.list()
        if rows:
            report = {
                "run_id": "run-one", "started_utc": started.isoformat(), "comparisons": rows,
                "verified_options": [
                    {"route": row["route"], "departure_local": row["departure_local"]}
                    for row in (rows if verified is None else verified)
                ],
            }
            records[0].update(run_id=report["run_id"], analysis=analysis_summary(report))
            reports[report["run_id"]] = report
        with self.shipments.connect() as db:
            return assessment(db, records, self.fleet.list(db), reports, now)

    def test_alternatives_are_linked_to_verified_exact_route_and_departure(self):
        rows = [scenario(), scenario(2, 4, 0, profit_cad=-25), scenario(3, 4, 0, profit_cad=400)]
        results = {row["rule"]: row for row in self.assess(rows, verified=rows[:2])}
        suggestion = results["alternative"]
        self.assertEqual(suggestion["action"]["route"], 2)
        self.assertEqual(suggestion["action"]["departure_local"], rows[1]["departure_local"])
        self.assertEqual(suggestion["evidence"]["estimated_profit_cad"], -25)
        self.assertEqual(suggestion["evidence"]["baseline_profit_cad"], -10)
        self.assertIn("margin", results)
        for result in results.values():
            for key in ("why", "evidence", "business_impact", "uncertainty"):
                self.assertTrue(result[key])

    def test_stale_incomplete_or_mixed_weather_cannot_suggest_alternative(self):
        better = scenario(2, 4, 0)
        for rows, started in [
            ([scenario(weather_fresh_until=NOW.isoformat()), better], NOW),
            ([scenario(weather_flagged_km=None), better], NOW),
            ([scenario(), {**better, "weather_tier": "gdps"}], NOW),
            ([scenario(), {**better, "weather_missing_grid_fields": ["gust_kmh"]}], NOW),
            ([scenario(), better], NOW - timedelta(hours=25)),
        ]:
            with self.subTest(rows=rows, started=started):
                self.assertNotIn("alternative", {row["rule"] for row in self.assess(rows, started=started)})
        self.assertIn("refresh", {row["rule"] for row in self.assess()})

    def test_winter_shortlist_excludes_reserved_and_maintenance_units(self):
        assigned = self.fleet.create(truck("A"))
        booked = self.fleet.create({**truck("B"), "winter_equipment": "Confirmed"})
        service = self.fleet.create({**truck("C"), "winter_equipment": "Confirmed"})
        suitable = self.fleet.create({**truck("D"), "winter_equipment": "Confirmed"})
        competing = self.shipments.create(shipment(reference="SECOND"))
        self.fleet.assign(self.shipment["id"], assigned["id"], self.shipment["version"])
        self.fleet.assign(competing["id"], booked["id"], competing["version"])
        self.fleet.add_maintenance(service["id"], {
            "starts": "2026-12-10T09:00", "ends": "2026-12-10T14:00", "description": "Service",
        })
        # Load evidence against the intended record independent of generated identifier ordering.
        weather = scenario()
        report = {"run_id": "winter", "started_utc": NOW.isoformat(), "comparisons": [weather],
                  "verified_options": [weather]}
        records = self.shipments.list()
        for record in records:
            if record["id"] == self.shipment["id"]:
                record.update(run_id="winter", analysis=analysis_summary(report))
        with self.shipments.connect() as db:
            results = assessment(db, records, self.fleet.list(db), {"winter": report}, NOW)
        for item in results:
            if item["rule"] == "assignment_candidate":
                self.assertEqual(item["action"]["vehicle_id"], suitable["id"])
        indexed = {item["rule"]: item for item in results}
        self.assertIn("assignment_candidate", indexed)
        self.assertIn("winter_equipment", indexed)
        self.assertEqual(indexed["maintenance"]["action"]["vehicle_id"], service["id"])

    def test_lifecycle_persists_and_changed_evidence_reopens(self):
        alerts = self.assess()
        with self.shipments.connect() as db:
            first = reconcile(db, alerts, NOW)
        identifier = first["active"][0]["id"]
        self.assertEqual(first["active"][0]["rule"], "unassigned")
        with self.shipments.connect() as db:
            transition(db, identifier, "acknowledged", NOW)
            again = reconcile(db, alerts, NOW)
            self.assertEqual(again["active"][0]["id"], identifier)
            self.assertEqual(again["active"][0]["state"], "acknowledged")
            transition(db, identifier, "dismissed", NOW)
            dismissed = reconcile(db, alerts, NOW)
            self.assertEqual(dismissed["history"][0]["state"], "dismissed")
            self.assertTrue(dismissed["history"][0]["condition_active"])
        alerts[0]["evidence"]["status"] = "In Transit"
        with self.shipments.connect() as db:
            changed = reconcile(db, alerts, NOW)
            self.assertNotEqual(changed["active"][0]["id"], identifier)
            transition(db, changed["active"][0]["id"], "resolved", NOW)
            cleared = reconcile(db, [], NOW + timedelta(minutes=1))
            self.assertEqual(cleared["active"], [])
            self.assertEqual({row["state"] for row in cleared["history"]}, {"resolved", "dismissed"})
            self.assertFalse(any(row["condition_active"] for row in cleared["history"]))
            self.assertTrue(any("cleared" in event["reason"] for row in cleared["history"] for event in row["events"]))

    def test_overlapping_imported_assignment_generates_conflict(self):
        unit = self.fleet.create(truck())
        competing = self.shipments.create(shipment(reference="SECOND"))
        self.fleet.assign(self.shipment["id"], unit["id"], self.shipment["version"])
        # Simulate existing inconsistent data. The normal assignment API rejects this overlap.
        with self.shipments.connect() as db:
            db.execute("INSERT INTO fleet_assignments VALUES (?, ?)", (competing["id"], unit["id"]))
        findings = [item for item in self.assess() if item["rule"] == "reservation_overlap"]
        self.assertEqual({item["action"]["shipment_id"] for item in findings},
                         {self.shipment["id"], competing["id"]})
        self.assertTrue(all(item["impact"] == "dispatch" for item in findings))


class RecommendationAPITests(unittest.IsolatedAsyncioTestCase):
    async def request(self, app, path, state=None):
        events = []

        async def receive():
            body = json.dumps({"state": state}).encode() if state else b""
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(event):
            events.append(event)

        await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                   "http_version": "1.1", "method": "PUT" if state else "GET",
                   "scheme": "http", "path": path, "root_path": "", "query_string": b"",
                   "headers": [(b"host", b"localhost"), (b"content-type", b"application/json")]},
                  receive, send)
        self.assertEqual(events[0]["status"], 200)
        return b"".join(event.get("body", b"") for event in events[1:])

    async def test_background_startup_and_history_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            store = ShipmentStore(path / "web.sqlite")
            now = datetime.now(UTC)
            start, end = [(now + timedelta(hours=h)).astimezone(LOCAL).isoformat(timespec="minutes")
                          for h in (2, 5)]
            item = store.create(shipment(start, end))
            app = create_app(path)
            async with app.router.lifespan_context(app):
                # Check SQLite before the first request so this verifies automatic assessment.
                for _ in range(60):
                    with store.connect() as db:
                        if db.execute("SELECT 1 FROM sqlite_master WHERE name='recommendations'").fetchone():
                            if db.execute("SELECT count(*) FROM recommendations").fetchone()[0] == 2:
                                break
                    await asyncio.sleep(.05)
                else:
                    self.fail("Startup did not persist the shipment alerts.")
                await self.request(app, "/assets/recommendations.js")
                results = json.loads(await self.request(app, "/api/recommendations"))
                alert, refresh = results["active"]
                self.assertEqual(alert["action"]["shipment_id"], item["id"])
                url = f"/api/recommendations/{alert['id']}"
                await self.request(app, url, "acknowledged")
                self.assertEqual(json.loads(await self.request(app, "/api/recommendations"))
                                 ["active"][0]["state"], "acknowledged")
                await self.request(app, url, "dismissed")
            restarted = create_app(path)
            async with restarted.router.lifespan_context(restarted):
                await self.request(restarted, f"/api/recommendations/{refresh['id']}", "resolved")
                result = json.loads(await self.request(restarted, "/api/recommendations"))
                self.assertEqual(result["active"], [])
                self.assertEqual({row["state"] for row in result["history"]}, {"dismissed", "resolved"})
