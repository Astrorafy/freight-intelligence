import tempfile
import unittest
from pathlib import Path

from freight_intelligence.config import timestamp
from freight_intelligence.fleet import FleetConflict, FleetStore, apply_vehicle_to_plan, fleet_metrics, suitability
from freight_intelligence.shipments import ShipmentStore, local_to_iso


def truck(unit="T-100"):
    return {
        "unit": unit, "plate": "TEST", "manufacturer": "Example", "model": "Tractor", "vehicle_type": "Tractor",
        "year": 2024, "axles": 5, "length_m": 20, "width_m": 2.5, "height_m": 4,
        "tare_kg": 15000, "max_payload_kg": 24000, "max_gross_kg": 39000, "max_axle_load_t": 9,
        "fuel_type": "Diesel", "tank_l": 500, "liters_per_100km": 37, "labor_cad_per_hour": 40,
        "nonfuel_cad_per_km": .5, "maintenance_cad_per_km": .15, "fixed_trip_cad": 20,
        "availability": "Available", "winter_equipment": "Unknown",
    }


def shipment(pickup="2026-12-10T10:00", deadline="2026-12-10T13:00", **kwargs):
    return {
        "reference": "TEST", "customer": "Test", "pickup_label": "A", "delivery_label": "B",
        "pickup": {"coordinates": [-73.4279832, 45.5538582]},
        "delivery": {"coordinates": [-72.9788657, 45.6452753]},
        "pickup_at": pickup, "deadline": deadline, "cargo_kg": 12000, "revenue_cad": 800,
        "status": "Planned", **kwargs,
    }


class FleetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "web.sqlite"
        self.shipments = ShipmentStore(self.db)
        self.fleet = FleetStore(self.shipments.connect, local_to_iso)

    def test_lifecycle_and_version_checks(self):
        v = self.fleet.create(truck())
        with self.assertRaises(FleetConflict):
            self.fleet.create(truck("t-100"))
        update = self.fleet.update(v["id"], v["version"], {**v, "year": 2023})
        self.assertEqual(update["year"], 2023)
        with self.assertRaises(FleetConflict):
            self.fleet.update(v["id"], v["version"])
        duplicate = self.fleet.duplicate(v["id"])
        self.assertEqual(duplicate["plate"], "")
        self.assertNotEqual(duplicate["unit"], v["unit"])
        self.assertTrue(self.fleet.update(v["id"], update["version"])["archived"])
        self.assertTrue(FleetStore(ShipmentStore(self.db).connect, local_to_iso).get(v["id"])["archived"])

    def test_reservations_conflict_on_assignment_and_reschedule(self):
        v = self.fleet.create(truck())
        first = self.shipments.create(shipment())
        boundary = self.shipments.create(shipment("2026-12-10T13:00", "2026-12-10T15:00"))
        overlapping = self.shipments.create(shipment("2026-12-10T12:00", "2026-12-10T14:00"))
        for item in (first, boundary):
            self.fleet.assign(item["id"], v["id"], item["version"])
        with self.assertRaisesRegex(FleetConflict, "overlapping"):
            self.fleet.assign(overlapping["id"], v["id"], overlapping["version"])
        current = self.shipments.get(boundary["id"])
        with self.assertRaisesRegex(FleetConflict, "overlapping"):
            self.shipments.update(current["id"], current["version"], {**current, "pickup_at": "2026-12-10T12:00"})
        with self.assertRaises(FleetConflict):
            self.fleet.update(v["id"], v["version"])
        with self.assertRaisesRegex(FleetConflict, "payload"):
            heavy = self.shipments.create(shipment(cargo_kg=25000))
            self.fleet.assign(heavy["id"], v["id"], heavy["version"])

    def test_maintenance_and_odometer_records(self):
        v = self.fleet.create(truck())
        interval = {"starts": "2026-12-10T11:00", "ends": "2026-12-10T12:00", "description": "Inspect"}
        self.fleet.add_maintenance(v["id"], interval)
        s = self.shipments.create(shipment())
        with self.assertRaisesRegex(FleetConflict, "maintenance"):
            self.fleet.assign(s["id"], v["id"], s["version"])
        record = self.fleet.list()[0]["maintenance"][0]
        self.fleet.close_maintenance(v["id"], record["id"])
        self.fleet.assign(s["id"], v["id"], s["version"])
        with self.assertRaisesRegex(FleetConflict, "overlaps"):
            self.fleet.add_maintenance(v["id"], interval)
        self.fleet.log_odometer(v["id"], {"recorded_at": "2025-03-02T10:00", "km": 101, "source": "Observed reading"})
        with self.assertRaisesRegex(FleetConflict, "timeline"):
            self.fleet.log_odometer(v["id"], {"recorded_at": "2025-03-01T10:00", "km": 102, "source": "Manual estimate"})
        self.assertEqual(self.fleet.list()[0]["odometer"][0]["source"], "Observed reading")

    def test_planner_uses_actual_payload_and_combined_cost_rate(self):
        cfg = {"truck": {"hazmat": True, "weight_t": 99}, "costs": {"revenue_cad": 500}}
        result = apply_vehicle_to_plan(cfg, {**truck(), "archived": False}, 12000)
        self.assertEqual(result["truck"]["weight_t"], 27)
        self.assertEqual(result["truck"]["liters_per_100km"], 37)
        self.assertAlmostEqual(result["costs"]["nonfuel_cad_per_km"], .65)
        self.assertEqual(result["costs"]["revenue_cad"], 500)
        with self.assertRaises(ValueError):
            apply_vehicle_to_plan(cfg, {**truck(), "archived": False, "fuel_type": "Other"}, 12000)

    def test_assignment_and_spec_edit_invalidate_old_trip_evidence(self):
        v = self.fleet.create(truck())
        s = self.shipments.create(shipment())
        self.fleet.assign(s["id"], v["id"], s["version"])
        assigned = self.shipments.get(s["id"])
        self.assertEqual(assigned["planning_version"], 2)
        self.assertTrue(self.shipments.link_run(s["id"], 2, "old-run"))
        self.fleet.update(v["id"], v["version"], {**v, "liters_per_100km": 41})
        self.assertIsNone(self.shipments.get(s["id"])["run_id"])
        self.assertFalse(self.shipments.link_run(s["id"], 2, "stale-run"))

    def test_suitability_and_estimated_metrics_preserve_unknowns(self):
        vehicle = {**truck(), "archived": False}
        now = timestamp("2026-12-10T13:00:00Z")
        scenario = {"departure_local": "2026-12-10T15:00:00Z", "weather_flagged_km": 5,
                    "weather_coverage_pct": 100, "hazards": ["snow"]}
        self.assertEqual(suitability(vehicle, None, now)["status"], "Unknown")
        self.assertIn("equipment", suitability(vehicle, scenario, now)["reason"])
        self.assertEqual(suitability(vehicle, {**scenario, "weather_coverage_pct": 80}, now)["status"], "Unknown")
        record = {**shipment(), "vehicle_id": "v", "pickup_at": "2026-12-10T15:00:00Z",
                  "deadline": "2026-12-10T18:00:00Z"}
        estimate = fleet_metrics("v", [record], now)
        self.assertEqual(estimate["scheduled_hours"], 3)
        self.assertIsNone(estimate["estimated_profit_cad"])
        self.assertEqual(fleet_metrics("v", [{**record, "analysis": {"scenario": {"profit_cad": 250}}}], now)
                         ["estimated_profit_cad"], 250)
