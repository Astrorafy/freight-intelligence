"""Bounded provider calls and validation of external response structures."""

import csv
import io
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, UTC, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from .config import DESTINATION, ORIGIN, number

ORS = "https://api.heigit.org/openrouteservice/v2/directions/driving-hgv/geojson"
WEATHER = "https://api.weather.gc.ca/collections/citypageweather-realtime/items"
ROADS = "https://ws.mapserver.transports.gouv.qc.ca/swtq"
DIESEL = (
    "https://www.regie-energie.qc.ca/storage/app/media/consommateurs/informations-pratiques/"
    "prix-petrole/Tableaux/versions-telechargeables/region-administrative/carburant-diesel/"
    "prix-moyen-quotidien/diesel_moyen_reg_quot{year}.csv"
)
MAX_BYTES = 8 * 1024 * 1024
ROAD_PAGE_SIZE = 500
ROAD_TILE_LIMIT = 1500
ROAD_REQUEST_LIMIT = 64
ROAD_BYTE_LIMIT = 24 * 1024 * 1024


@dataclass
class RoadBatch:
    features: list = field(default_factory=list)
    snapshots: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    requests: int = 0
    tiles_completed: int = 0
    body_bytes: int = 0


class ProviderError(ValueError):
    """The provider response cannot be used."""

    def __init__(self, message: str, status: int | None = None, snapshot_id: int | None = None):
        super().__init__(message)
        self.status = status
        self.snapshot_id = snapshot_id


class Providers:
    def __init__(self, record, forecast_cache=None):
        self.record = record
        self.forecast_cache = forecast_cache
        self.forecast_updates = []

    def fetch(self, source, url, *, key=None, payload=None, road_batch=None, timeout=20, attempts=2):
        headers = {"User-Agent": "freight-intelligence-pilot/0.2"}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        request = Request(url, data=body, headers=headers)
        if key:
            request.add_unredirected_header("Authorization", key)
        for attempt in range(attempts):
            try:
                available = MAX_BYTES
                if road_batch is not None:
                    available = min(available, ROAD_BYTE_LIMIT - road_batch.body_bytes)
                    if available <= 0:
                        raise ProviderError(f"{source} reached the road response byte budget")
                with urlopen(request, timeout=timeout) as response:
                    raw = response.read(available + 1)
                    status = response.status
                    if road_batch is not None:
                        road_batch.body_bytes += len(raw)
                    if len(raw) > available:
                        self.record(source, url, status, None, "response exceeded size limit")
                        raise ProviderError(f"{source} response exceeded size limit")
                    if key and key.encode() in raw:
                        self.record(source, url, status, None, "response contained credential")
                        raise ProviderError(f"{source} response contained a credential and was discarded")
                return raw, self.record(source, url, status, raw, None)
            except HTTPError as exc:
                status = exc.code
                reason = {2016: "no route found", 2018: "unsupported request option"}.get(
                    routing_error_code(exc)
                ) if source == "routing" else None
                exc.close()
                # Error response bodies can echo request details. Store only allowlisted reasons.
                detail = f"HTTP {status}" + (f" ({reason})" if reason else "")
                snapshot = self.record(source, url, status, None, detail)
                if attempt + 1 >= attempts or status not in (500, 502, 503, 504):
                    raise ProviderError(f"{source} {detail}", status, snapshot) from None
            except (URLError, TimeoutError, OSError):
                self.record(source, url, None, None, "network request failed")
                if attempt + 1 >= attempts:
                    raise ProviderError(f"{source} network request failed") from None
            time.sleep(1)
        raise AssertionError("request retry loop exhausted")

    def forecast_response(self, source, url, max_age):
        cached = self.forecast_cache.get(url, max_age, datetime.now(UTC)) if self.forecast_cache else None
        if cached:
            raw, fetched = cached
            snapshot = self.record(source, url, 200, raw, "Cache hit; original retrieval in forecast_refresh")
        else:
            raw, snapshot = self.fetch(source, url)
            fetched = datetime.now(UTC)
            if self.forecast_cache and source == "weather_catalog" and b"_MSC_GDPS_AirTemp_" in raw:
                self.forecast_cache.put(url, raw, fetched)
        self.forecast_updates.append({"snapshot": snapshot, "source": source,
                                      "fetched_utc": fetched.isoformat(), "cache_hit": bool(cached)})
        return raw, snapshot, fetched

    def geojson(self, source, url, **kwargs):
        if source == "weather":
            raw, snapshot, fetched = self.forecast_response(source, url, timedelta(minutes=20))
        else:
            raw, snapshot = self.fetch(source, url, **kwargs)
        try:
            document = json.loads(raw)
            if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
                raise ValueError
            features = document["features"]
            if not isinstance(features, list) or any(
                not isinstance(f, dict) or f.get("type") != "Feature"
                or not isinstance(f.get("properties"), dict) for f in features
            ):
                raise ValueError
        except (ValueError, KeyError, UnicodeError) as exc:
            raise ProviderError(f"{source} returned invalid FeatureCollection") from exc
        if source == "weather" and self.forecast_cache:
            self.forecast_cache.put(url, raw, fetched)
        return document, snapshot

    def routing(self, truck, key, endpoints=(ORIGIN, DESTINATION), avoid=None):
        if not key:
            raise ProviderError("ORS_API_KEY is missing. Configure a free HeiGIT key.")
        if not key.isascii() or any(not 33 <= ord(char) <= 126 for char in key):
            raise ProviderError("ORS_API_KEY contains an invalid character. Re-enter the key locally.")
        fields = {
            "length": "length_m", "width": "width_m", "height": "height_m",
            "weight": "weight_t", "axleload": "max_axle_load_t", "hazmat": "hazmat",
        }
        payload = {
            "coordinates": endpoints, "radiuses": [75, 75], "instructions": True,
            "options": {"vehicle_type": "hgv",
                        "profile_params": {"restrictions": {k: truck[v] for k, v in fields.items()}}},
        }
        if avoid is not None:
            payload["options"]["avoid_polygons"] = avoid
            document, snapshot = self.geojson("routing", ORS, key=key, payload=payload)
            return document, snapshot, None
        try:
            document, snapshot = self.geojson(
                "routing", ORS, key=key,
                payload={**payload, "alternative_routes": {
                    "target_count": 2, "share_factor": 0.8, "weight_factor": 1.6
                }},
            )
        except ProviderError as exc:
            if exc.status != 400:
                raise
            document, snapshot = self.geojson("routing", ORS, key=key, payload=payload)
            return document, snapshot, "Alternative request rejected. Retried one HGV route."
        return document, snapshot, None

    def weather(self, bbox):
        query = urlencode({"f": "json", "limit": 100, "bbox": box_text(bbox)})
        document, snapshot = self.geojson("weather", f"{WEATHER}?{query}")
        if any(link.get("rel") == "next" for link in document.get("links", [])):
            raise ProviderError("Weather bounding box exceeded the pilot page limit.")
        return document["features"], snapshot

    def road_features(self, layer, boxes):
        result = RoadBatch()
        seen = set()
        pending = list(dict.fromkeys(boxes))
        while pending and result.requests < ROAD_REQUEST_LIMIT:
            bbox = pending.pop(0)
            query = {
                "service": "WFS", "version": "2.0.0", "request": "GetFeature",
                "typeNames": f"ms:{layer}",
                "bbox": f"{box_text(bbox)},urn:ogc:def:crs:OGC:1.3:CRS84",
                "srsname": "EPSG:4326",
            }
            try:
                result.requests += 1
                raw, snapshot = self.fetch(layer, f"{ROADS}?{urlencode({**query, 'resultType': 'hits'})}",
                                           road_batch=result)
                result.snapshots.append(snapshot)
                matched = int(ElementTree.fromstring(raw).attrib["numberMatched"])
                if matched < 0:
                    raise ValueError
            except (ProviderError, ElementTree.ParseError, KeyError, ValueError):
                matched = None
            if matched is not None and matched > ROAD_TILE_LIMIT:
                west, south, east, north = bbox
                if max(east - west, north - south) < .002:
                    result.issues.append(f"{layer}: dense tile could not be split further.")
                    continue
                if (east - west) * .7 >= north - south:
                    mid = (west + east) / 2
                    pending[:0] = [(west, south, mid, north), (mid, south, east, north)]
                else:
                    mid = (south + north) / 2
                    pending[:0] = [(west, south, east, mid), (west, mid, east, north)]
                continue
            tile_ids = set()
            for offset in range(0, ROAD_TILE_LIMIT + ROAD_PAGE_SIZE, ROAD_PAGE_SIZE):
                if result.requests >= ROAD_REQUEST_LIMIT:
                    result.issues.append(f"{layer}: request budget interrupted a tile.")
                    break
                result.requests += 1
                params = {**query, "outputformat": "geojson", "count": ROAD_PAGE_SIZE, "startIndex": offset}
                try:
                    page, snapshot = self.geojson(layer, f"{ROADS}?{urlencode(params)}", road_batch=result)
                except ProviderError as exc:
                    result.issues.append(f"{layer}: tile {box_text(bbox)} at offset {offset}: {exc}")
                    break
                result.snapshots.append(snapshot)
                features = page["features"]
                identities = [road_identity(layer, feature) for feature in features]
                if len(set(identities)) != len(identities) or tile_ids.intersection(identities):
                    result.issues.append(f"{layer}: repeated records inside a tile.")
                    break
                tile_ids.update(identities)
                for identity, feature in zip(identities, features):
                    if identity not in seen:
                        seen.add(identity)
                        result.features.append(feature)
                if len(features) < ROAD_PAGE_SIZE or (matched is not None and len(tile_ids) >= matched):
                    page_total = page.get("numberMatched")
                    expected = [n for n in (matched, page_total) if type(n) is int]
                    if any(len(tile_ids) != n for n in expected):
                        result.issues.append(f"{layer}: tile count disagrees with provider total.")
                    else:
                        result.tiles_completed += 1
                    break
            else:
                result.issues.append(f"{layer}: tile page limit reached.")
        if pending:
            result.issues.append(f"{layer}: request budget left {len(pending)} tiles unchecked.")
        return result

    def diesel(self, today):
        for year in (today.year, today.year - 1):
            url = DIESEL.format(year=year)
            try:
                raw, snapshot = self.fetch("diesel", url)
                price = parse_diesel(raw, today)
                return {**price, "source": url, "snapshot_id": snapshot}
            except ProviderError as exc:
                if exc.status not in (404, None) or (today.month != 1):
                    raise
        raise ProviderError("No recent Montérégie diesel benchmark.")


def box_text(bounds):
    return ",".join(f"{value:.6f}" for value in bounds)


def routing_error_code(response):
    try:
        code = json.loads(response.read(65_536))["error"]["code"]
        return code if type(code) is int else None
    except (KeyError, TypeError, ValueError, OSError):
        return None


def road_identity(layer, feature):
    identity = feature["properties"].get("objectid") if layer == "aq_camion" else feature.get("id")
    return str(identity) if identity is not None else json.dumps(feature, sort_keys=True)


def parse_diesel(raw: bytes, today: date) -> dict:
    try:
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
        if not any("¢/litre" in cell for row in rows for cell in row):
            raise ValueError("missing cents-per-litre unit")
        header, region_column = next(
            (row, i) for row in rows for i, cell in enumerate(row) if cell.strip() == "Régions"
        )
        region, = [row for row in rows if len(row) > region_column and
                   re.fullmatch(r"\d+\.\s*Montérégie", row[region_column].strip())]
        if len(region) != len(header):
            raise ValueError("misaligned region and dates")
        prices = {}
        for label, value in zip(header[region_column + 1:], region[region_column + 1:]):
            label, value = label.strip(), value.strip()
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", label) or value in ("", "-", "—"):
                continue
            day = date.fromisoformat(label)
            if day in prices:
                raise ValueError("duplicate date")
            if day <= today:
                prices[day] = number(float(value.replace(",", ".")), "diesel cents per litre", 0.01)
        day = max(prices)
        if (today - day).days > 10:
            raise ValueError("published observation is older than 10 days")
    except (ValueError, StopIteration, csv.Error) as exc:
        raise ProviderError(f"Montérégie diesel benchmark unavailable ({exc}).") from exc
    return {"kind": "published_posted_average", "region": "Montérégie",
            "observed_on": day.isoformat(), "age_days": (today - day).days,
            "cad_per_l": prices[day] / 100}
