"""Validate pilot inputs before contacting providers."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .weather_policy import severity_policy

LOCAL = ZoneInfo("America/Toronto")
ORIGIN = (-73.439, 45.591)
DESTINATION = (-72.965, 45.628)
PICKUP_BOUNDS = (-73.515, 45.535, -73.375, 45.665)
DELIVERY_BOUNDS = (-73.075, 45.545, -72.855, 45.710)


@dataclass(frozen=True)
class Stop:
    coordinates: tuple[float, float]
    access: str = "through"
    evidence: dict | None = None

    @classmethod
    def load(cls, value, bounds, label):
        lon, lat = value["coordinates"]
        w, s, e, n = bounds
        if any(type(x) not in (float, int) or not isfinite(x) for x in (lon, lat)) or not (
            w <= lon <= e and s <= lat <= n
        ):
            raise ValueError(f"{label} must have longitude/latitude within its pilot area.")
        access = value.get("access", "through")
        evidence = value.get("evidence")
        if access == "through" and evidence is None:
            return cls((lon, lat))
        if access != "local_service" or not isinstance(evidence, dict):
            raise ValueError(f"{label} local_service requires documented stop-specific evidence.")
        ids = evidence.get("segment_ids")
        source = urlsplit(evidence.get("official_source", ""))
        if (source.scheme != "https" or not source.hostname or source.username or source.password
            or source.query or source.fragment
            or not isinstance(ids, list) or not ids
            or any(not isinstance(i, str) or not i.strip() for i in ids)
            or any(not isinstance(evidence.get(k), str) or not evidence[k].strip()
                   for k in ("regulation", "basis"))):
            raise ValueError(f"{label} evidence needs an HTTPS official source, regulation, basis and segment IDs.")
        return cls((lon, lat), access, {k: evidence[k] for k in
                   ("official_source", "regulation", "basis", "segment_ids")})


def timestamp(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("Use ISO timestamps with a UTC offset.")
    return result.astimezone(UTC)


def number(value: object, label: str, minimum: float = 0) -> float:
    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not isfinite(value) or value < minimum
    ):
        raise ValueError(f"{label} must be a finite number of at least {minimum}.")
    return float(value)


@dataclass(frozen=True)
class Config:
    truck: dict
    costs: dict
    departures: tuple[datetime, ...]
    delivery_start: datetime
    delivery_end: datetime
    eta_buffer: timedelta
    stop_minutes: float
    weather_severity: dict = field(default_factory=lambda: severity_policy({}))
    pickup: Stop = field(default_factory=lambda: Stop(ORIGIN))
    delivery: Stop = field(default_factory=lambda: Stop(DESTINATION))
    vehicle_context: dict | None = None

    @classmethod
    def load(cls, path: Path, now: datetime) -> "Config":
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8-sig")), now)

    @classmethod
    def from_dict(cls, data: dict, now: datetime) -> "Config":
        if not isinstance(data, dict):
            raise ValueError("Config must be a JSON object.")
        truck = data["truck"]
        if truck["axles"] != 5 or type(truck["axles"]) is not int:
            raise ValueError("The pilot supports a five-axle tractor-trailer.")
        if type(truck["hazmat"]) is not bool:
            raise ValueError("hazmat must be true or false.")
        if truck.get("local_delivery", False) is not False:
            raise ValueError("Replace the legacy local_delivery setting with evidence at the applicable stop.")
        truck = {
            "axles": 5,
            "hazmat": truck["hazmat"],
            **{k: number(truck[k], k, 0.01) for k in
               ("length_m", "width_m", "height_m", "weight_t", "max_axle_load_t", "liters_per_100km")},
        }
        if truck["max_axle_load_t"] > truck["weight_t"]:
            raise ValueError("Maximum axle load must be at most gross vehicle weight.")
        costs = {
            k: number(data["costs"][k], k) for k in
            ("revenue_cad", "labor_cad_per_hour", "nonfuel_cad_per_km", "fixed_trip_cad")
        }
        company = data["costs"].get("company_diesel_cad_per_l")
        costs["company_diesel_cad_per_l"] = number(company, "company diesel price", .01) if company is not None else None
        source = data["costs"].get("company_diesel_source")
        if company is not None and (not isinstance(source, str) or not source.strip() or len(source.strip()) > 250):
            raise ValueError("Enter a source for the company diesel price (maximum 250 characters).")
        costs["company_diesel_source"] = source.strip() if company is not None else None
        benchmark = data["costs"].get("use_public_diesel_benchmark", False)
        if type(benchmark) is not bool:
            raise ValueError("Choose whether to use the public diesel benchmark.")
        costs["use_public_diesel_benchmark"] = benchmark
        fallback = data["costs"].get("diesel_fallback_cad_per_l")
        costs["diesel_fallback_cad_per_l"] = (
            number(fallback, "diesel_fallback_cad_per_l", 0.01) if fallback is not None else None
        )
        departures = tuple(sorted({timestamp(t) for t in data["departures"]}))
        if not 2 <= len(departures) <= 10 or any(
            not now <= t <= now + timedelta(days=7) for t in departures
        ):
            raise ValueError("Provide two to ten distinct future departures within seven days.")
        start, end = map(timestamp, data["delivery_window"])
        if start >= end:
            raise ValueError("Delivery window must have an increasing start and end.")
        buffer_minutes = number(data.get("eta_buffer_minutes", 15), "eta_buffer_minutes")
        stop_minutes = number(data.get("pre_departure_stop_minutes", 0), "pre_departure_stop_minutes")
        policy = severity_policy(data.get("weather_severity", {}))
        pickup = Stop.load(data.get("pickup", {"coordinates": ORIGIN}),
                           PICKUP_BOUNDS, "Pickup")
        delivery = Stop.load(data.get("delivery", {"coordinates": DESTINATION}),
                             DELIVERY_BOUNDS, "Delivery")
        return cls(truck, costs, departures, start, end, timedelta(minutes=buffer_minutes),
                   stop_minutes, policy, pickup, delivery)
