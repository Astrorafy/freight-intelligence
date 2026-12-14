"""Phase 10.3 road/routing evidence harness. No dispatch recommendations."""

import argparse
import json
import os
from datetime import UTC, datetime
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

from shapely.geometry import shape

from freight_intelligence.analysis import Route, geometry, match_roads, project, road_geometries, routes_from
from freight_intelligence.config import Stop
from freight_intelligence.pipeline import avoidance_polygon, read_roads, search_routes
from freight_intelligence.providers import ORS, ProviderError, Providers
from freight_intelligence.road_matching import angle, direction, segment_contact

PROHIBITION = 112435
RAMPS = {122087, 124820}
INTERSECTION = 117965
PUBLIC_BOX = (-73.229, 45.588, -73.189, 45.597)
BYLAW = (
    "https://beloeil.ca/wp-content/uploads/2019/02/"
    "R%C3%A8glement-1748-00-2018_circulation-camions.pdf"
)


def archive():
    return json.loads(files("freight_intelligence").joinpath("demo_data/pilot-archive.json").read_text("utf-8"))


class TimedProvider(Providers):
    def __init__(self):
        super().__init__(self.record_response)
        self.responses = []
        self.timings = []

    def record_response(self, source, url, status, body, error):
        self.responses.append({
            "snapshot": len(self.responses) + 1, "source": source, "url": url,
            "http_status": status, "sha256": sha256(body).hexdigest() if body is not None else None,
            "bytes": len(body) if body is not None else 0, "error": error,
        })
        return len(self.responses)

    def fetch(self, source, url, **kwargs):
        first = len(self.responses) + 1
        started = perf_counter()
        try:
            return super().fetch(source, url, **kwargs)
        finally:
            payload = kwargs.get("payload") or {}
            options = payload.get("options") or {}
            mode = ("unauthenticated_control" if not kwargs.get("key") else
                    "avoid_polygons" if "avoid_polygons" in options else
                    "alternatives" if "alternative_routes" in payload else "hgv_single")
            self.timings.append({
                "source": source, "mode": mode if source == "routing" else "public",
                "elapsed_s": round(perf_counter() - started, 3),
                "snapshots": list(range(first, len(self.responses) + 1)),
            })


def official_control(features):
    network, invalid = road_geometries(features)
    indexed = {props.get("objectid"): (line, props) for line, props in network}
    if invalid or PROHIBITION not in indexed:
        raise ValueError("Fresh official data did not establish the control segment.")
    line, props = indexed[PROHIBITION]
    if (props.get("descclasse") != "Interdit (sauf livraison locale)" or props.get("reglmun") != "1748-00-2018"
            or "serge-pepin" not in (props.get("gaodoreclg") or props.get("drodoreclg") or "").casefold()):
        raise ValueError("The control segment no longer matches the published ban. Review the source before proceeding.")
    return line, indexed, network


def spatial_controls(features, historical):
    control, indexed, network = official_control(features)
    # Exact centerline replay checks the classifier. It is not a truck journey.
    proxy = Route(0, {}, control, control.length, 0, [], "official_centerline_control")
    result = {
        "official_centerline_replay": next(
            row for row in match_roads(proxy, [(control, indexed[PROHIBITION][1])], [])[0]
            if row["network_record_key"] == str(PROHIBITION)
        ),
        "historical_routes": [],
    }
    for row in historical["routes"]:
        line = project(geometry({"geometry": row["geometry"]}, {"LineString"}))
        candidate = Route(row["id"], {}, line, row["distance_m"], row["duration_s"], [], "archived_hgv")
        matches = match_roads(candidate, network, [])[0]
        item = {"route": row["id"], "control_matches": [
            match for match in matches if match["network_record_key"] in {str(x) for x in RAMPS | {PROHIBITION}}
        ]}
        if INTERSECTION in indexed:
            road, props = indexed[INTERSECTION]
            crossing = line.intersection(road)
            if crossing.geom_type == "Point" and not crossing.is_empty:
                overlap = line.intersection(road.buffer(8, cap_style="flat")).length
                sustained, reason = segment_contact(line, road, overlap, props.get("caractrte"))
                item["intersection"] = {"record": INTERSECTION, "street": props.get("gaodoreclg"),
                    "angle_deg": round(angle(direction(line, line.project(crossing), 8),
                                             direction(road, road.project(crossing), 8)), 1),
                    "overlap_m": round(overlap, 1), "sustained_m": round(sustained, 1), "reason": reason,
                    "entered_restriction_matches": any(match["network_record_key"] == str(INTERSECTION)
                                                       for match in matches)}
        result["historical_routes"].append(item)
    return result


def describe(route, assessment):
    restrictions, warnings, overlap = assessment[0]
    return {
        "route": route.identifier, "geometry": route.feature["geometry"],
        "routing_snapshot": route.snapshot_id, "distance_m": route.meters, "duration_s": route.seconds,
        "road_sources_complete": assessment[1], "geometric_overlap_pct": overlap,
        "restrictions": restrictions, "warnings": warnings, "dispatch_ready": False,
    }


def validate(key, evidence):
    provider = TimedProvider()
    evidence.update(requests=provider.timings, responses=provider.responses)
    historical = archive()
    truck = historical["inputs"]["truck"]
    endpoints = tuple(tuple(historical["inputs"][side]["coordinates"]) for side in ("pickup", "delivery"))
    stops = tuple(Stop(point) for point in endpoints)
    batch = provider.road_features("aq_camion", [PUBLIC_BOX])
    evidence["control_catalog"] = {"bbox": PUBLIC_BOX, "records": len(batch.features),
                                  "snapshots": batch.snapshots, "issues": batch.issues}
    if batch.issues:
        raise ValueError("The official road control query returned incomplete evidence.")
    line, _, _ = official_control(batch.features)
    evidence["spatial_controls"] = spatial_controls(batch.features, historical)

    try:
        provider.fetch("routing", ORS, payload={"coordinates": endpoints}, attempts=1)
        evidence["unauthenticated_control"] = {"error": "Endpoint unexpectedly accepted this unauthenticated request."}
    except ProviderError as exc:
        evidence["unauthenticated_control"] = {"status": exc.status, "snapshot": exc.snapshot_id, "message": str(exc)}

    config = SimpleNamespace(truck=truck, pickup=stops[0], delivery=stops[1])
    issues = []
    routes, attempts, checked = search_routes(provider, config, key, issues)
    evidence.update(production_attempts=attempts, production_issues=issues,
                    production_candidates=[describe(route, checked[route.identifier]) for route in routes])
    evidence["automatic_avoidance_triggered"] = any(item["mode"] == "avoid_restrictions" for item in attempts)

    # An explicit single-link QA request can test hosted polygon support even if the baseline avoids the road.
    # It does not count as an automatic reroute, and identical geometry does not prove a changed route.
    if not routes:
        evidence["explicit_control"] = {"status": "skipped", "reason": "No authenticated baseline geometry was validated."}
        return
    mask = avoidance_polygon({str(PROHIBITION): line}, endpoints)
    control = {"status": "attempted", "mask": mask, "segment": PROHIBITION}
    evidence["explicit_control"] = control
    try:
        document, snapshot_id, _ = provider.routing(truck, key, endpoints, avoid=mask)
    except ProviderError as exc:
        control.update(status="provider_failure", http_status=exc.status, snapshot=exc.snapshot_id, reason=str(exc))
        return
    candidates, gaps = routes_from(document, endpoints, snapshot_id)
    control.update(snapshot=snapshot_id, geometry_gaps=gaps, status="returned" if candidates else "invalid_geometry")
    if not candidates:
        return
    official, coverage, road_snapshots = read_roads(provider, candidates, endpoints, gaps)
    complete = all(layer["status"] == "complete" for layer in coverage.values())
    area = project(shape(mask))
    control.update(road_source_coverage=coverage, official_snapshots=road_snapshots, validation_issues=gaps,
                   candidates=[
        {**describe(route, (match_roads(route, official["aq_camion"], official["evenements"], stops), complete)),
         "distinct_from_initial": all(
             route.line.hausdorff_distance(base.line) > 5 for base in routes
             if base.identifier in attempts[0]["candidates"]
         ),
         "distance_inside_mask_m": round(route.line.intersection(area).length, 2)}
        for route in candidates
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    key = os.environ.get("ORS_API_KEY", "").strip()
    if not key:
        parser.error("Set ORS_API_KEY in your local shell before running this authenticated check.")
    now = datetime.now(UTC)
    output = args.output or Path("data") / f"phase103-live-{now:%Y%m%d-%H%M%S-%f}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    evidence = {"started_utc": now.isoformat(), "official_bylaw": BYLAW, "local_access_claimed": False,
                "dispatch_ready": False}
    try:
        validate(key, evidence)
    except (ValueError, ProviderError) as exc:
        evidence["blocker"] = str(exc)
    evidence["finished_utc"] = datetime.now(UTC).isoformat()
    encoded = json.dumps(evidence, indent=2, ensure_ascii=False)
    if key in encoded:
        parser.error("Credential-like content was detected. The evidence file was not saved.")
    with output.open("x", encoding="utf-8") as file:
        file.write(encoded + "\n")
    print(f"Validation evidence saved to {output}")


if __name__ == "__main__":
    main()
