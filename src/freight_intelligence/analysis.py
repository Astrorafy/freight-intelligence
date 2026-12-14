"""Corridor geometry, passage times, and explainable comparison metrics."""

import re
from dataclasses import dataclass
from datetime import timedelta
from math import ceil, cos, radians

from shapely.affinity import scale
from shapely.errors import GEOSException
from shapely.geometry import Point, shape
from shapely.ops import substring, unary_union

from .config import DESTINATION, LOCAL, ORIGIN, number, timestamp
from .providers import ProviderError
from .road_matching import segment_contact
from .forecast import CITY_MAX_AGE, GRID_MAX_AGE, missing_hazard_fields
from .weather_policy import LEVELS, classify, severity_policy

METERS_PER_DEGREE = 111_195
LONGITUDE_SCALE = METERS_PER_DEGREE * cos(radians(ORIGIN[1]))
WEATHER_HALF_HOUR = timedelta(minutes=30)
MAX_WEATHER_DISTANCE_M = 25_000


def project(geometry):
    return scale(geometry, xfact=LONGITUDE_SCALE, yfact=METERS_PER_DEGREE, origin=ORIGIN)


def geometry(feature, types):
    result = shape(feature["geometry"])
    if result.geom_type not in types or result.is_empty or not result.is_valid:
        raise ValueError("unsupported or invalid geometry")
    west, south, east, north = result.bounds
    if not (-76 <= west <= east <= -70 and 44 <= south <= north <= 48):
        raise ValueError("geometry outside the regional validation bounds")
    return result


@dataclass
class Route:
    identifier: int
    feature: dict
    line: object
    meters: float
    seconds: float
    timing: list
    timing_method: str
    snapshot_id: int | None = None


def routes_from(document, endpoints=(ORIGIN, DESTINATION), snapshot_id=None):
    routes, gaps = [], []
    seen = set()
    for index, feature in enumerate(document["features"], start=1):
        try:
            raw = geometry(feature, {"LineString"})
            line = project(raw)
            if (Point(line.coords[0]).distance(project(Point(endpoints[0]))) > 80
                or Point(line.coords[-1]).distance(project(Point(endpoints[1]))) > 80
                or line.length < 1):
                raise ValueError("route endpoints do not match the pilot corridor")
            summary = feature["properties"]["summary"]
            meters = number(summary["distance"], "distance", 1)
            if meters > 150_000:
                raise ValueError("candidate exceeds the 150 km pilot limit")
            seconds = number(summary["duration"], "duration", 1)
            if not 0.9 <= meters / line.length <= 1.1:
                raise ValueError("route distance disagrees with geometry")
        except (TypeError, ValueError, KeyError, AttributeError, GEOSException) as exc:
            gaps.append(f"HGV candidate {index} failed geometry or summary validation: {exc}")
            continue
        if raw.wkb in seen:
            continue
        seen.add(raw.wkb)
        timing, method = step_timing(feature, line, seconds)
        routes.append(Route(index, feature, line, meters, seconds, timing, method, snapshot_id))
    if not routes:
        raise ProviderError("Routing returned no valid HGV candidates. " + " ".join(gaps))
    return routes, gaps


def step_timing(feature, line, seconds):
    cumulative = [0.0]
    for first, last in zip(line.coords, list(line.coords)[1:]):
        cumulative.append(cumulative[-1] + Point(first).distance(Point(last)))
    try:
        timing = []
        cursor = 0
        for segment in feature["properties"]["segments"]:
            for step in segment["steps"]:
                left, right = step["way_points"]
                if type(left) is not int or type(right) is not int:
                    raise ValueError
                if not cursor == left <= right < len(cumulative):
                    raise ValueError
                duration = number(step["duration"], "step duration")
                if cumulative[right] > cumulative[left]:
                    timing.append((cumulative[left], cumulative[right], duration))
                elif duration > 0:
                    raise ValueError
                cursor = right
        total = sum(piece[2] for piece in timing)
        if cursor != len(cumulative) - 1 or not total or abs(total - seconds) > max(5, seconds * .02):
            raise ValueError
        return [(left, right, duration * seconds / total) for left, right, duration in timing], "routing_steps"
    except (KeyError, TypeError, ValueError):
        return [(0, line.length, seconds)], "route_average_speed_assumption"


def passage_seconds(route, distance):
    return sum(duration * max(0, min(1, (distance - start) / (end - start)))
               for start, end, duration in route.timing)


def weather_sites(features, now):
    sites, rejected = [], 0
    for feature in features:
        try:
            point = project(geometry(feature, {"Point"}))
            props = feature["properties"]
            group = props["hourlyForecastGroup"]
            issued = timestamp(group["timestamp"]["en"])
            if not now - timedelta(hours=12) <= issued <= now:
                raise ValueError("forecast issue time is stale or future-dated")
            hours = {}
            for record in group["hourlyForecasts"]:
                try:
                    valid = timestamp(record["timestamp"])
                    condition = record["condition"]["en"].strip()
                    if not condition or valid < issued or valid in hours:
                        raise ValueError
                    fields = {}
                    entry = record.get("temperature")
                    value = entry.get("value") if isinstance(entry, dict) else None
                    temperature = value.get("en") if isinstance(value, dict) else None
                    if type(temperature) in (int, float) and -100 <= temperature <= 65:
                        fields["temperature_c"] = temperature
                    hours[valid] = {"condition": condition, "fields": fields}
                except (AttributeError, TypeError, KeyError, ValueError):
                    rejected += 1
            if not hours:
                raise ValueError("no usable hourly forecasts")
            sites.append((point, props["name"]["en"], issued, hours))
        except (AttributeError, TypeError, KeyError, ValueError, GEOSException):
            rejected += 1
    return sites, rejected


def weather_exposure(route, moving_at, buffer, sites, policy=None, grid=None):
    policy = severity_policy({}) if policy is None else policy
    count = ceil(route.line.length / 5000)
    evidence = []
    for index in range(count):
        left = route.line.length * index / count
        right = route.line.length * (index + 1) / count
        middle = (left + right) / 2
        point = route.line.interpolate(middle)
        at = moving_at + timedelta(seconds=passage_seconds(route, middle))
        unbuffered_start = moving_at + timedelta(seconds=passage_seconds(route, left))
        unbuffered_end = moving_at + timedelta(seconds=passage_seconds(route, right))
        start = max(moving_at, unbuffered_start - buffer)
        end = unbuffered_end + buffer
        lon_lat = (ORIGIN[0] + (point.x - ORIGIN[0]) / LONGITUDE_SCALE,
                   ORIGIN[1] + (point.y - ORIGIN[1]) / METERS_PER_DEGREE)
        item = {"lon_lat": lon_lat, "segment": index + 1, "passage_utc": at.isoformat(),
                "from_utc": start.isoformat(), "to_utc": end.isoformat(),
                "km": route.meters / (1000 * count), "coverage": "missing", "hours": [],
                "nominal_severity": "unknown", "window_severity": "unknown",
                "known_window_severity": None, "buffer_only_flags": []}
        periods = []
        if sites:
            location, name, issued, hours = min(sites, key=lambda site: point.distance(site[0]))
            distance = point.distance(location)
            item.update(site=name, site_distance_km=round(distance / 1000, 2),
                        issued_utc=issued.isoformat(), lead_hours=round((at - issued).total_seconds() / 3600, 2))
            if distance <= MAX_WEATHER_DISTANCE_M:
                for valid, reading in sorted(hours.items()):
                    condition = reading["condition"] if isinstance(reading, dict) else reading
                    lo, hi = valid - WEATHER_HALF_HOUR, valid + WEATHER_HALF_HOUR
                    if lo < end and hi > start:
                        severity, hazards = classify(condition, policy)
                        periods.append((lo, hi, {
                            "valid_utc": valid.isoformat(), "issued_utc": issued.isoformat(),
                            "source": "Citypage", "time_resolution_hours": 1,
                            "lead_hours": (valid - issued).total_seconds() / 3600,
                            "condition": condition, "flags": sorted(hazards), "severity": severity,
                            "fields": reading.get("fields", {}) if isinstance(reading, dict) else {},
                            "hazard_severity": hazards, "classified": severity != "unknown",
                        }))
        if grid:
            gaps = [(start, end)]
            for lo, hi, sample in periods:
                if sample["classified"]:
                    gaps = [(a, b) for left, right in gaps
                            for a, b in ((left, min(lo, right)), (max(hi, left), right)) if a < b]
            for left, right in gaps:
                periods.extend((max(lo, left), min(hi, right), sample)
                               for lo, hi, sample in grid.periods(lon_lat, left, right, policy))

        cursor = hazard_cursor = start
        for lo, hi, sample in sorted(periods, key=lambda entry: entry[0]):
            if sample["classified"] and lo <= cursor < hi:
                cursor = hi
            hazard_complete = sample.get("hazard_complete", sample["classified"])
            if hazard_complete and lo <= hazard_cursor < hi:
                hazard_cursor = hi
            nominal = lo <= at < hi
            unbuffered = lo < unbuffered_end and hi > unbuffered_start
            item["hours"].append({**sample, "from_utc": max(lo, start).isoformat(),
                                  "to_utc": min(hi, end).isoformat(),
                                  "nominal_match": nominal, "unbuffered_match": unbuffered})
            if nominal and hazard_complete:
                item["nominal_severity"] = sample["severity"]
        if cursor >= end:
            item["coverage"] = "full"
        elif item["hours"]:
            item["coverage"] = "partial"
        levels = [h["severity"] for h in item["hours"] if h["severity"] in LEVELS]
        if levels:
            item["known_window_severity"] = max(levels, key=LEVELS.index)
        item["hazard_complete"] = hazard_cursor >= end
        if item["hazard_complete"]:
            item["window_severity"] = item["known_window_severity"] or "no_flags"
        core_flags = {flag for h in item["hours"] if h["unbuffered_match"] for flag in h["flags"]}
        item["buffer_only_flags"] = sorted({flag for h in item["hours"] for flag in h["flags"]} - core_flags)
        evidence.append(item)
    covered_km = sum(item["km"] for item in evidence if item["coverage"] == "full")
    hazard_km = {}
    flagged_km = 0.0
    nominal_flagged_km = 0.0
    buffer_only_km = 0.0
    severity_km = dict.fromkeys(LEVELS, 0.0)
    complete = all(item["hazard_complete"] for item in evidence)
    nominal_complete = all(item["nominal_severity"] != "unknown" for item in evidence)
    for item in evidence:
        flags = {flag for hour in item["hours"] for flag in hour["flags"]}
        if flags:
            flagged_km += item["km"]
            severity_km[item["known_window_severity"]] += item["km"]
        if item["nominal_severity"] in LEVELS:
            nominal_flagged_km += item["km"]
        if item["buffer_only_flags"]:
            buffer_only_km += item["km"]
        for flag in flags:
            hazard_km[flag] = hazard_km.get(flag, 0) + item["km"]
    samples = [sample for item in evidence for sample in item["hours"]]
    sources = {sample["source"] for sample in samples}
    freshness = [timestamp(sample["issued_utc"]) +
                 (GRID_MAX_AGE if sample["source"] == "GDPS" else CITY_MAX_AGE) for sample in samples]
    missing_grid = sorted({field for sample in samples if sample["source"] == "GDPS"
                           for field, value in sample["fields"].items()
                           if value is None and (field not in {"precip_type", "snow_water_mm_6h"}
                                                or sample["fields"]["precip_mm_6h"] != 0)})
    return {
        "tier": {(): "unknown", ("Citypage",): "hourly", ("GDPS",): "gdps"}.get(tuple(sorted(sources)), "mixed"),
        "fresh_until": min(freshness).isoformat() if freshness else None,
        "missing_grid_fields": missing_grid,
        "hazard_complete": complete,
        "fully_covered_pct": round(100 * covered_km / (route.meters / 1000), 1),
        "flagged_km": round(flagged_km, 2) if complete else None,
        "known_flagged_km": round(flagged_km, 2) if flagged_km or complete else None,
        "nominal_flagged_km": round(nominal_flagged_km, 2) if nominal_complete else None,
        "buffer_only_km": round(buffer_only_km, 2) if complete else None,
        "km_by_severity": {level: round(km, 2) if complete or km else None
                           for level, km in severity_km.items()},
        "unknown_km": round(sum(item["km"] for item in evidence if not item["hazard_complete"]), 2),
        "hazard_km": {flag: round(hazard_km[flag], 2) for flag in sorted(hazard_km)},
        "segments": evidence,
    }


def road_geometries(features, warning=False):
    valid, invalid = [], 0
    for feature in features:
        try:
            line = geometry(feature, {"Point", "MultiPoint", "LineString", "MultiLineString"}
                            if warning else {"LineString", "MultiLineString"})
            valid.append((project(line), feature["properties"]))
        except (TypeError, ValueError, AttributeError, KeyError, GEOSException):
            invalid += 1
    return valid, invalid


def stop_access(props, line, route, stops):
    """Return evidence only for the same named regulation and adjacent stop access."""
    for index, stop in enumerate(stops):
        evidence = stop.evidence if stop.access == "local_service" else None
        if not evidence or props.get("idrte") not in evidence["segment_ids"]:
            continue
        if str(props.get("reglmun", "")).strip() != evidence["regulation"].strip():
            continue
        endpoint = 0 if index == 0 else route.line.length
        # The entire overlapping restriction must be inside the terminal access leg,
        # and must not also intersect another portion of the route.
        terminal = substring(route.line, max(0, endpoint - 1000), min(route.line.length, endpoint + 1000))
        restricted_area = line.buffer(8, cap_style="flat")
        overlap = route.line.intersection(restricted_area)
        if not overlap.is_empty and overlap.difference(terminal.buffer(0.5)).is_empty:
            return {"stop": "pickup" if index == 0 else "delivery", **evidence}
    return None


def match_roads(route, network, warnings, stops=()):
    restriction_matches, event_matches, covered = [], [], []
    for line, props in network:
        if route.line.distance(line) > 20:
            continue
        aligned = route.line.intersection(line.buffer(8, cap_style="flat"))
        overlap = aligned.length
        route_class = str(props.get("descclasse") or "").strip()
        conditional = any(props.get(k) for k in (
            "intdebjrm", "intdebhre", "intfinjrm", "intfinhre", "cdessieu", "cdlongueur",
            "cddebjrm", "cdfinjrm", "cddebhre", "cdfinhre", "remarques",
        ))
        prohibited = route_class.casefold() == "interdit (sauf livraison locale)"
        hard_ban = route_class.casefold() == "interdit en tout temps"
        sustained, off_path = segment_contact(route.line, line, overlap, props.get("caractrte"))
        if overlap >= 20 and not off_path:
            covered.append(aligned)
        if (overlap >= 20 or (5 <= overlap and line.length <= 25 and overlap >= line.length * .7)) and (
            route_class.casefold() != "transit (permis)" or conditional
        ):
            access = stop_access(props, line, route, stops) if prohibited and not conditional else None
            blocked = not off_path and (hard_ban or (prohibited and not conditional and access is None)) and (
                sustained >= 40 and sustained >= min(line.length * .8, 100)
            )
            restriction_matches.append({
                "id": props.get("idrte"), "route_number": props.get("norte"), "class": route_class,
                "street": props.get("gaodoreclg") or props.get("drodoreclg"),
                "municipality": props.get("gamunnom") or props.get("drmunnom"),
                "regulation": props.get("reglmun"),
                "local_access_evidence": access,
                "network_record_key": str(props.get("objectid") or props.get("idrte") or ""),
                "overlap_m": round(overlap, 1), "sustained_overlap_m": round(sustained, 1),
                "classification": "excluded" if blocked else "likely_off_path" if off_path else "review",
                "match_reason": off_path or ("Sustained close travel along a prohibited link." if blocked
                                             else "Overlap needs confirmation against the traveled link and restrictions."),
                "conditions": {k: props[k] for k in (
                    "reglmun", "cdreglmun", "cdessieu", "cdlongueur", "intdebjrm", "intdebhre",
                    "intfinjrm", "intfinhre", "cddebjrm", "cddebhre", "cdfinjrm", "cdfinhre",
                    "remarques",
                ) if props.get(k)},
            })
    for line, props in warnings:
        if route.line.distance(line) > 35:
            continue
        if line.geom_type in {"LineString", "MultiLineString"}:
            overlap = route.line.intersection(line.buffer(15, cap_style="flat")).length
            if overlap < min(25, line.length * .5):
                continue
        along = route.line.project(line.representative_point())
        event_matches.append({
            "id": props.get("identifiant"), "route_number": props.get("numeroRoute"),
            "direction": props.get("direction"), "description": props.get("entrave"),
            "duration_text": props.get("duree"), "reported_since": props.get("enVigueurDepuis"),
            "consequence": props.get("consequence"), "offset_s": passage_seconds(route, along),
        })
    pct = 100 * unary_union(covered).length / route.line.length if covered else 0
    return restriction_matches, event_matches, round(min(100, pct), 1) if network else None


def delivery_status(earliest, latest, window_start, window_end):
    if latest < window_start:
        return "early"
    if earliest > window_end:
        return "late"
    if earliest >= window_start and latest <= window_end:
        return "within_window"
    return "window_overlap"


def estimate_trip_costs(km, elapsed_min, consumption, diesel_cad_per_l, costs):
    """Use the same contribution model for planner and hypothetical scenarios."""
    def product(left, right):
        return left * right if left is not None and right is not None else None

    def total(*amounts):
        return sum(amounts) if all(value is not None for value in amounts) else None

    liters = product(km, product(consumption, .01))
    fuel = product(liters, diesel_cad_per_l)
    labor = product(elapsed_min, product(costs.get("labor_cad_per_hour"), 1 / 60))
    distance_cost = product(km, costs.get("nonfuel_cad_per_km"))
    fixed = costs.get("fixed_trip_cad")
    operating = total(labor, distance_cost, fixed)
    cost = total(operating, fuel)
    revenue = costs.get("revenue_cad")
    profit = total(revenue, -cost if cost is not None else None)
    values = {"fuel_l": liters, "fuel_cad": fuel, "labor_cad": labor, "nonfuel_distance_cad": distance_cost,
              "fixed_trip_cad": fixed, "operating_excluding_fuel_cad": operating, "total_cost_cad": cost,
              "revenue_cad": revenue, "profit_cad": profit}
    return {key: round(value, 2) if value is not None else None for key, value in values.items()}


def compare(route, departure, config, diesel, sites, road_matches, road_available, grid=None, hourly=None):
    moving_at = departure + timedelta(minutes=config.stop_minutes)
    arrival = moving_at + timedelta(seconds=route.seconds)
    earliest = max(moving_at, arrival - config.eta_buffer)
    latest = arrival + config.eta_buffer
    delivery = delivery_status(earliest, latest, config.delivery_start, config.delivery_end)
    restrictions, warnings, network_pct = road_matches
    vehicle_notes = (config.vehicle_context or {}).get("weight_notes")
    if any(item["classification"] == "excluded" for item in restrictions):
        road = "excluded"
    elif (not road_available or any(item["classification"] == "review" for item in restrictions)
          or warnings or network_pct is None or network_pct < 99 or vehicle_notes):
        road = "review"
    else:
        road = "no_issue_found_in_checked_layers"

    km = route.meters / 1000
    costs = estimate_trip_costs(km, (arrival - departure).total_seconds() / 60, config.truck["liters_per_100km"],
                               diesel["cad_per_l"] if diesel else None, config.costs)
    exposure = hourly if hourly is not None and grid is None else weather_exposure(
        route, moving_at, config.eta_buffer, sites, config.weather_severity, grid
    )
    gaps = []
    if exposure["fully_covered_pct"] < 100:
        gaps.append("Usable forecasts do not cover the full passage window along the route.")
    if not exposure["hazard_complete"]:
        gaps.append("Required hazard evidence is incomplete. Total flagged distance is unknown.")
    if exposure["missing_grid_fields"]:
        gaps.append("GDPS fields unavailable for some passage windows: " + ", ".join(exposure["missing_grid_fields"]))
    if road == "review":
        gaps.append("Review road matches, conditions and network coverage before dispatch.")
    if not road_available:
        gaps.append("One or more road sources are partial or unavailable. Check road source coverage.")
    if vehicle_notes:
        gaps.append("Additional manual vehicle weight restrictions require review.")
    if diesel is None:
        gaps.append("Diesel price missing. Fuel expense and profit unavailable.")
    if route.timing_method == "route_average_speed_assumption":
        gaps.append("Step timing unavailable. Passage times use route average speed.")
    return {
        "route": route.identifier, "departure_local": departure.astimezone(LOCAL).isoformat(),
        "arrival_local": arrival.astimezone(LOCAL).isoformat(),
        "arrival_earliest_local": earliest.astimezone(LOCAL).isoformat(),
        "arrival_latest_local": latest.astimezone(LOCAL).isoformat(),
        "road_status": road, "delivery_status": delivery, "network_overlap_pct": network_pct,
        "distance_km": round(km, 2), "drive_minutes": round(route.seconds / 60, 1),
        "timing": route.timing_method, **costs,
        "weather_flagged_km": exposure["flagged_km"], "weather_coverage_pct": exposure["fully_covered_pct"],
        "weather_known_flagged_km": exposure["known_flagged_km"],
        "weather_nominal_flagged_km": exposure["nominal_flagged_km"],
        "weather_buffer_only_km": exposure["buffer_only_km"],
        "weather_unknown_km": exposure["unknown_km"], "weather_km_by_severity": exposure["km_by_severity"],
        "hazards": list(exposure["hazard_km"]), "weather_km_by_hazard": exposure["hazard_km"],
        "weather_segments": exposure["segments"], "gaps": gaps,
        "weather_tier": exposure["tier"], "weather_fresh_until": exposure["fresh_until"],
        "weather_missing_grid_fields": exposure["missing_grid_fields"],
        "weather_hazard_complete": exposure["hazard_complete"],
        "restrictions": restrictions, "warnings": [
            {**warning, "estimated_passage_local": (
                moving_at + timedelta(seconds=warning["offset_s"])
            ).astimezone(LOCAL).isoformat(),
             "classification": "review", "timing_note": "Verify direction and effective time with Québec 511."}
            for warning in warnings
        ],
    }


def weather_eligible(row):
    """Require complete passage and required hazard evidence within the source's scope."""
    return (row.get("weather_flagged_km") is not None and row.get("weather_coverage_pct") == 100
            and row.get("weather_hazard_complete") is not False
            and not (set(row.get("weather_missing_grid_fields") or []) - {"visibility_km"}))


def review_saved_weather(report):
    """Apply the verification gate to saved evidence without changing its stored record."""
    for row in report["comparisons"]:
        missing = set(row.get("weather_missing_grid_fields") or []) - {"visibility_km"}
        for segment in row.get("weather_segments", []):
            incomplete_segment = False
            for sample in segment.get("hours", []):
                if sample.get("source") == "GDPS":
                    fields = missing_hazard_fields(sample.get("fields") or {})
                    sample["missing_hazard_fields"] = fields
                    sample["hazard_complete"] = not fields
                    missing.update(fields)
                    incomplete_segment |= bool(fields)
                    if fields and sample.get("nominal_match"):
                        segment["nominal_severity"] = "unknown"
                elif sample.get("severity") == "unknown" or sample.get("classified") is False:
                    sample["hazard_complete"] = False
                if sample.get("hazard_complete") is False and not sample.get("flags"):
                    sample.update(severity="unknown", condition="Required hazard data missing")
            if incomplete_segment or segment.get("coverage") != "full":
                segment.update(hazard_complete=False, window_severity="unknown")
        if missing:
            row["weather_missing_grid_fields"] = sorted(set(row.get("weather_missing_grid_fields") or []) | missing)
        if not weather_eligible(row):
            row["weather_hazard_complete"] = False
            if row.get("weather_flagged_km") and row.get("weather_known_flagged_km") is None:
                row["weather_known_flagged_km"] = row["weather_flagged_km"]
            row["weather_flagged_km"] = None
            if row.get("weather_known_flagged_km") == 0:
                row["weather_known_flagged_km"] = None
            row["weather_nominal_flagged_km"] = None
            row["weather_buffer_only_km"] = None
            row["weather_km_by_severity"] = {
                level: km or None for level, km in (row.get("weather_km_by_severity") or {}).items()
            }
            if row.get("priority") == "within_checked_constraints":
                row.update(priority="requires_review", trade_off="insufficient_data")
    eligible = {(row["route"], row["departure_local"]) for row in report["comparisons"] if weather_eligible(row)}
    if "verified_options" in report:
        report["verified_options"] = [option for option in report["verified_options"]
                                      if (option["route"], option["departure_local"]) in eligible]
    windows = []
    for window in report.get("favorable_windows", []):
        departures = [time for time in window["departures_local"] if (window["route"], time) in eligible]
        if departures:
            windows.append({**window, "departures_local": departures})
    if "favorable_windows" in report:
        report["favorable_windows"] = windows
    return report


def prioritize(comparisons):
    """Group constraint outcomes first, then mark complete-data Pareto comparisons."""
    for row in comparisons:
        if row["road_status"] == "excluded":
            row["priority"] = "excluded_road"
        elif row["delivery_status"] in {"early", "late"}:
            row["priority"] = "outside_delivery_window"
        elif (row["road_status"] == "review" or row["delivery_status"] == "window_overlap"
              or not weather_eligible(row)):
            row["priority"] = "requires_review"
        else:
            row["priority"] = "within_checked_constraints"
        row["trade_off"] = "insufficient_data"
        if row["priority"] in {"excluded_road", "outside_delivery_window"}:
            row["trade_off"] = "outside_comparison_group"
    for row in comparisons:
        if (row["priority"] not in {"requires_review", "within_checked_constraints"}
            or not weather_eligible(row) or row["profit_cad"] is None):
            continue
        peers = [
            other for other in comparisons if other["priority"] == row["priority"]
            and other.get("weather_tier") == row.get("weather_tier")
            and other.get("weather_missing_grid_fields") == row.get("weather_missing_grid_fields")
            and weather_eligible(other) and other["profit_cad"] is not None
        ]
        weather, profit = row["weather_flagged_km"], row["profit_cad"]
        hazards = row["weather_km_by_hazard"]
        severity = severity_thresholds(row)
        dominated = any(
            peer["weather_flagged_km"] <= weather and peer["profit_cad"] >= profit
            and all(km <= hazards.get(flag, 0) for flag, km in peer["weather_km_by_hazard"].items())
            and all(a <= b for a, b in zip(severity_thresholds(peer), severity))
            and (peer["weather_flagged_km"] < weather or peer["profit_cad"] > profit
                 or severity_thresholds(peer) != severity
                 or any(peer["weather_km_by_hazard"].get(flag, 0) < km for flag, km in hazards.items()))
            for peer in peers
        )
        row["trade_off"] = "dominated" if dominated else "nondominated"
    order = ("within_checked_constraints", "requires_review", "outside_delivery_window", "excluded_road")
    return sorted(comparisons, key=lambda row: (
        order.index(row["priority"]), timestamp(row["departure_local"]), row["route"]
    ))


def severity_thresholds(row):
    bands = row["weather_km_by_severity"]
    return tuple(round(sum(bands[level] for level in LEVELS[i:]), 2) for i in range(1, len(LEVELS)))


def departure_windows(rows, now):
    """Find like-for-like departure samples with a strict weather improvement."""
    groups = {}
    for row in rows:
        if (row["priority"] != "within_checked_constraints" or not row.get("weather_fresh_until")
                or timestamp(row["weather_fresh_until"]) <= now
                or timestamp(row["departure_local"]) <= now
                or row["weather_tier"] not in {"gdps", "hourly"}
                or set(row["weather_missing_grid_fields"]) - {"visibility_km"}):
            continue
        groups.setdefault((row["route"], row["weather_tier"]), []).append(row)
    windows = []
    for (route, tier), choices in groups.items():
        def exposure(row):
            return (*reversed(severity_thresholds(row)), row["weather_flagged_km"])

        best = min(map(exposure, choices))
        if all(exposure(choice) == best for choice in choices):
            continue
        windows.append({
            "route": route, "tier": tier, "fresh_until": min(row["weather_fresh_until"] for row in choices),
            "tested_departures": len(choices), "departures_local": [
                row["departure_local"] for row in choices if exposure(row) == best
            ],
            "reason": "Lower forecast exposure among tested departures at the same forecast resolution. "
                      "Severity bands are compared from highest to lowest, then total flagged distance. "
                      "Road and weather evidence remain advisory.",
        })
    return windows
