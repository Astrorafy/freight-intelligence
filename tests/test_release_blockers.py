import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from freight_intelligence.analysis import prioritize, review_saved_weather
from freight_intelligence.demo import create_demo
from freight_intelligence.forecast import point_assessment
from freight_intelligence.shipments import ShipmentStore
from freight_intelligence.weather_policy import severity_policy
from freight_intelligence.web import create_app, get_evidence, get_history

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)


class BlockerWeatherTests(unittest.TestCase):
    def test_core_coverage_without_gust_cannot_verify_or_win(self):
        row = {"route": 1, "departure_local": "2026-12-17T03:00:00-05:00", "weather_coverage_pct": 100,
               "weather_flagged_km": 0, "weather_missing_grid_fields": ["gust_kmh", "visibility_km"],
               "profit_cad": 200, "road_status": "no_issue_found_in_checked_layers", "delivery_status": "within_window"}
        self.assertEqual(prioritize([row])[0]["priority"], "requires_review")
        self.assertEqual(row["trade_off"], "insufficient_data")
        severity, hazards, core = point_assessment({"temperature_c": -5, "precip_mm_6h": 0}, severity_policy({}))
        self.assertTrue(core)
        self.assertEqual(severity, "unknown")
        self.assertEqual(hazards, {})

    def test_missing_precipitation_with_detected_gust_preserves_lower_bound(self):
        severity, hazards, core = point_assessment({"temperature_c": 1, "gust_kmh": 76}, severity_policy({}))
        self.assertFalse(core)
        self.assertEqual(severity, "moderate")
        self.assertEqual(hazards, {"wind": "moderate"})

    def test_legacy_labels_and_verified_options_are_downgraded_on_read(self):
        departure = "2026-12-17T03:00:00-05:00"
        row = {"route": 1, "departure_local": departure, "weather_coverage_pct": 100,
               "weather_flagged_km": 0, "weather_known_flagged_km": 0, "priority": "within_checked_constraints",
               "weather_segments": [{"coverage": "full", "window_severity": "no_flags", "hours": [{
                   "source": "GDPS", "severity": "no_flags", "flags": [], "condition": "No GDPS flags",
                   "fields": {"temperature_c": 0, "precip_mm_6h": None, "gust_kmh": 10},
                }]}]}
        view = review_saved_weather({"comparisons": [row], "verified_options": [{"route": 1, "departure_local": departure}],
                                     "favorable_windows": [{"route": 1, "departures_local": [departure]}]})
        self.assertFalse(view["verified_options"])
        self.assertFalse(view["favorable_windows"])
        self.assertIsNone(row["weather_flagged_km"])
        self.assertIsNone(row["weather_known_flagged_km"])
        self.assertEqual(row["weather_segments"][0]["hours"][0]["severity"], "unknown")


class KeylessDemoTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, app, method, path, payload=None):
        events = []

        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode(), "more_body": False}

        async def send(event):
            events.append(event)

        await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
                   "method": method, "scheme": "http", "path": path, "root_path": "", "query_string": b"",
                   "headers": [(b"host", b"localhost"), (b"content-type", b"application/json")]}, receive, send)
        return events[0]["status"], json.loads(b"".join(e.get("body", b"") for e in events[1:]))

    async def test_archived_demo_opens_and_blank_access_priced_stop_is_review_only(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "demo"
            with patch("freight_intelligence.providers.Providers.fetch", side_effect=AssertionError("Unexpected network request")):
                create_demo(target, NOW)
            with self.assertRaises(FileExistsError):
                create_demo(target, NOW)
            shipments = ShipmentStore(target / "web.sqlite").list()
            self.assertEqual(len(shipments), 2)
            self.assertTrue(all(item["reference"].startswith("DEMO-") and not item["customer_email"] for item in shipments))
            with closing(sqlite3.connect(target / "pilot.sqlite")) as db:
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(db.execute("SELECT count(*) FROM snapshots WHERE body IS NOT NULL").fetchone()[0], 0)
            app = create_app(target)
            with patch.dict(os.environ, {"ORS_API_KEY": ""}):
                status, bootstrap = await self.request(app, "GET", "/api/bootstrap")
                self.assertEqual(status, 200)
                self.assertFalse(bootstrap["live_available"])
            # Windows temp directories can use an alias for the canonical path.
            aliased_target = target / ".." / target.name
            history = get_history(target)
            self.assertEqual(len(history), 1)
            self.assertEqual(get_history(aliased_target), history)
            run_id = history[0]["id"]
            report = get_evidence(aliased_target, run_id)
            self.assertTrue(report["archived_demo"])
            self.assertFalse(report["verified_options"])
            self.assertEqual(len(report["routes"]), 2)
            extended = next(row for row in report["comparisons"] if row["weather_tier"] == "gdps")
            self.assertEqual(extended["weather_coverage_pct"], 62.5)
            self.assertIsNone(extended["weather_flagged_km"])
            row = report["comparisons"][0]
            payload = {"route": row["route"], "run_id": run_id, "departure": row["departure_local"],
                       "station_name": "Example stop", "route_km": 12, "station_id": None,
                       "tank_l": 400, "level_l": 50, "reserve_l": 18, "outbound_km": 2, "return_km": 2,
                       "extra_minutes": 10, "extra_cad": None, "purchase_l": 45,
                       "station_price": 1.55, "reference_price": 1.82, "reference_kind": "assumption",
                       "price_kind": "assumption", "price_source": "Example assumption",
                       "quote_at": None, "access_evidence": None, "assumption_reason": None}
            for note in (None, "", "Not verified"):
                status, result = await self.request(app, "POST", "/api/fuel/scenarios", {**payload, "access_evidence": note})
                self.assertEqual(status, 201, result)
                self.assertEqual(result["status"], "requires review")
                self.assertEqual(result["truck_access_status"], "unverified")
                self.assertTrue(any("Commercial truck access is unverified" in gap for gap in result["gaps"]))
