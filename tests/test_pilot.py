"""Offline tests. All constructed provider records are test-only fixtures."""

import json
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from shapely.geometry import LineString, mapping

from freight_intelligence.analysis import (
    compare, match_roads, prioritize, project, routes_from, weather_exposure, weather_sites,
)
from freight_intelligence.config import DESTINATION, ORIGIN, Config, Stop, timestamp
from freight_intelligence.pipeline import run, search_routes
from freight_intelligence.providers import ProviderError, Providers, RoadBatch, parse_diesel
from freight_intelligence.weather_policy import classify, severity_policy

NOW = datetime(2026, 12, 9, 10, tzinfo=UTC)
TRUCK = {"axles": 5, "weight_t": 35, "max_axle_load_t": 9, "length_m": 21,
         "width_m": 2.6, "height_m": 4.1, "hazmat": False, "local_delivery": False,
         "liters_per_100km": 35}
COSTS = {"revenue_cad": 400, "labor_cad_per_hour": 40, "nonfuel_cad_per_km": .35,
         "fixed_trip_cad": 30, "diesel_fallback_cad_per_l": 2.25, "use_public_diesel_benchmark": True}
CONFIG = Config(TRUCK, COSTS, (NOW + timedelta(hours=1), NOW + timedelta(hours=3)),
                NOW + timedelta(hours=1), NOW + timedelta(hours=3), timedelta(minutes=10), 0)
DIESEL = {"cad_per_l": 2, "kind": "test"}


def feature(geometry, properties):
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def collection(*features):
    return {"type": "FeatureCollection", "features": list(features)}


def route_fixture():
    line = LineString([ORIGIN, (-73.2, 45.61), DESTINATION])
    return feature(mapping(line), {
        "summary": {"distance": project(line).length, "duration": 1800},
        "segments": [{"steps": [{"way_points": [0, 1], "duration": 1100},
                                {"way_points": [1, 2], "duration": 700}]}],
    })


def weather_fixture():
    return feature({"type": "Point", "coordinates": [-73.20, 45.61]}, {
        "name": {"en": "Test site"},
        "hourlyForecastGroup": {
            "timestamp": {"en": datetime(2026, 12, 9, 9, tzinfo=UTC).isoformat()},
            "hourlyForecasts": [
                {"condition": {"en": label}, "timestamp": (NOW + timedelta(hours=hour)).isoformat()}
                for hour, label in [(1, "Freezing rain"), (2, "Snow"), (3, "Clear"), (4, "Clear")]
            ],
        },
    })


class InputTests(unittest.TestCase):
    def test_naive_time_rejected_and_offset_normalized(self):
        with self.assertRaises(ValueError):
            timestamp("2026-12-09T08:00:00")
        self.assertEqual(timestamp("2026-12-09T05:00:00-05:00"), NOW)

    def test_config_requires_distinct_departures_and_finite_cost(self):
        data = {
            "truck": TRUCK, "costs": COSTS,
            "departures": [t.isoformat() for t in CONFIG.departures],
            "delivery_window": [CONFIG.delivery_start.isoformat(), CONFIG.delivery_end.isoformat()],
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(data))
            self.assertEqual(Config.load(path, NOW).departures, CONFIG.departures)
            data["costs"] = {**COSTS, "revenue_cad": float("nan")}
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "finite"):
                Config.load(path, NOW)
            data["costs"] = COSTS
            data["departures"][1] = data["departures"][0]
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "distinct"):
                Config.load(path, NOW)

    def test_diesel_retains_region_date_and_converts_cents(self):
        raw = (";Prix moyen affiché;(¢/litre)\n;;Régions;2026-12-03;2026-12-04;"
               "2026-12-15;Décembre\n;;16. Montérégie;203,7;204,1;208,4;205,4\n").encode("utf-8-sig")
        price = parse_diesel(raw, date(2026, 12, 9))
        self.assertEqual(price["observed_on"], "2026-12-04")
        self.assertAlmostEqual(price["cad_per_l"], 2.041)
        with self.assertRaisesRegex(ProviderError, "older"):
            parse_diesel(raw, date(2026, 12, 30))

    def test_routing_uses_hgv_controls_and_retries_rejected_alternatives(self):
        provider = Providers(None)
        with patch.object(provider, "geojson", side_effect=[
            ProviderError("invalid alternatives", 400), (collection(route_fixture()), 12),
        ]) as request:
            _, snapshot, note = provider.routing(TRUCK, "test-key")
        self.assertEqual(snapshot, 12)
        self.assertIn("rejected", note)
        first, second = [call.kwargs["payload"] for call in request.call_args_list]
        self.assertIn("alternative_routes", first)
        self.assertNotIn("alternative_routes", second)
        self.assertEqual(second["options"]["vehicle_type"], "hgv")
        self.assertEqual(second["options"]["profile_params"]["restrictions"]["axleload"], 9)
        self.assertTrue(all("driving-hgv" in call.args[1] for call in request.call_args_list))

    def test_reroute_sends_avoid_polygons_and_configured_stops(self):
        provider = Providers(None)
        endpoints = ((-73.45, 45.59), DESTINATION)
        avoid = {"type": "Polygon", "coordinates": [[(1, 2), (2, 2), (2, 3), (1, 2)]]}
        with patch.object(provider, "geojson", return_value=(collection(route_fixture()), 12)) as request:
            provider.routing(TRUCK, "test-key", endpoints, avoid)
        payload = request.call_args.kwargs["payload"]
        self.assertEqual(payload["coordinates"], endpoints)
        self.assertEqual(payload["options"]["avoid_polygons"], avoid)
        self.assertNotIn("alternative_routes", payload)

    def test_route_error_keeps_only_allowlisted_reason_and_snapshot(self):
        saved = []
        provider = Providers(lambda *args: saved.append(args) or 9)
        error = HTTPError("https://api.heigit.org", 404, "failed", None, BytesIO(
            b'{"error":{"code":2016,"message":"echoed-test-key"}}'
        ))
        with patch("freight_intelligence.providers.urlopen", side_effect=error):
            with self.assertRaisesRegex(ProviderError, "no route found") as result:
                provider.routing(TRUCK, "echoed-test-key", avoid={"type": "Polygon"})
        self.assertEqual(result.exception.snapshot_id, 9)
        self.assertIsNone(saved[0][3])
        self.assertNotIn("echoed-test-key", str(saved))

    def test_pickup_access_requires_evidence_and_pilot_coordinates(self):
        bounds = (-73.515, 45.535, -73.375, 45.665)
        with self.assertRaisesRegex(ValueError, "evidence"):
            Stop.load({"coordinates": ORIGIN, "access": "local_service"}, bounds, "Pickup")
        with self.assertRaisesRegex(ValueError, "pilot area"):
            Stop.load({"coordinates": DESTINATION}, bounds, "Pickup")

    def test_tiled_road_collection_reconciles_exact_pages_deduplicates_and_keeps_partial(self):
        provider = Providers(None)
        a, b, c = [feature(None, {"objectid": i}) for i in range(3)]
        pages = [
            (collection(a, b), 21), (collection(b, c), 31),
            (collection(a, b), 41), ProviderError("second page failed"),
        ]
        with (
            patch("freight_intelligence.providers.ROAD_PAGE_SIZE", 2),
            patch.object(provider, "fetch", side_effect=[
                (b'<FeatureCollection numberMatched="2"/>', 20),
                (b'<FeatureCollection numberMatched="2"/>', 30),
                (b'<FeatureCollection numberMatched="3"/>', 40),
            ]),
            patch.object(provider, "geojson", side_effect=pages) as query,
        ):
            batch = provider.road_features("aq_camion", [(i, 1, i + 1, 2) for i in range(3)])
        self.assertEqual(batch.features, [a, b, c])
        self.assertEqual(batch.tiles_completed, 2)
        self.assertEqual(batch.snapshots, [20, 21, 30, 31, 40, 41])
        self.assertIn("second page failed", batch.issues[0])
        self.assertIn("startIndex=2", query.call_args.args[1])

    def test_dense_road_tile_is_split_before_requesting_pages(self):
        provider = Providers(None)
        with (
            patch.object(provider, "fetch", side_effect=[
                (b'<FeatureCollection numberMatched="1501"/>', 1),
                (b'<FeatureCollection numberMatched="0"/>', 2),
                (b'<FeatureCollection numberMatched="0"/>', 3),
            ]),
            patch.object(provider, "geojson", side_effect=[(collection(), 4), (collection(), 5)]) as pages,
        ):
            batch = provider.road_features("aq_camion", [(-74, 45, -73, 45.1)])
        self.assertEqual(batch.issues, [])
        self.assertEqual(batch.tiles_completed, 2)
        bounds = [parse_qs(urlsplit(call.args[1]).query)["bbox"][0] for call in pages.call_args_list]
        self.assertTrue(bounds[0].startswith("-74.000000,45.000000,-73.500000"))
        self.assertTrue(bounds[1].startswith("-73.500000,45.000000,-73.000000"))

    def test_weather_policy_override_and_unclassified_conditions(self):
        policy = severity_policy({"snow": "high"})
        self.assertEqual(classify("Flurries", policy), ("high", {"snow": "high"}))
        self.assertEqual(classify("Heavy snow and blowing snow", policy)[0], "severe")
        self.assertEqual(classify("Provider added a label", policy), ("unknown", {}))
        with self.assertRaises(ValueError):
            severity_policy({"snow": "safe"})


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.route = routes_from(collection(route_fixture()))[0][0]
        self.sites, _ = weather_sites([weather_fixture()], NOW)

    def test_passage_time_changes_exposure_and_delivery(self):
        early, late = [compare(self.route, t, CONFIG, DIESEL, self.sites, ([], [], 100), True)
                       for t in CONFIG.departures]
        self.assertEqual(self.route.timing_method, "routing_steps")
        self.assertEqual(early["weather_coverage_pct"], 100)
        self.assertIn("freezing precipitation", early["hazards"])
        self.assertEqual(late["weather_flagged_km"], 0)
        self.assertEqual(late["delivery_status"], "late")
        self.assertAlmostEqual(early["fuel_cad"], early["fuel_l"] * 2, delta=.02)
        self.assertAlmostEqual(early["profit_cad"], 400 - early["total_cost_cad"], delta=.01)
        ranked = prioritize([late, early])
        self.assertEqual(ranked[0]["priority"], "within_checked_constraints")

    def test_empty_weather_and_diesel_stay_unknown(self):
        row = compare(self.route, CONFIG.departures[0], CONFIG, None, [], ([], [], 0), False)
        self.assertIsNone(row["weather_flagged_km"])
        self.assertIsNone(row["profit_cad"])
        self.assertEqual(row["road_status"], "review")

    def test_manual_vehicle_weight_notes_require_road_review(self):
        config = replace(CONFIG, vehicle_context={"weight_notes": "Confirm seasonal bridge limit."})
        row = compare(self.route, CONFIG.departures[0], config, DIESEL, self.sites, ([], [], 100), True)
        self.assertEqual(row["road_status"], "review")
        self.assertTrue(any("manual vehicle weight" in gap for gap in row["gaps"]))

    def test_different_hazards_remain_a_trade_off(self):
        base = compare(self.route, CONFIG.departures[0], CONFIG, DIESEL, self.sites, ([], [], 100), True)
        snow = {**base, "weather_flagged_km": 10, "weather_km_by_hazard": {"snow": 10},
                "profit_cad": 100}
        freezing = {**base, "weather_flagged_km": 5,
                    "weather_km_by_hazard": {"freezing precipitation": 5}, "profit_cad": 105}
        weaker_snow = {**snow, "profit_cad": 99}
        prioritize([snow, freezing, weaker_snow])
        self.assertEqual(snow["trade_off"], "nondominated")
        self.assertEqual(freezing["trade_off"], "nondominated")
        self.assertEqual(weaker_snow["trade_off"], "dominated")

    def test_hour_gap_and_stale_forecast_do_not_count_as_coverage(self):
        record = weather_fixture()
        hours = record["properties"]["hourlyForecastGroup"]["hourlyForecasts"]
        hours.pop(1)
        sites, _ = weather_sites([record], NOW)
        row = compare(self.route, CONFIG.departures[0], CONFIG, DIESEL, sites, ([], [], 100), True)
        self.assertLess(row["weather_coverage_pct"], 100)
        self.assertIsNone(row["weather_flagged_km"])
        self.assertEqual(prioritize([row])[0]["trade_off"], "insufficient_data")
        stale, rejected = weather_sites([record], NOW + timedelta(days=1))
        self.assertEqual(stale, [])
        self.assertEqual(rejected, 1)

    def test_flurries_to_cloudy_boundary_can_flag_only_the_eta_buffer(self):
        record = weather_fixture()
        hours = record["properties"]["hourlyForecastGroup"]["hourlyForecasts"]
        hours[0]["condition"]["en"] = "Cloudy"
        hours[1]["condition"]["en"] = "Flurries"
        sites, _ = weather_sites([record], NOW)
        exposure = weather_exposure(self.route, CONFIG.departures[0], CONFIG.eta_buffer, sites)
        self.assertEqual(exposure["nominal_flagged_km"], 0)
        self.assertGreater(exposure["buffer_only_km"], 0)
        self.assertEqual(exposure["buffer_only_km"], exposure["km_by_severity"]["moderate"])

    def test_unclassified_weather_and_missing_network_are_unknown(self):
        record = weather_fixture()
        record["properties"]["hourlyForecastGroup"]["hourlyForecasts"][0]["condition"]["en"] = "Unavailable"
        sites, _ = weather_sites([record], NOW)
        roads = match_roads(self.route, [], [], TRUCK)
        row = compare(self.route, CONFIG.departures[0], replace(CONFIG, weather_severity=severity_policy({})),
                      DIESEL, sites, roads, False)
        self.assertIsNone(row["network_overlap_pct"])
        self.assertIsNone(row["weather_flagged_km"])
        self.assertGreater(row["weather_unknown_km"], 0)
        self.assertEqual(prioritize([row])[0]["priority"], "requires_review")

    def test_static_prohibition_takes_precedence_and_crossing_is_not_excluded(self):
        props = {"descclasse": "Interdit (sauf livraison locale)", "idrte": "test"}
        matches = match_roads(self.route, [(self.route.line, props)], [])
        row = compare(self.route, CONFIG.departures[0], CONFIG, DIESEL, self.sites, matches, False)
        self.assertEqual(prioritize([row])[0]["priority"], "excluded_road")
        self.assertTrue(any("partial or unavailable" in gap for gap in row["gaps"]))
        middle = self.route.line.interpolate(.5, normalized=True)
        crossing = LineString([(middle.x, middle.y - 100), (middle.x, middle.y + 100)])
        matches = match_roads(self.route, [(crossing, props)], [])
        self.assertFalse(any(item["classification"] == "excluded" for item in matches[0]))
        local = match_roads(self.route, [(self.route.line, props)], [])
        self.assertEqual(local[0][0]["classification"], "excluded")

    def test_unconditional_ban_requires_sustained_travel(self):
        from shapely.ops import substring
        props = {"descclasse": "Interdit en tout temps", "caractrte": "Demi-tour non-autorisé"}
        start = self.route.line.interpolate(2000)
        mid = self.route.line.interpolate(2026)
        end = self.route.line.interpolate(2060)
        adjacent = LineString([(start.x, start.y + 6), (mid.x, mid.y + 6), (end.x, end.y + 30)])
        nearby, _, _ = match_roads(self.route, [(adjacent, props)], [])
        self.assertEqual(nearby[0]["classification"], "likely_off_path")
        traversed, _, _ = match_roads(self.route, [(substring(self.route.line, 2000, 2060), props)], [])
        self.assertEqual(traversed[0]["classification"], "excluded")


class PipelineTests(unittest.TestCase):
    def test_new_avoidance_candidate_is_validated_with_its_own_snapshots(self):
        original = route_fixture()
        alternate = route_fixture()
        line = LineString([ORIGIN, (-73.2, 45.65), DESTINATION])
        alternate["geometry"] = mapping(line)
        alternate["properties"]["summary"]["distance"] = project(line).length
        open_segment = feature(alternate["geometry"], {"descclasse": "Transit (permis)"})
        segment = feature(mapping(LineString([(-73.32, 45.60046), (-73.22, 45.60833)])), {
            "objectid": 47, "idrte": "segment-47", "descclasse": "Interdit (sauf livraison locale)",
        })
        original_line = LineString(original["geometry"]["coordinates"])
        segment["geometry"] = mapping(LineString([original_line.interpolate(t, normalized=True)
                                                   for t in (.25, .45)]))
        provider = Providers(None)
        with (
            patch.object(provider, "routing", side_effect=[
                (collection(original), 1, None), (collection(alternate), 4, None),
            ]) as requests,
            patch.object(provider, "road_features", side_effect=[
                RoadBatch([segment], [2]), RoadBatch([], [3]),
                RoadBatch([open_segment], [5]), RoadBatch([], [6]),
            ]),
        ):
            routes, attempts, matches = search_routes(provider, CONFIG, "test-key", [])
        self.assertEqual([r.snapshot_id for r in routes], [1, 4])
        self.assertEqual(attempts[1]["avoid_record_keys"], ["47"])
        self.assertEqual(attempts[1]["road_snapshots"]["aq_camion"], [5])
        self.assertEqual(requests.call_args.args[3]["type"], "Polygon")
        self.assertEqual(matches[1][0][0][0]["classification"], "excluded")
        self.assertEqual(matches[2][0], ([], [], 100))

    def test_blocked_stop_explains_why_no_avoidance_request_was_sent(self):
        route = route_fixture()
        short = LineString([ORIGIN, (-73.438, 45.5910795)])
        segment = feature(mapping(short), {"objectid": 9, "descclasse": "Interdit (sauf livraison locale)"})
        provider = Providers(None)
        with (
            patch.object(provider, "routing", return_value=(collection(route), 1, None)) as routing,
            patch.object(provider, "road_features", side_effect=[
                RoadBatch([segment], [2]), RoadBatch([], [3]),
            ]),
        ):
            _, attempts, _ = search_routes(provider, CONFIG, "test-key", [])
        routing.assert_called_once()
        self.assertIn("stop is inside", attempts[0]["search_stop"])

    def test_local_access_evidence_applies_only_to_matching_terminal_segments(self):
        route = routes_from(collection(route_fixture()))[0][0]
        from shapely.ops import substring
        segment = substring(route.line, 0, 250)
        props = {"idrte": "abc", "reglmun": "R-123", "descclasse": "Interdit (sauf livraison locale)"}
        stop = Stop(ORIGIN, "local_service", {
            "segment_ids": ["abc"], "regulation": "R-123",
            "official_source": "https://example.invalid/rule", "basis": "test fixture",
        })
        served, _, _ = match_roads(route, [(segment, props)], [], (stop, Stop(DESTINATION)))
        self.assertEqual(served[0]["classification"], "review")
        self.assertEqual(served[0]["local_access_evidence"]["stop"], "pickup")
        elsewhere, _, _ = match_roads(
            route, [(substring(route.line, 2000, 2300), props)], [], (stop, Stop(DESTINATION))
        )
        self.assertEqual(elsewhere[0]["classification"], "excluded")

    def test_two_distinct_departures_and_candidates_persist_with_lineage(self):
        other = route_fixture()
        coordinates = [ORIGIN, (-73.20, 45.63), DESTINATION]
        other["geometry"] = mapping(LineString(coordinates))
        other["properties"]["summary"]["distance"] = project(LineString(coordinates)).length
        payloads = {
            "routing": collection(route_fixture(), other), "weather": collection(weather_fixture()),
            "aq_camion": collection(route_fixture()), "evenements": collection(),
        }

        def fetch(provider, source, url, **kwargs):
            if source == "diesel":
                body = (";;(¢/litre)\n;;Régions;2026-12-08\n;;16. Montérégie;205,0\n").encode()
            elif "resultType=hits" in url:
                body = f'<FeatureCollection numberMatched="{len(payloads[source]["features"])}"/>'.encode()
            else:
                body = json.dumps(payloads[source]).encode()
            return body, provider.record(source, url, 200, body, None)

        with TemporaryDirectory() as directory:
            path = Path(directory)
            with patch.object(Providers, "fetch", fetch), patch(
                "freight_intelligence.pipeline.weather_sites", side_effect=lambda features, _: weather_sites(features, NOW)
            ):
                report = run(CONFIG, path / "pilot.sqlite", path, "test-key", NOW)
            self.assertEqual(len(report["comparisons"]), 4)
            with closing(sqlite3.connect(path / "pilot.sqlite")) as db:
                self.assertEqual(db.execute("SELECT count(distinct source) FROM snapshots").fetchone()[0], 5)
                self.assertEqual(db.execute("SELECT count(*) FROM comparisons").fetchone()[0], 4)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            output = report["output"].read_text(encoding="utf-8")
            self.assertNotIn("test-key", output)
            self.assertIn("published_posted_average", output)

    def test_missing_key_produces_no_route_rows(self):
        with TemporaryDirectory() as directory, patch.object(
            Providers, "fetch", side_effect=ProviderError("offline test")
        ):
            path = Path(directory)
            stages = []
            report = run(CONFIG, path / "pilot.sqlite", path, None, NOW, progress=stages.append)
            self.assertEqual(stages, ["routing_and_roads", "weather_and_prices", "comparison", "saving"])
            self.assertEqual(report["status"], "routing_unavailable")
            self.assertEqual(report["comparisons"], [])
            self.assertEqual(report["diesel"]["kind"], "configured_assumption")
            self.assertTrue(any("ORS_API_KEY" in issue for issue in report["issues"]))
