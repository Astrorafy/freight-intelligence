import gzip
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from freight_intelligence.fleet import FleetStore
from freight_intelligence.fuel import (
    FuelStore, compare_stop, get_profile, market_series, parse_regional_prices,
    parse_stations, reserve_check, route_stations, save_profile,
)
from freight_intelligence.pipeline import collect
from freight_intelligence.providers import Providers
from freight_intelligence.shipments import ShipmentStore, local_to_iso
from test_fleet import truck
from test_pilot import CONFIG

NOW = datetime(2026, 12, 10, 15, tzinfo=UTC)


def route_row(**overrides):
    return {
        "route": 1, "distance_km": 100, "fuel_l": 35, "departure_local": "2026-12-10T16:00:00Z",
        "arrival_local": "2026-12-10T17:50:00Z", "arrival_earliest_local": "2026-12-10T17:40:00Z",
        "arrival_latest_local": "2026-12-10T18:00:00Z", "road_status": "requires_review",
        "weather_flagged_km": None, **overrides,
    }


def trip_inputs(**overrides):
    return {"truck": {"liters_per_100km": 35}, "costs": {"labor_cad_per_hour": 60, "nonfuel_cad_per_km": .5},
            "delivery_start": "2026-12-10T17:30:00Z", "delivery_end": "2026-12-10T19:00:00Z", **overrides}


def stop(**overrides):
    return {
        "tank_l": 200, "level_l": 80, "reserve_l": 20, "route_km": 40, "outbound_km": 2,
        "return_km": 2, "extra_minutes": 10, "purchase_l": 50, "station_price": 1.5,
        "reference_price": 1.8, "price_kind": "station quote", "price_source": "Test invoice",
        "quote_at": "2026-12-10T14:00:00Z", "station_name": "Test stop", **overrides,
    }


def official_feed(price="233.9¢"):
    return gzip.compress(json.dumps({
        "type": "FeatureCollection", "metadata": {"generated_at": "2026-12-10T14:00:00Z", "total_stations": 2},
        "features": [
            {"geometry": {"type": "Point", "coordinates": [-73.2, 45.6]},
             "properties": {"Address": "Test location", "brand": "Test company", "Status": "En opération",
                            "Prices": [{"GasType": "Diesel", "IsAvailable": True, "Price": price}]}},
            {"geometry": {"type": "Point", "coordinates": [-72.0, 45.6]},
             "properties": {"Address": "Outside pilot", "Status": "En opération"}},
        ],
    }).encode())


class FuelTests(unittest.TestCase):
    def test_prices_use_correct_units_dates_and_history(self):
        raw = chr(10).join((";;(¢/litre);;", ";;Régions;2026-12-01;2026-12-02;2026-12-20",
                            ";;16. Montérégie;180,5;200,5;300", ";;06. Montréal;195;—;270")).encode()
        data = parse_regional_prices(raw, date(2026, 12, 10))
        markets = market_series([("provider", data)], date(2026, 12, 13))
        self.assertEqual(markets[0]["status"], "outdated")
        self.assertEqual(markets[1]["latest"]["cad_per_l"], 2.005)
        self.assertEqual(markets[1]["monthly"], [{"month": "2026-12", "cad_per_l": 1.905, "observations": 2}])
        with self.assertRaises(ValueError):
            parse_regional_prices(raw.replace("¢".encode(), b"$"), date(2026, 12, 10))

    def test_station_price_is_optional_and_truck_access_is_unknown(self):
        station, = parse_stations(official_feed())
        self.assertEqual(station["posted_price_cad_per_l"], 2.339)
        self.assertEqual(station["truck_access"], "unverified")
        self.assertIsNone(parse_stations(official_feed("2.30 dollars"))[0]["posted_price_cad_per_l"])
        route = {"geometry": {"type": "LineString", "coordinates": [[-73.4, 45.6], [-73.0, 45.6]]}}
        selected, = route_stations(route, [station, {**station, "coordinates": [-73.2, 45.66]}], 40)
        self.assertAlmostEqual(selected["route_km"], 20, places=2)

    def test_net_savings_account_for_detour_not_just_pump_price(self):
        outcome = compare_stop(route_row(), trip_inputs(), None, None, None, stop(), NOW)
        self.assertEqual(outcome["price_difference_cad"], 15)
        self.assertEqual(outcome["detour_cost_cad"], 14.52)
        self.assertEqual(outcome["estimated_net_savings_cad"], .48)
        self.assertEqual(outcome["fuel_at_delivery_l"], 93.6)
        self.assertEqual(outcome["status"], "requires review")
        lower_price_longer_detour = compare_stop(route_row(), trip_inputs(), None, None, None,
                                               stop(station_price=1.3, extra_minutes=30), NOW)
        self.assertLess(lower_price_longer_detour["estimated_net_savings_cad"], 0)
        self.assertEqual(outcome["weather"]["status"], "historical or unknown")

    def test_reserve_capacity_timing_and_manual_weather_contingency(self):
        result = compare_stop(route_row(), trip_inputs(), None, None, None,
                              stop(level_l=30, tank_l=50, purchase_l=50, extra_minutes=65), NOW)
        self.assertEqual(result["status"], "fails checks")
        self.assertTrue(any("before the stop" in failure for failure in result["failures"]))
        self.assertTrue(any("tank capacity" in failure for failure in result["failures"]))
        self.assertTrue(any("delivery window" in failure for failure in result["failures"]))
        with self.assertRaises(ValueError):
            compare_stop(route_row(), trip_inputs(), None, None, None, stop(consumption_adjustment_pct=10), NOW)
        manual = compare_stop(route_row(), trip_inputs(), None, None, None,
                              stop(consumption_adjustment_pct=10, assumption_reason="Dispatcher sensitivity test"), NOW)
        self.assertEqual(manual["fuel_rate_l_100km"], 38.5)
        self.assertEqual(manual["extra_fuel_l"], 1.54)

    def test_company_profile_is_persistent_and_controls_consumption(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ShipmentStore(Path(directory) / "local.sqlite")
            fuel = FuelStore(store.connect)
            vehicle = FleetStore(store.connect, local_to_iso).create(truck())
            record = {"reserve_l": 20, "level_l": 59, "source": "Observed reading",
                      "observed_at": NOW.isoformat(), "company_price": 1.8,
                      "company_price_source": "Invoice", "consumption_l_100km": 42}
            with store.connect() as db:
                saved = save_profile(db, vehicle, record, NOW)
            with store.connect() as db:
                self.assertEqual(saved, get_profile(db, vehicle["id"]))
            self.assertEqual(reserve_check(vehicle, saved, route_row(), NOW), -3)
            self.assertIsNone(reserve_check(vehicle, saved, route_row(), NOW + timedelta(hours=24)))
            result = compare_stop(route_row(), trip_inputs(), vehicle, saved, None,
                                  stop(tank_l=None, level_l=None, reserve_l=None), NOW)
            self.assertEqual(result["fuel_rate_l_100km"], 42)
            self.assertEqual(result["tank_l"], vehicle["tank_l"])
            persisted = fuel.add_scenario("test-run", route_row(), result, NOW)
            self.assertEqual(fuel.list_scenarios("test-run", 1, route_row()["departure_local"]), [persisted])

    def test_company_price_precedes_optional_public_request_and_missing_remains_unknown(self):
        company = {"company_diesel_cad_per_l": 1.7, "company_diesel_source": "Company card",
                   "use_public_diesel_benchmark": True}
        provider = Providers(lambda *args: None)
        with (patch.object(provider, "weather", return_value=([], None)),
              patch.object(provider, "diesel") as public,
              patch("freight_intelligence.pipeline.search_routes", return_value=([], [], {}))):
            _, report = collect(provider, replace(CONFIG, costs={**CONFIG.costs, **company}), NOW, None)
            self.assertEqual(report["diesel"], {"kind": "company_reported", "cad_per_l": 1.7, "source": "Company card"})
            costs = {**CONFIG.costs, "use_public_diesel_benchmark": False, "diesel_fallback_cad_per_l": None}
            _, missing = collect(provider, replace(CONFIG, costs=costs), NOW, None)
            self.assertIsNone(missing["diesel"])
            public.assert_not_called()
