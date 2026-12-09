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
                    hours[valid] = condition
                except (AttributeError, TypeError, KeyError, ValueError):
                    rejected += 1
            if not hours:
                raise ValueError("no usable hourly forecasts")
            sites.append((point, props["name"]["en"], issued, hours))
        except (AttributeError, TypeError, KeyError, ValueError, GEOSException):
            rejected += 1
    return sites, rejected


def weather_exposure(route, moving_at, buffer, sites, policy=None):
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
        item = {"segment": index + 1, "passage_utc": at.isoformat(),
                "from_utc": start.isoformat(), "to_utc": end.isoformat(),
                "km": route.meters / (1000 * count), "coverage": "missing", "hours": [],
                "nominal_severity": "unknown", "window_severity": "unknown",
                "known_window_severity": None, "buffer_only_flags": []}
        if sites:
            location, name, issued, hours = min(sites, key=lambda site: point.distance(site[0]))
            distance = point.distance(location)
            item.update(site=name, site_distance_km=round(distance / 1000, 2),
                        issued_utc=issued.isoformat(), lead_hours=round((at - issued).total_seconds() / 3600, 2))
            if distance <= MAX_WEATHER_DISTANCE_M:
                cursor = start
                for valid, condition in sorted(hours.items()):
                    lo, hi = valid - WEATHER_HALF_HOUR, valid + WEATHER_HALF_HOUR
                    if lo < end and hi > start:
                        severity, hazards = classify(condition, policy)
                        if severity != "unknown" and lo <= cursor < hi:
                            cursor = hi
                        nominal = lo <= at < hi
                        unbuffered = lo < unbuffered_end and hi > unbuffered_start
                        item["hours"].append({"valid_utc": valid.isoformat(), "condition": condition,
                                              "flags": sorted(hazards), "severity": severity,
                                              "hazard_severity": hazards, "nominal_match": nominal,
                                              "unbuffered_match": unbuffered})
                        if nominal:
                            item["nominal_severity"] = severity
                if cursor >= end:
                    item["coverage"] = "full"
                elif item["hours"]:
                    item["coverage"] = "partial"
                levels = [h["severity"] for h in item["hours"] if h["severity"] in LEVELS]
                if levels:
                    item["known_window_severity"] = max(levels, key=LEVELS.index)
                if item["coverage"] == "full":
                    item["window_severity"] = item["known_window_severity"] or "no_flags"
                core_flags = {flag for h in item["hours"] if h["unbuffered_match"] for flag in h["flags"]}
                item["buffer_only_flags"] = sorted(
                    {flag for h in item["hours"] for flag in h["flags"]} - core_flags
                )
        evidence.append(item)
    covered_km = sum(item["km"] for item in evidence if item["coverage"] == "full")
    hazard_km = {}
    flagged_km = 0.0
    nominal_flagged_km = 0.0
    buffer_only_km = 0.0
    severity_km = dict.fromkeys(LEVELS, 0.0)
    complete = all(item["coverage"] == "full" for item in evidence)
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
    return {
        "fully_covered_pct": round(100 * covered_km / (route.meters / 1000), 1),
        "flagged_km": round(flagged_km, 2) if complete else None,
        "known_flagged_km": round(flagged_km, 2) if flagged_km or complete else None,
        "nominal_flagged_km": round(nominal_flagged_km, 2) if nominal_complete else None,
        "buffer_only_km": round(buffer_only_km, 2) if complete else None,
        "km_by_severity": {level: round(km, 2) if complete or km else None
                           for level, km in severity_km.items()},
        "unknown_km": round(sum(item["km"] for item in evidence if item["coverage"] != "full"), 2),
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


def compare(route, departure, config, diesel, sites, road_matches, road_available):
    moving_at = departure + timedelta(minutes=config.stop_minutes)
    arrival = moving_at + timedelta(seconds=route.seconds)
    earliest = max(moving_at, arrival - config.eta_buffer)
    latest = arrival + config.eta_buffer
    if latest < config.delivery_start:
        delivery = "early"
    elif earliest > config.delivery_end:
        delivery = "late"
    elif earliest >= config.delivery_start and latest <= config.delivery_end:
        delivery = "within_window"
    else:
        delivery = "window_overlap"
    restrictions, warnings, network_pct = road_matches
    if any(item["classification"] == "excluded" for item in restrictions):
        road = "excluded"
    elif (not road_available or any(item["classification"] == "review" for item in restrictions)
          or warnings or network_pct is None or network_pct < 99):
        road = "review"
    else:
        road = "no_issue_found_in_checked_layers"

    km = route.meters / 1000
    liters = km * config.truck["liters_per_100km"] / 100
    costs = config.costs
    fuel = liters * diesel["cad_per_l"] if diesel else None
    labor = (arrival - departure).total_seconds() / 3600 * costs["labor_cad_per_hour"]
    distance_cost = km * costs["nonfuel_cad_per_km"]
    operating = labor + distance_cost + costs["fixed_trip_cad"]
    total = operating + fuel if fuel is not None else None
    profit = costs["revenue_cad"] - total if total is not None else None
    exposure = weather_exposure(route, moving_at, config.eta_buffer, sites, config.weather_severity)
    gaps = []
    if exposure["fully_covered_pct"] < 100:
        gaps.append("Hourly forecast does not cover the full passage window along the route.")
    if road == "review":
        gaps.append("Review road matches, conditions and network coverage before dispatch.")
    if not road_available:
        gaps.append("One or more road sources are partial or unavailable. Check road source coverage.")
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
        "timing": route.timing_method, "fuel_l": round(liters, 2),
        "fuel_cad": round(fuel, 2) if fuel is not None else None,
        "labor_cad": round(labor, 2), "nonfuel_distance_cad": round(distance_cost, 2),
        "fixed_trip_cad": costs["fixed_trip_cad"], "operating_excluding_fuel_cad": round(operating, 2),
        "total_cost_cad": round(total, 2) if total is not None else None,
        "revenue_cad": costs["revenue_cad"], "profit_cad": round(profit, 2) if profit is not None else None,
        "weather_flagged_km": exposure["flagged_km"], "weather_coverage_pct": exposure["fully_covered_pct"],
        "weather_known_flagged_km": exposure["known_flagged_km"],
        "weather_nominal_flagged_km": exposure["nominal_flagged_km"],
        "weather_buffer_only_km": exposure["buffer_only_km"],
        "weather_unknown_km": exposure["unknown_km"], "weather_km_by_severity": exposure["km_by_severity"],
        "hazards": list(exposure["hazard_km"]), "weather_km_by_hazard": exposure["hazard_km"],
        "weather_segments": exposure["segments"], "gaps": gaps,
        "restrictions": restrictions, "warnings": [
            {**warning, "estimated_passage_local": (
                moving_at + timedelta(seconds=warning["offset_s"])
            ).astimezone(LOCAL).isoformat(),
             "classification": "review", "timing_note": "Verify direction and effective time with Québec 511."}
            for warning in warnings
        ],
    }


def prioritize(comparisons):
    """Group constraint outcomes first, then mark complete-data Pareto comparisons."""
    for row in comparisons:
        if row["road_status"] == "excluded":
            row["priority"] = "excluded_road"
        elif row["delivery_status"] in {"early", "late"}:
            row["priority"] = "outside_delivery_window"
        elif (row["road_status"] == "review" or row["delivery_status"] == "window_overlap"
              or row["weather_flagged_km"] is None):
            row["priority"] = "requires_review"
        else:
            row["priority"] = "within_checked_constraints"
        row["trade_off"] = "insufficient_data"
        if row["priority"] in {"excluded_road", "outside_delivery_window"}:
            row["trade_off"] = "outside_comparison_group"
    for row in comparisons:
        if (row["priority"] not in {"requires_review", "within_checked_constraints"}
            or row["weather_flagged_km"] is None or row["profit_cad"] is None):
            continue
        peers = [
            other for other in comparisons if other["priority"] == row["priority"]
            and other["weather_flagged_km"] is not None and other["profit_cad"] is not None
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
