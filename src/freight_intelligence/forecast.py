"""ECCC GDPS point forecasts and persistent forecast response caching."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from math import isfinite
from urllib.parse import urlencode

from .config import timestamp
from .providers import ProviderError, Providers
from .weather_policy import LEVELS

CITY_MAX_AGE = timedelta(hours=12)
GRID_MAX_AGE = timedelta(hours=24)
GRID_INTERVAL = timedelta(hours=6)
GRID_START = timedelta(hours=18)
GRID = "https://geo.weather.gc.ca/geomet?"
CATALOG = "https://dd.weather.gc.ca/today/model_gdps/15km/"
LAYERS = {
    "temperature_c": ("AirTemp_2m", "TEMPERATURE-LINEAR", "[°C]", -100, 65),
    "precip_mm_6h": ("Precip-Accum6h", "CAPA24-LINEAR", "[mm]", 0, 1000),
    "snow_water_mm_6h": ("Snow-Accum6h", "Snow-Accum_0to100cm_BlueRed", "[mm]", 0, 1000),
    "gust_kmh": ("WindGust-Max_10m", "GUST_MS2KMH-LINEAR", "[m/s]", 0, 150),
    "precip_type": ("PrecipType-Significant6h", "SIGPRECIPITATIONTYPE", "", 0, 0),
}
PRECIP_TYPES = {
    "rain": "Rain", "snow": "Snow", "freezing rain": "Freezing rain", "ice pellets": "Ice pellets",
    "pluie": "Rain", "neige": "Snow", "pluie verglaçante": "Freezing rain", "grésil": "Ice pellets",
}
MAX_GRID_REQUESTS = 160


class ForecastCache:
    """Cache public weather responses while preserving original retrieval time."""

    def __init__(self, connection):
        self.db = connection
        with self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS forecast_cache (
                url TEXT PRIMARY KEY, fetched_utc TEXT NOT NULL, body BLOB NOT NULL
            )""")
            self.db.execute("DELETE FROM forecast_cache WHERE fetched_utc < ?",
                            ((datetime.now(UTC) - timedelta(days=3)).isoformat(),))

    def get(self, url, max_age, now):
        row = self.db.execute("SELECT fetched_utc, body FROM forecast_cache WHERE url=?", (url,)).fetchone()
        if row:
            fetched = timestamp(row[0])
            if timedelta(0) <= now - fetched < max_age:
                return row[1], fetched
        return None

    def put(self, url, body, fetched):
        with self.db:
            self.db.execute("""INSERT INTO forecast_cache VALUES (?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET fetched_utc=excluded.fetched_utc, body=excluded.body""",
                            (url, fetched.isoformat(), body))


def zulu(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def six_hour_ends(start, end):
    """Find the accumulation windows [valid-6h, valid) overlapping the passage."""
    valid = start.replace(hour=(start.hour // 6) * 6, minute=0, second=0, microsecond=0) + GRID_INTERVAL
    while valid - GRID_INTERVAL < end:
        yield valid
        valid += GRID_INTERVAL


def grid_point(lon_lat):
    return tuple(round(round(coord / .15) * .15, 2) for coord in lon_lat)


def point_url(field, cell, valid, issued):
    suffix, style, *_ = LAYERS[field]
    layer = "GDPS_15km_" + suffix
    x, y = cell
    query = {
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetFeatureInfo", "CRS": "EPSG:4326",
        "BBOX": f"{y-.3:.2f},{x-.3:.2f},{y+.3:.2f},{x+.3:.2f}",
        "WIDTH": 11, "HEIGHT": 11, "I": 5, "J": 5,
        "LAYERS": layer, "QUERY_LAYERS": layer, "INFO_FORMAT": "application/json", "STYLES": style,
        "TIME": zulu(valid), "DIM_REFERENCE_TIME": zulu(issued),
    }
    return GRID + urlencode(query)


def point_value(raw, field, cell, valid, issued):
    suffix, _, unit, lower, upper = LAYERS[field]
    try:
        doc = json.loads(raw)
        if doc["layer"] != "GDPS_15km_" + suffix or doc["type"] != "FeatureCollection":
            return None
        item, = doc["features"]
        coords = item["geometry"]["coordinates"]
        props = item["properties"]
        if (item["geometry"]["type"] != "Point" or len(coords) != 2
                or any(not isfinite(a) or abs(a - b) > .01 for a, b in zip(coords, cell))
                or timestamp(props["time"]) != valid or timestamp(props["dim_reference_time"]) != issued):
            return None
        if field == "precip_type":
            return PRECIP_TYPES.get(props["class"].strip().casefold())
        value = props["value"]
        if unit not in props["title_en"] or type(value) not in (int, float) or not lower <= value <= upper:
            return None
        return round(value * (3.6 if field == "gust_kmh" else 1), 2)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def missing_hazard_fields(fields):
    required = {"temperature_c", "precip_mm_6h", "gust_kmh"}
    if fields.get("precip_mm_6h") != 0:
        required.update({"precip_type", "snow_water_mm_6h"})
    return sorted(field for field in required if fields.get(field) is None)


def point_assessment(fields, policy):
    hazards = {}
    precip, phase = fields.get("precip_mm_6h"), fields.get("precip_type")
    if phase in ("Freezing rain", "Ice pellets"):
        hazards["freezing precipitation"] = policy["freezing precipitation"]
    if phase == "Snow" or (fields.get("snow_water_mm_6h") or 0) > 0:
        hazards["snow"] = policy["snow"]
    if phase == "Rain":
        hazards["rain"] = policy["rain"]
    if precip is not None and precip > 0 and phase is None:
        hazards["precipitation (phase unknown)"] = policy["rain"]
    if (fields.get("gust_kmh") or 0) >= 60:
        hazards["wind"] = policy["wind"]
    complete = precip is not None and fields.get("temperature_c") is not None
    severity = max(hazards.values(), key=LEVELS.index) if hazards else (
        "unknown" if missing_hazard_fields(fields) else "no_flags"
    )
    return severity, hazards, complete


class GridForecast:
    """Prefetch a bounded set of route cells and keep one model run per comparison batch."""

    def __init__(self, provider, now):
        self.provider = provider
        self.now = now
        self.issued = None
        self.fields = {}
        self.snapshots = []
        self.updates = []
        self.skipped = 0

    def discover(self):
        cycle = self.now.replace(hour=(self.now.hour // 12) * 12, minute=0, second=0, microsecond=0)
        for issued in (cycle, cycle - timedelta(hours=12)):
            if self.now - issued >= GRID_MAX_AGE:
                continue
            url = CATALOG + issued.strftime("%H") + "/168/"
            try:
                body, snapshot, _ = self.provider.forecast_response(
                    "weather_catalog", url, timedelta(minutes=20)
                )
            except ProviderError:
                continue
            self.snapshots.append(snapshot)
            token = issued.strftime("%Y%m%dT%HZ") + "_MSC_GDPS_AirTemp_AGL-2m_LatLon0.15_PT168H.grib2"
            if token.encode() in body:
                self.issued = issued
                return

    def load(self, requests):
        if not requests:
            return
        self.discover()
        if self.issued is None:
            return
        pairs = sorted((cell, valid) for cell, valid in requests
                       if self.issued < valid <= self.issued + timedelta(hours=240))
        # Reserve space for temperature and precipitation on all selected cells.
        tasks = [(field, cell, valid) for field in LAYERS for cell, valid in pairs]
        self.skipped = max(0, len(tasks) - MAX_GRID_REQUESTS)
        misses = []
        observed = datetime.now(UTC)
        cache = self.provider.forecast_cache
        for field, cell, valid in tasks[:MAX_GRID_REQUESTS]:
            url = point_url(field, cell, valid, self.issued)
            cached = cache.get(url, timedelta(hours=18), observed) if cache else None
            if cached:
                raw, fetched = cached
                self.save_field(field, cell, valid, url, raw, fetched, cache_hit=True)
            else:
                misses.append((field, cell, valid, url))
        # Worker threads fetch public responses. SQLite writes stay on the caller's thread.
        def download(task):
            field, _, _, url = task
            try:
                raw, _ = Providers(lambda *_: None).fetch("weather_grid", url, timeout=10,
                                                                    attempts=2 if field in {"temperature_c", "precip_mm_6h"} else 1)
                return raw, datetime.now(UTC), None
            except ProviderError as exc:
                return None, datetime.now(UTC), exc

        with ThreadPoolExecutor(max_workers=4) as workers:
            for (field, cell, valid, url), (raw, fetched, error) in zip(misses, workers.map(download, misses)):
                if raw is None:
                    self.snapshots.append(self.provider.record("weather_grid", url, error.status, None, str(error)))
                    continue
                self.save_field(field, cell, valid, url, raw, fetched)

    def save_field(self, field, cell, valid, url, raw, fetched, cache_hit=False):
        value = point_value(raw, field, cell, valid, self.issued)
        snapshot = self.provider.record("weather_grid", url, 200, raw,
                                        "Missing or unmatched grid value" if value is None else None)
        self.snapshots.append(snapshot)
        self.updates.append({"snapshot": snapshot, "source": "weather_grid",
                             "fetched_utc": fetched.isoformat(), "cache_hit": cache_hit,
                             "usable": value is not None})
        if value is not None:
            self.fields.setdefault((cell, valid), {})[field] = value
            if self.provider.forecast_cache and not cache_hit:
                self.provider.forecast_cache.put(url, raw, fetched)

    def periods(self, lon_lat, start, end, policy):
        cell = grid_point(lon_lat)
        for valid in six_hour_ends(start, end):
            fields = self.fields.get((cell, valid))
            if not fields:
                continue
            severity, hazards, complete = point_assessment(fields, policy)
            values = {**dict.fromkeys(LAYERS), "visibility_km": None, **fields}
            missing = missing_hazard_fields(values)
            yield (valid - GRID_INTERVAL, valid, {
                "valid_utc": zulu(valid), "issued_utc": zulu(self.issued), "source": "GDPS",
                "time_resolution_hours": 6, "grid_resolution_km": 15, "grid_lon_lat": cell,
                "lead_hours": (valid - self.issued).total_seconds() / 3600,
                "condition": ", ".join(hazards) or ("Required hazard data missing" if missing else "No flags in assessed GDPS fields"),
                "fields": values, "severity": severity, "hazard_severity": hazards,
                "flags": sorted(hazards), "classified": complete, "hazard_complete": not missing,
                "missing_hazard_fields": missing,
            })
