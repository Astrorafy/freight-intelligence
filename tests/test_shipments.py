import tempfile
import unittest
from pathlib import Path

from freight_intelligence.shipments import ShipmentConflict, ShipmentStore, analysis_summary, apply_shipment_to_plan


def inputs():
    return {
        "reference": "TEST-104", "customer": "Test customer", "customer_email": "ops@example.test",
        "pickup_label": "Test origin", "delivery_label": "Test destination",
        "pickup": {"coordinates": [-73.4279832, 45.5538582]},
        "delivery": {"coordinates": [-72.9788657, 45.6452753]},
        "pickup_at": "2026-12-10T09:00", "deadline": "2026-12-10T15:00",
        "cargo_kg": 12_000, "revenue_cad": 900, "status": "Planned",
    }


class ShipmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "web.sqlite"
        self.store = ShipmentStore(self.path)

    def test_persistent_lifecycle_and_cancellation(self):
        item = self.store.create(inputs())
        self.assertEqual(item["pickup_at"], "2026-12-10T14:00:00+00:00")
        self.assertEqual(ShipmentStore(self.path).get(item["id"]), item)
        transit = self.store.update(item["id"], item["version"], {**item, "status": "In Transit"})
        self.assertEqual(transit["status"], "In Transit")
        with self.assertRaises(ShipmentConflict):
            self.store.update(item["id"], item["version"])
        cancelled = self.store.update(item["id"], transit["version"])
        self.assertEqual(cancelled["status"], "Cancelled")
        with self.assertRaises(ShipmentConflict):
            self.store.update(item["id"], cancelled["version"], item)

    def test_duplicate_uses_new_identity_and_no_access_or_analysis_claim(self):
        values = inputs()
        values["pickup"].update(access="local_service", evidence={
            "official_source": "https://example.test/bylaw", "regulation": "test",
            "basis": "fixture", "segment_ids": ["123"],
        })
        item = self.store.create(values)
        self.assertTrue(self.store.link_run(item["id"], item["planning_version"], "example-run"))
        copy = self.store.duplicate(item["id"])
        self.assertNotEqual(copy["id"], item["id"])
        self.assertEqual(copy["status"], "Draft")
        self.assertEqual(copy["pickup"]["access"], "through")
        self.assertIsNone(copy["run_id"])

    def test_only_planning_edits_invalidate_the_link_and_reject_stale_jobs(self):
        item = self.store.create(inputs())
        self.assertTrue(self.store.link_run(item["id"], 1, "example-run"))
        edited = self.store.update(item["id"], item["version"], {**item, "customer": "Updated"})
        self.assertEqual(edited["run_id"], "example-run")
        changed = self.store.update(item["id"], edited["version"], {**edited, "revenue_cad": 1500})
        self.assertIsNone(changed["run_id"])
        self.assertFalse(self.store.link_run(item["id"], 1, "stale-run"))
        self.assertEqual(changed["planning_version"], 2)

    def test_invalid_deadline_coordinates_and_cargo_are_rejected(self):
        for change in ({"deadline": "2026-12-10T08:00"}, {"cargo_kg": 0},
                       {"pickup": {"coordinates": [-80, 45]}},
                       {"pickup_at": "2026-11-01T01:30"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.store.create({**inputs(), **change})
        self.assertEqual(self.store.list(), [])

    def test_bound_planner_uses_saved_stops_revenue_and_deadline(self):
        item = self.store.create(inputs())
        plan = {
            "departures": ["2026-12-10T14:00:00+00:00", "2026-12-10T15:00:00+00:00"],
            "delivery_window": [item["pickup_at"], item["deadline"]],
            "truck": {"weight_t": 34}, "costs": {"revenue_cad": 1, "labor_cad_per_hour": 32},
        }
        result = apply_shipment_to_plan(plan, item)
        self.assertEqual(result["pickup"], item["pickup"])
        self.assertEqual(result["costs"], {"revenue_cad": 900, "labor_cad_per_hour": 32})
        with self.assertRaisesRegex(ValueError, "deadline"):
            apply_shipment_to_plan({**plan, "delivery_window": [item["pickup_at"], "2026-12-10T21:00:00Z"]}, item)
        with self.assertRaisesRegex(ValueError, "cargo weight"):
            apply_shipment_to_plan({**plan, "truck": {"weight_t": 12}}, item)

    def test_summary_preserves_unknown_weather_and_unverified_routes(self):
        report = {"run_id": "fixture", "started_utc": "2026-12-09T00:00:00Z", "verified_options": [],
                  "comparisons": [{"route": 2, "departure_local": "2026-12-10T09:00:00-05:00",
                                   "road_status": "review", "priority": "requires_review",
                                   "trade_off": "insufficient_data", "weather_flagged_km": None}]}
        summary = analysis_summary(report)
        self.assertFalse(summary["verified"])
        self.assertIsNone(summary["scenario"]["weather_flagged_km"])
        self.assertIsNone(analysis_summary({**report, "comparisons": []})["scenario"])
