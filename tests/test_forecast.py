import json
import sqlite3
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from freight_intelligence.analysis import departure_windows, prioritize, routes_from, weather_exposure
from freight_intelligence.forecast import (
    ForecastCache, GridForecast, grid_point, point_assessment, point_value, six_hour_ends, zulu,
)
from freight_intelligence.providers import Providers
from freight_intelligence.weather_policy import severity_policy
from test_pilot import collection, route_fixture

ISSUED = datetime(2026, 12, 10, 12, tzinfo=UTC)
VALID = ISSUED + timedelta(days=7)
CELL = (-73.2, 45.6)


def point_body(cell=CELL, valid=VALID, issued=ISSUED, title="Temperature [°C]", value=-9.87):
    return json.dumps({
        "type": "FeatureCollection", "layer": "GDPS_15km_AirTemp_2m", "features": [{
            "geometry": {"type": "Point", "coordinates": cell},
            "properties": {"time": zulu(valid), "dim_reference_time": zulu(issued),
                           "title_en": title, "value": value},
        }],
    }).encode()


class ForecastTests(unittest.TestCase):
    def test_native_windows_cross_midnight_and_include_buffer(self):
        start = VALID.replace(hour=23, minute=50)
        self.assertEqual(list(six_hour_ends(start, start + timedelta(minutes=10))),
                         [VALID.replace(hour=0) + timedelta(days=1)])
        self.assertEqual(len(list(six_hour_ends(start, start + timedelta(minutes=20)))), 2)

    def test_exact_model_pair_and_units_required(self):
        def read(raw):
            return point_value(raw, "temperature_c", CELL, VALID, ISSUED)

        self.assertEqual(read(point_body()), -9.87)
        self.assertIsNone(read(point_body(issued=ISSUED - timedelta(hours=12))))
        self.assertIsNone(read(point_body(valid=VALID - timedelta(hours=6))))
        self.assertIsNone(read(point_body(cell=(-73.05, 45.6))))
        self.assertIsNone(read(point_body(title="Temperature [K]")))
        self.assertIsNone(read(point_body(value=float("nan"))))

    def test_cache_persists_and_age_is_measured_at_original_retrieval(self):
        now = datetime.now(UTC)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.sqlite"
            with closing(sqlite3.connect(path)) as connection:
                ForecastCache(connection).put("forecast-url", b"forecast", now)
            with closing(sqlite3.connect(path)) as connection:
                cache = ForecastCache(connection)
                provider = Providers(lambda *args: 7, cache)
                self.assertEqual(cache.get("forecast-url", timedelta(minutes=20), now), (b"forecast", now))
                self.assertIsNone(cache.get("forecast-url", timedelta(minutes=20), now + timedelta(minutes=20)))
                with patch.object(provider, "fetch", side_effect=AssertionError("unexpected live request")):
                    self.assertEqual(provider.forecast_response("weather", "forecast-url", timedelta(minutes=20)),
                                     (b"forecast", 7, now))
                self.assertTrue(provider.forecast_updates[0]["cache_hit"])

    def test_partial_grid_preserves_known_hazard_and_unknown_total(self):
        route = routes_from(collection(route_fixture()))[0][0]
        grid = GridForecast(Providers(lambda *args: None), ISSUED)
        grid.issued = ISSUED
        passage_start = VALID - timedelta(hours=2)
        policy = severity_policy({})
        sample = weather_exposure(route, passage_start, timedelta(0), [])
        for segment in sample["segments"]:
            grid.fields[grid_point(segment["lon_lat"]), VALID] = {
                "precip_mm_6h": 4, "precip_type": "Freezing rain",
            }
        result = weather_exposure(route, passage_start, timedelta(0), [], policy, grid)
        self.assertIsNone(result["flagged_km"])
        self.assertAlmostEqual(result["known_flagged_km"], route.meters / 1000, places=2)
        self.assertEqual(result["segments"][0]["hours"][0]["severity"], "high")
        for fields in grid.fields.values():
            fields.update(temperature_c=-2, gust_kmh=80, snow_water_mm_6h=0)
        result = weather_exposure(route, passage_start, timedelta(0), [], policy, grid)
        self.assertEqual(result["fully_covered_pct"], 100)
        self.assertEqual(result["tier"], "gdps")
        self.assertIn("wind", result["hazard_km"])
        self.assertEqual(result["missing_grid_fields"], ["visibility_km"])

    def test_core_coverage_and_hazard_coverage_are_independent(self):
        route = routes_from(collection(route_fixture()))[0][0]
        grid = GridForecast(Providers(lambda *args: None), ISSUED)
        grid.issued = ISSUED
        start = VALID - timedelta(hours=2)
        baseline = weather_exposure(route, start, timedelta(0), [])
        for segment in baseline["segments"]:
            grid.fields[grid_point(segment["lon_lat"]), VALID] = {"precip_mm_6h": 0, "temperature_c": -3}
        result = weather_exposure(route, start, timedelta(0), [], grid=grid)
        self.assertEqual(result["fully_covered_pct"], 100)
        self.assertFalse(result["hazard_complete"])
        self.assertIsNone(result["flagged_km"])
        self.assertIsNone(result["known_flagged_km"])
        self.assertTrue(all(item["window_severity"] == "unknown" for item in result["segments"]))

    def test_mixed_periods_use_hourly_evidence_where_it_is_classified(self):
        route = routes_from(collection(route_fixture()))[0][0]
        grid = GridForecast(Providers(lambda *args: None), ISSUED)
        grid.issued = ISSUED
        start = VALID - timedelta(hours=1)
        city = [(route.line.interpolate(.5, normalized=True), "City", start - timedelta(hours=2),
                 {start: "Cloudy"})]
        baseline = weather_exposure(route, start, timedelta(minutes=30), city)
        for segment in baseline["segments"]:
            grid.fields[grid_point(segment["lon_lat"]), VALID] = {"precip_mm_6h": 3, "temperature_c": -1}
        result = weather_exposure(route, start, timedelta(minutes=30), city, grid=grid)
        self.assertEqual(result["tier"], "mixed")
        self.assertEqual(result["fully_covered_pct"], 100)
        self.assertEqual(result["segments"][0]["hours"][0]["source"], "Citypage")
        self.assertIn("precipitation (phase unknown)", result["hazard_km"])

    def test_unknown_phase_is_flagged_without_inferring_freezing_rain(self):
        _, hazards, complete = point_assessment({"precip_mm_6h": 1, "temperature_c": -2}, severity_policy({}))
        self.assertTrue(complete)
        self.assertEqual(set(hazards), {"precipitation (phase unknown)"})

    def test_departure_windows_respect_forecast_tier_freshness_and_constraints(self):
        def row(hour, severity, **overrides):
            return {"route": 1, "departure_local": zulu(VALID + timedelta(hours=hour)),
                    "road_status": "no_issue_found_in_checked_layers", "delivery_status": "within_window",
                    "weather_tier": "gdps", "weather_missing_grid_fields": ["visibility_km"],
                    "weather_fresh_until": zulu(ISSUED + timedelta(days=1)),
                    "weather_coverage_pct": 100, "weather_flagged_km": severity, "profit_cad": 10, "weather_km_by_hazard": {},
                    "weather_km_by_severity": {"low": 0, "moderate": 0, "high": severity, "severe": 0},
                    **overrides}
        rows = prioritize([row(0, 10), row(1, 5), row(2, 5), row(3, 0, weather_tier="hourly"),
                           row(4, 0, weather_missing_grid_fields=["gust_kmh"]), row(5, 0, road_status="review")])
        windows = departure_windows(rows, ISSUED)
        self.assertEqual(windows[0]["departures_local"], [row(1, 5)["departure_local"], row(2, 5)["departure_local"]])
        self.assertEqual(windows[0]["tested_departures"], 3)
        self.assertEqual(departure_windows(rows, ISSUED + timedelta(days=1)), [])
        self.assertEqual(departure_windows(prioritize([row(0, 5), row(1, 5)]), ISSUED), [])
