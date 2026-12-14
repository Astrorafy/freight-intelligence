from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from freight_intelligence.analysis import Route, project, geometry
from freight_intelligence.providers import ProviderError
from scripts.validate_live_routing import PROHIBITION, archive, official_control, validate


def control(classification="Interdit (sauf livraison locale)"):
    return {"type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [
                [-73.197534, 45.592517], [-73.1944, 45.59256]
            ]},
            "properties": {"objectid": PROHIBITION, "gaodoreclg": "rue Serge-Pepin",
                           "descclasse": classification, "reglmun": "1748-00-2018"}}


class RoutingEvidenceTests(unittest.TestCase):
    def test_official_control_refuses_a_changed_class(self):
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            official_control([control("Transit (permis)")])

    def test_authenticated_identical_control_is_never_labelled_automatic_or_dispatch_ready(self):
        archived = archive()["routes"][0]
        line = project(geometry({"geometry": archived["geometry"]}, {"LineString"}))
        route = Route(archived["id"], {"geometry": archived["geometry"]}, line, line.length, 180, [], "archive", 3)
        provider = SimpleNamespace(
            responses=[], timings=[],
            road_features=lambda *_: SimpleNamespace(features=[control()], snapshots=[1], issues=[]),
            fetch=Mock(side_effect=ProviderError("HTTP 401", 401, 2)),
            routing=lambda *_args, **_kwargs: ({"features": []}, 3, None),
        )
        evidence = {}
        with (patch("scripts.validate_live_routing.TimedProvider", return_value=provider),
              patch("scripts.validate_live_routing.search_routes", return_value=(
                  [route], [{"mode": "initial", "candidates": [route.identifier]}],
                  {route.identifier: (([], [], 100), True)})),
              patch("scripts.validate_live_routing.routes_from", return_value=([route], [])),
              patch("scripts.validate_live_routing.read_roads", return_value=(
                  {"aq_camion": [], "evenements": []},
                  {"aq_camion": {"status": "partial"}, "evenements": {"status": "complete"}}, {}))):
            validate("local-credential-placeholder", evidence)
        self.assertFalse(evidence["automatic_avoidance_triggered"])
        self.assertEqual(evidence["explicit_control"]["status"], "returned")
        candidate, = evidence["explicit_control"]["candidates"]
        self.assertFalse(candidate["distinct_from_initial"])
        self.assertFalse(candidate["road_sources_complete"])
        self.assertFalse(candidate["dispatch_ready"])
        self.assertNotIn("local-credential-placeholder", str(evidence))
