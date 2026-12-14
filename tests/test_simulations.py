import asyncio
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from freight_intelligence.fleet import FleetStore
from freight_intelligence.shipments import ShipmentStore, local_to_iso
from freight_intelligence.simulations import (
    ScenarioConflict, ScenarioStore, evaluate, recorded_vehicle, scenario_inputs, snapshot,
)
from freight_intelligence.web import create_app
from test_fleet import shipment, truck

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)
DEPARTURE = "2026-12-10T10:00:00-05:00"


def evidence():
    original = {"route": 1, "departure_local": DEPARTURE, "arrival_local": "2026-12-10T11:00:00-05:00",
                "arrival_earliest_local": "2026-12-10T10:50:00-05:00",
                "arrival_latest_local": "2026-12-10T11:10:00-05:00",
                "distance_km": 100, "drive_minutes": 60, "fuel_l": 30, "revenue_cad": 200,
                "operating_excluding_fuel_cad": 100, "total_cost_cad": 160, "profit_cad": 40,
                "weather_tier": "hourly", "weather_flagged_km": 20, "weather_coverage_pct": 100,
                "weather_fresh_until": "2026-12-10T19:00:00Z", "hazards": ["snow"],
                "road_status": "no_issue_found_in_checked_layers", "delivery_status": "within_window",
                "trade_off": "nondominated", "priority": "within_checked_constraints"}
    return {
        "run_id": "a" * 32, "started_utc": NOW.isoformat(),
        "routes": [{"id": 1, "distance_m": 100_000, "duration_s": 3600, "timing": "steps"},
                   {"id": 2, "distance_m": 80_000, "duration_s": 4500, "timing": "steps"}],
        "comparisons": [original, {**original, "route": 2, "weather_flagged_km": 0, "hazards": []}],
        "verified_options": [{"route": 1, "departure_local": DEPARTURE}, {"route": 2, "departure_local": DEPARTURE}],
        "diesel": {"kind": "company_reported", "cad_per_l": 2, "source": "Company invoice fixture"},
        "inputs": {"truck": {"liters_per_100km": 30}, "stop_minutes": 0,
                   "delivery_start": "2026-12-10T10:30:00-05:00", "delivery_end": "2026-12-10T12:00:00-05:00",
                   "costs": {"revenue_cad": 200, "labor_cad_per_hour": 40, "nonfuel_cad_per_km": .5, "fixed_trip_cad": 10}},
    }


class ScenarioTests(unittest.TestCase):
    def test_trip_model_preserves_saved_costs_and_calculates_margins_and_thresholds(self):
        base = snapshot(evidence(), NOW)
        result = evaluate(base, {"weather_mode": "forecast"}, None, NOW)
        self.assertEqual(result["metrics"]["profit_cad"], 40)
        self.assertEqual(result["metrics"]["margin_pct"], 20)
        self.assertEqual(result["delta"]["profit_cad"], 0)
        self.assertEqual(result["delta"]["drive_minutes"], 0)
        self.assertEqual(result["break_even"]["revenue_cad"], 160)
        self.assertAlmostEqual(result["break_even"]["diesel_cad_per_l"], 3.3333)
        self.assertAlmostEqual(result["break_even"]["consumption_l_100km"], 50)
        self.assertEqual(result["sensitivity"][0]["variable"], "revenue_cad")
        self.assertEqual(result["sensitivity"][0]["profit_swing_cad"], 40)

    def test_route_choice_and_weather_keep_exact_passage_and_hypotheses_distinct(self):
        base = snapshot(evidence(), NOW)
        alternate = evaluate(base, {"route": 2, "weather_mode": "forecast"}, None, NOW)
        self.assertEqual(alternate["delta"]["drive_minutes"], 15)
        self.assertEqual(alternate["delta"]["fuel_l"], -6)
        self.assertEqual(alternate["delta"]["weather_flagged_km"], -20)
        self.assertEqual(alternate["weather"]["kind"], "saved forecast")
        shifted = evaluate(base, {"departure_local": "2026-12-10T11:00:00-05:00"}, None, NOW)
        self.assertIsNone(shifted["metrics"]["weather_flagged_km"])
        self.assertEqual(shifted["road_status"], "requires new verification")
        modeled = evaluate(base, {"weather_mode": "hypothetical", "condition": "Freezing rain"}, None, NOW)
        self.assertEqual(modeled["weather"]["kind"], "hypothetical")
        self.assertEqual(modeled["weather"]["weather_flagged_km"], 100)
        self.assertEqual(modeled["metrics"]["fuel_l"], 30)
        expired = evaluate(base, {}, None, NOW + timedelta(hours=8))
        self.assertEqual(expired["weather"]["kind"], "historical forecast")

    def test_vehicle_rate_precedence_payload_and_missing_financials(self):
        base = snapshot(evidence(), NOW)
        candidate = truck()
        profile = {"company_price": 1.7, "company_price_source": "Card", "consumption_l_100km": 31}
        result = evaluate(base, {"diesel_cad_per_l": 1.6, "cargo_kg": 25_000}, recorded_vehicle(candidate, profile), NOW)
        self.assertEqual(result["metrics"]["fuel_l"], 31)
        self.assertEqual(result["diesel_basis"], "hypothetical override")
        self.assertEqual(result["rates"]["diesel_cad_per_l"], 1.6)
        self.assertTrue(any("payload" in note for note in result["vehicle_checks"]))
        self.assertTrue(any("gross weight" in note for note in result["vehicle_checks"]))
        self.assertEqual(result["road_status"], "requires new verification")
        no_price = snapshot({**evidence(), "diesel": None}, NOW)
        unknown = evaluate(no_price, {}, None, NOW)
        self.assertIsNone(unknown["metrics"]["profit_cad"])
        self.assertFalse(unknown["sensitivity"])

    def test_scenario_input_validation_and_break_even_without_margin(self):
        with self.assertRaises(ValueError):
            scenario_inputs({"name": "Bad", "cargo_kg": float("nan")})
        base = snapshot(evidence(), NOW)
        with self.assertRaises(ValueError):
            evaluate(base, {"delivery_start": "2026-12-10T13:00:00-05:00"}, None, NOW)
        zero = evaluate(base, {"revenue_cad": 0}, None, NOW)
        self.assertIsNone(zero["metrics"]["margin_pct"])
        self.assertTrue(zero["break_even"]["nonfuel_exceeds_revenue"])
        self.assertIsNone(zero["break_even"]["diesel_cad_per_l"])

    def test_storage_restart_version_conflict_and_copy_are_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            shipments = ShipmentStore(Path(directory) / "web.sqlite")
            store = ScenarioStore(shipments.connect)
            baseline = snapshot(evidence(), NOW)
            record = store.create("Base copy", baseline, {"revenue_cad": 250}, None, NOW)
            duplicate = store.create("Independent", record["baseline"], record["overrides"], None, NOW)
            refreshed = ScenarioStore(shipments.connect)
            refreshed.update(record["id"], record["version"], "Changed", baseline, {"revenue_cad": 300}, None, NOW)
            with self.assertRaises(ScenarioConflict):
                refreshed.update(record["id"], record["version"], "Stale", baseline, {}, None, NOW)
            self.assertEqual(refreshed.get(duplicate["id"])["overrides"]["revenue_cad"], 250)
            self.assertEqual(len(refreshed.list()), 2)


class ScenarioAPITest(unittest.IsolatedAsyncioTestCase):
    async def request(self, app, method, path, payload=None, status=200):
        messages = []

        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode(), "more_body": False}

        async def send(message):
            messages.append(message)

        await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                   "http_version": "1.1", "method": method, "scheme": "http", "path": path,
                   "root_path": "", "query_string": b"",
                   "headers": [(b"host", b"localhost"), (b"content-type", b"application/json")]}, receive, send)
        body = b"".join(message.get("body", b"") for message in messages[1:])
        self.assertEqual(messages[0]["status"], status, body[:500])
        return body

    async def test_api_simulates_unlinked_shipment_without_mutating_shipment_or_fleet(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            store = ShipmentStore(path / "web.sqlite")
            fleet = FleetStore(store.connect, local_to_iso)
            item = store.create(shipment())
            vehicle = fleet.create(truck())
            fleet.assign(item["id"], vehicle["id"], item["version"])
            operational_before = store.get(item["id"])
            fleet_before = fleet.get(vehicle["id"])
            app = create_app(path)
            await self.request(app, "GET", "/assets/simulations.js")
            base = {"shipment_id": item["id"]}
            preview = json.loads(await self.request(app, "POST", "/api/simulations/baseline", base))
            self.assertIsNone(preview["base"])
            payload = {"baseline": base, "name": "Ship what-if", "cargo_kg": 25_000, "vehicle_id": vehicle["id"]}
            created = json.loads(await self.request(app, "POST", "/api/simulations", payload, 201))
            self.assertIsNone(created["result"]["metrics"]["profit_cad"])
            self.assertEqual(created["result"]["baseline"]["revenue_cad"], 800)
            identifier = created["id"]
            copy = json.loads(await self.request(app, "POST", f"/api/simulations/{identifier}/duplicate", {}, 201))
            self.assertNotEqual(copy["id"], identifier)
            self.assertEqual(copy["baseline"], created["baseline"])
            self.assertEqual(store.get(item["id"]), operational_before)
            self.assertEqual(fleet.get(vehicle["id"]), fleet_before)
            mismatched = {**evidence(), "corridor": {"origin_lon_lat": [-72.0, 45.0],
                                                   "destination_lon_lat": [-73.0, 46.0]}}
            with patch("freight_intelligence.web.get_evidence", return_value=mismatched):
                await self.request(app, "POST", "/api/simulations/baseline",
                                   {**base, "run_id": mismatched["run_id"]}, 422)
                created = json.loads(await self.request(app, "POST", "/api/simulations",
                                     {"name": "Historical route", "baseline": {"run_id": mismatched["run_id"],
                                      "route": 1, "departure": DEPARTURE}, "revenue_cad": 250}, 201))
                self.assertEqual(created["result"]["delta"]["profit_cad"], 50)
