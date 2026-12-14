"""Fuel market evidence, corridor station screening and one-stop trip economics."""

import csv
import gzip
import io
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from math import isfinite

from shapely.geometry import LineString, Point

from .analysis import geometry, project
from .config import LOCAL, number, timestamp
from .fleet import clean_text
from .providers import DIESEL, ProviderError, Providers

STATION_URL = "https://regieessencequebec.ca/stations.geojson.gz"
PRICE_PORTAL = "https://regieessencequebec.ca/"
READING_MAX_AGE = timedelta(hours=24)
QUOTE_MAX_AGE = timedelta(hours=24)
STATION_MAX_AGE = timedelta(days=1)
MARKET_MAX_AGE = timedelta(hours=12)


def parse_regional_prices(raw, today):
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
    if not any("¢/litre" in cell for row in rows for cell in row):
        raise ValueError("Missing cents-per-litre unit.")
    header, column = next(((row, i) for row in rows for i, cell in enumerate(row)
                           if cell.strip() == "Régions"), ([], -1))
    if column < 0:
        raise ValueError("Missing regional price header.")
    dates = [(index, date.fromisoformat(label.strip())) for index, label in enumerate(header)
             if index > column and re.fullmatch(r"\d{4}-\d\d-\d\d", label.strip())]
    if not dates or len({day for _, day in dates}) != len(dates):
        raise ValueError("Missing or duplicate price dates.")
    regions = {}
    for row in rows:
        match = re.fullmatch(r"(\d{1,2})\.\s*(.+)", row[column].strip()) if len(row) > column else None
        if not match:
            continue
        code, name = match.groups()
        code = code.zfill(2)
        if code in regions or len(row) != len(header):
            raise ValueError("Duplicate region or misaligned price row.")
        values = []
        for index, day in dates:
            cell = row[index].strip()
            if day > today or cell in {"", "-", "—", "–", "n.d.", "n.d", "ND"}:
                continue
            price = number(float(cell.replace(",", ".")), "diesel price", .01) / 100
            values.append({"date": day.isoformat(), "cad_per_l": price})
        regions[code] = {"code": code, "name": name, "observations": sorted(values, key=lambda row: row["date"])}
    if not regions or not any(region["observations"] for region in regions.values()):
        raise ValueError("No published regional diesel observations.")
    return regions


def market_series(datasets, today):
    merged = {}
    for source, regions in datasets:
        for code, region in regions.items():
            record = merged.setdefault(code, {"name": region["name"], "observations": {}})
            for row in region["observations"]:
                record["observations"][row["date"]] = {**row, "source": source}
    series = []
    for code, region in sorted(merged.items()):
        values = sorted(region["observations"].values(), key=lambda row: row["date"])
        if not values:
            continue
        latest = values[-1]
        age = (today - date.fromisoformat(latest["date"])).days
        by_month = defaultdict(list)
        for observation in values:
            by_month[observation["date"][:7]].append(observation["cad_per_l"])
        series.append({"code": code, "name": region["name"], "latest": latest, "age_days": age,
                       "status": "outdated" if age > 10 else "published",
                       "daily": values[-90:],
                       "monthly": [{"month": month, "cad_per_l": round(sum(prices)/len(prices), 4),
                                    "observations": len(prices)} for month, prices in sorted(by_month.items())]})
    return series


def parse_stations(raw):
    if raw.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
            raw = compressed.read(5_000_001)
    if len(raw) > 5_000_000:
        raise ValueError("Station publication exceeds the size limit.")
    document = json.loads(raw)
    if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
        raise ValueError("Invalid Régie station publication.")
    features = document.get("features")
    metadata = document.get("metadata")
    if not isinstance(features, list) or not isinstance(metadata, dict) or metadata.get("total_stations") != len(features):
        raise ValueError("Incomplete Régie station publication.")
    generated = timestamp(metadata["generated_at"])
    if generated > datetime.now(UTC) + timedelta(minutes=5):
        raise ValueError("The station publication is future-dated.")
    stations = {}
    for feature in features:
        if not isinstance(feature, dict):
            continue
        location, props = feature.get("geometry"), feature.get("properties")
        if not isinstance(location, dict) or location.get("type") != "Point" or not isinstance(props, dict):
            continue
        coords = location.get("coordinates")
        if (not isinstance(coords, list) or len(coords) != 2
                or not all(type(v) in (int, float) and isfinite(v) for v in coords)):
            continue
        lon, lat = coords
        if not -73.47 <= lon <= -72.96 or not 45.52 <= lat <= 45.68 or props.get("Status") != "En opération":
            continue
        address = props.get("Address")
        if not isinstance(address, str) or not address.strip():
            continue
        entries = props.get("Prices")
        diesel, price = "unknown", None
        for item in entries if isinstance(entries, list) else []:
            if not isinstance(item, dict) or item.get("GasType") != "Diesel":
                continue
            posted = item.get("Price")
            match = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*¢", posted.strip()) if isinstance(posted, str) else None
            if item.get("IsAvailable") is True and match:
                price = number(float(match.group(1).replace(",", ".")), "posted diesel price", .01) / 100
                diesel = "reported"
            elif item.get("IsAvailable") is False:
                diesel = "reported unavailable"
            break
        # Public address plus coordinates identifies a station without relying on an undocumented ID.
        identifier = sha256(f"{address.casefold()}:{lon}:{lat}".encode()).hexdigest()[:24]
        name = next((props[key] for key in ("brand", "Name") if isinstance(props.get(key), str) and props[key].strip()),
                    address)
        stations[identifier] = {"id": identifier, "name": name, "address": address,
                                "coordinates": coords, "diesel": diesel, "truck_access": "unverified",
                                "posted_price_cad_per_l": price, "published_utc": generated.isoformat()}
    return list(stations.values())


def route_stations(feature, stations, length_km):
    line = project(geometry(feature, {"LineString"}))
    if not isinstance(line, LineString) or not line.length:
        return []
    matches = []
    for station in stations:
        point = project(Point(station["coordinates"]))
        separation = line.distance(point) / 1000
        if separation <= 3:
            progress = line.project(point) / line.length
            matches.append({**station, "offset_km": round(separation, 3),
                            "route_km": round(progress * length_km, 3)})
    return sorted(matches, key=lambda row: (row["route_km"], row["offset_km"]))


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS fuel_source_cache (
        source TEXT PRIMARY KEY, fetched_utc TEXT NOT NULL, body BLOB NOT NULL, source_url TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS fuel_profiles (
        vehicle_id TEXT PRIMARY KEY REFERENCES vehicles(id), payload TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS fuel_scenarios (
        id INTEGER PRIMARY KEY, run_id TEXT NOT NULL, route INTEGER NOT NULL, departure TEXT NOT NULL,
        created_utc TEXT NOT NULL, payload TEXT NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS fuel_scenario_route
        ON fuel_scenarios(run_id,route,departure,id)""")


def read_source(db, key):
    row = db.execute("SELECT body,fetched_utc,source_url FROM fuel_source_cache WHERE source=?", (key,)).fetchone()
    return (row[0], timestamp(row[1]), row[2]) if row else (None, None, None)


def refresh_source(url, parse):
    provider = Providers(lambda *_: None)
    raw, _ = provider.fetch("fuel", url, timeout=22, attempts=1)
    parse(raw)
    return raw


def get_profile(db, vehicle_id):
    row = db.execute("SELECT payload FROM fuel_profiles WHERE vehicle_id=?", (vehicle_id,)).fetchone()
    return json.loads(row[0]) if row else None


def save_profile(db, vehicle, values, now):
    if vehicle["archived"] or vehicle["fuel_type"] != "Diesel":
        raise ValueError("Fuel records require an active diesel fleet vehicle.")
    reserve = number(values["reserve_l"], "reserve litres")
    level = values.get("level_l")
    level = number(level, "recorded fuel litres") if level is not None else None
    if reserve > vehicle["tank_l"] or (level is not None and level > vehicle["tank_l"]):
        raise ValueError("Fuel level and reserve must fit the tank.")
    source = values.get("source")
    observed = timestamp(values["observed_at"]) if level is not None else None
    if level is not None and (observed > now or source not in {"Observed reading", "Manual estimate"}):
        raise ValueError("Record a past or current reading and its source.")
    price = values.get("company_price")
    price = number(price, "company diesel price", .01) if price is not None else None
    price_source = clean_text(values.get("company_price_source", ""), "company price source", 250) if price else None
    consumption = values.get("consumption_l_100km")
    consumption = number(consumption, "company fuel consumption", .01) if consumption is not None else None
    profile = {"vehicle_id": vehicle["id"], "reserve_l": reserve, "level_l": level,
               "source": source if observed else None, "observed_at": observed.isoformat() if observed else None,
               "company_price": price, "company_price_source": price_source,
               "consumption_l_100km": consumption, "updated_utc": now.isoformat()}
    db.execute("""INSERT INTO fuel_profiles VALUES (?,?) ON CONFLICT(vehicle_id)
        DO UPDATE SET payload=excluded.payload""", (vehicle["id"], json.dumps(profile)))
    return profile


def reserve_check(vehicle, profile, scenario, now):
    if (not profile or profile["level_l"] is None or scenario.get("fuel_l") is None
            or not profile.get("observed_at") or scenario.get("departure_local") is None
            or not timestamp(scenario["departure_local"]) > now
            or now - timestamp(profile["observed_at"]) >= READING_MAX_AGE
            or max(profile["level_l"], profile["reserve_l"]) > vehicle["tank_l"]):
        return None
    rate = profile.get("consumption_l_100km")
    estimated_l = scenario["distance_km"] * rate / 100 if rate and scenario.get("distance_km") else scenario["fuel_l"]
    return profile["level_l"] - estimated_l - profile["reserve_l"]


def compare_stop(row, inputs, vehicle, profile, station, values, now):
    """Compare a single out-and-back refuelling stop with an equal-volume reference purchase."""
    distance = number(row["distance_km"], "route distance", .01)
    rate = values.get("consumption_l_100km")
    if rate is None and profile:
        rate = profile.get("consumption_l_100km")
    consumption = number(inputs["truck"]["liters_per_100km"] if rate is None else rate, "route fuel consumption", .01)
    rates = inputs["costs"]

    def chosen(key, default, minimum=0):
        value = values.get(key)
        return number(default if value is None else value, key.replace("_", " "), minimum)

    tank = chosen("tank_l", vehicle["tank_l"] if vehicle else None, .01)
    if vehicle and tank != vehicle["tank_l"]:
        raise ValueError("Update the recorded tank capacity in Fleet to use a different value.")
    saved_level = profile["level_l"] if profile and profile.get("observed_at") else None
    saved_reserve = profile["reserve_l"] if profile else None
    level = chosen("level_l", saved_level)
    reserve = chosen("reserve_l", saved_reserve)
    if max(level, reserve) > tank:
        raise ValueError("Starting fuel and reserve must fit the tank.")
    adjustment = values.get("consumption_adjustment_pct")
    adjustment = 0 if adjustment is None else number(adjustment, "manual consumption contingency")
    if adjustment > 100:
        raise ValueError("Manual consumption contingency must be between 0% and 100%.")
    if adjustment:
        clean_text(values.get("assumption_reason"), "consumption contingency reason", 250)
    burn = consumption * (1 + adjustment / 100) / 100

    progress = station["route_km"] if station else chosen("route_km", None)
    if progress > distance + .002:
        raise ValueError("Stop position is outside this route.")
    progress = min(progress, distance)
    outbound = chosen("outbound_km", None)
    return_km = chosen("return_km", None)
    if station and min(outbound, return_km) + .01 < station["offset_km"]:
        raise ValueError("Each detour leg must cover at least the station's straight-line offset.")
    extra_minutes = chosen("extra_minutes", None)
    if outbound + return_km > 0 and extra_minutes <= 0:
        raise ValueError("Enter additional driving and stop time for the detour.")
    liters = chosen("purchase_l", None, .01)
    price = chosen("station_price", None, .01)
    reference = chosen("reference_price", None, .01)
    price_kind = values.get("price_kind")
    if price_kind not in {"station quote", "published station price", "assumption"}:
        raise ValueError("Identify the station price as a quote or an assumption.")
    quote_source = clean_text(values.get("price_source", ""), "quote or assumption source", 250, True)
    quote_at = timestamp(values["quote_at"]) if price_kind != "assumption" else None
    if quote_at and quote_at > now:
        raise ValueError("Quote time cannot be in the future.")
    access = values.get("access_evidence")
    access = clean_text("" if access is None else access, "truck access evidence", 250, False)
    label = station["name"] if station else clean_text(values.get("station_name", ""), "stop name", 100)
    toll = chosen("extra_cad", 0)

    arrival_fuel = level - (progress + outbound) * burn
    after_buy = arrival_fuel + liters
    finish = after_buy - (return_km + distance - progress) * burn
    baseline_finish = level - distance * burn
    baseline_arrival = timestamp(row.get("arrival_latest_local") or row["arrival_local"])
    latest = baseline_arrival + timedelta(minutes=extra_minutes)
    earliest = timestamp(row.get("arrival_earliest_local") or row["arrival_local"]) + timedelta(minutes=extra_minutes)
    start = timestamp(inputs["delivery_start"])
    end = timestamp(inputs["delivery_end"])
    detour_km = outbound + return_km
    extra_fuel = detour_km * burn
    fuel_delta = liters * (reference - price)
    extra_cost = (extra_fuel * reference + detour_km * rates["nonfuel_cad_per_km"]
                  + extra_minutes / 60 * rates["labor_cad_per_hour"] + toll)

    if not all(isfinite(value) for value in (arrival_fuel, after_buy, finish, baseline_finish, extra_cost,
                                               fuel_delta, liters * price)):
        raise ValueError("Fuel scenario inputs are too large to calculate.")
    failures = []
    if arrival_fuel < reserve:
        failures.append("Estimated fuel falls below reserve before the stop.")
    if after_buy > tank:
        failures.append("The purchase would exceed tank capacity.")
    if finish < reserve:
        failures.append("Estimated fuel falls below reserve before delivery.")
    if latest > end or earliest < start:
        failures.append("The buffered arrival cannot be confirmed within the delivery window.")
    if station and (station["truck_access"] == "restricted" or station["diesel"] == "reported unavailable"):
        failures.append("Map data reports restricted access or unavailable diesel. Verify independently.")
    unknowns = ["Detour distance and time are user estimates. New detour road links and forecasts require verification."]
    if row.get("road_status") != "no_issue_found_in_checked_layers":
        unknowns.append("The saved route requires road verification.")
    unknowns.append("Commercial truck access is unverified. Confirm it independently before using this stop.")
    if access:
        unknowns.append("An access note is recorded. It does not change the access status.")
    if price_kind == "assumption" or now - quote_at >= QUOTE_MAX_AGE:
        unknowns.append("Station price is assumed or the entered quote is outdated.")
    if values.get("level_l") is None and (not profile or not profile.get("observed_at")
            or now - timestamp(profile["observed_at"]) >= READING_MAX_AGE):
        unknowns.append("The recorded fuel level is outdated or has no timestamp.")
    if values.get("level_l") is not None:
        unknowns.append("The starting fuel override is a user assumption.")
    if not (row.get("arrival_earliest_local") and row.get("arrival_latest_local")):
        unknowns.append("The saved route lacks buffered arrival timestamps.")
    if vehicle and vehicle.get("archived"):
        unknowns.append("The selected vehicle is archived.")
    departure = timestamp(row["departure_local"])
    if departure <= now:
        unknowns.append("This comparison uses a past departure.")
    elif values.get("level_l") is None and profile and profile.get("observed_at"):
        if departure - timestamp(profile["observed_at"]) >= READING_MAX_AGE:
            unknowns.append("Recheck the fuel reading before departure. It will be at least 24 hours old.")
    if profile and profile.get("source") == "Manual estimate" and values.get("level_l") is None:
        unknowns.append("Starting fuel is a manually recorded estimate.")
    fresh = row.get("weather_fresh_until")
    weather = {"tier": row.get("weather_tier"), "flagged_km": row.get("weather_flagged_km"),
               "coverage_pct": row.get("weather_coverage_pct"), "fresh_until": fresh,
               "status": "historical or unknown" if not fresh or timestamp(fresh) <= now
               else "saved route evidence only"}
    segments = row.get("weather_segments") or []
    if segments:
        segment = segments[min(len(segments) - 1, int(progress / distance * len(segments)))]
        weather.update(near_stop_passage_utc=segment["passage_utc"], near_stop_coverage=segment["coverage"],
                       near_stop_severity=segment["window_severity"],
                       near_stop_hazards=sorted({flag for sample in segment["hours"] for flag in sample["flags"]}))
    if weather["status"] == "historical or unknown" or row.get("weather_flagged_km") is None:
        unknowns.append("Saved forecast evidence is outdated or incomplete.")
    inputs_saved = {key: values.get(key) for key in (
        "assumption_reason", "outbound_km", "return_km", "extra_minutes", "extra_cad", "price_source",
        "access_evidence", "reference_source", "reference_observed_on")}
    inputs_saved["access_evidence"] = access or None
    return {"truck_access_status": "unverified", "station": label, "station_id": station["id"] if station else None,
            "status": "fails checks" if failures else "requires review", "failures": failures, "gaps": unknowns,
            "price_kind": price_kind, "quote_at": quote_at.isoformat() if quote_at else None,
            "station_price": price, "reference_price": reference, "purchase_l": liters,
            "starting_l": level, "reserve_l": reserve, "tank_l": tank,
            "fuel_before_stop_l": round(arrival_fuel, 2), "fuel_after_purchase_l": round(after_buy, 2),
            "fuel_at_delivery_l": round(finish, 2), "base_fuel_at_delivery_l": round(baseline_finish, 2),
            "base_meets_reserve": baseline_finish >= reserve,
            "route_km": progress, "detour_km": detour_km, "extra_fuel_l": round(extra_fuel, 2),
            "price_difference_cad": round(fuel_delta, 2), "detour_cost_cad": round(extra_cost, 2),
            "estimated_net_savings_cad": round(fuel_delta - extra_cost, 2),
            "purchase_cost_cad": round(liters * price, 2), "latest_arrival": latest.isoformat(),
            "fuel_rate_l_100km": round(burn * 100, 2), "consumption_adjustment_pct": adjustment,
            "weather": weather, "inputs": inputs_saved}


class FuelStore:
    def __init__(self, connect):
        self.connect = connect
        with self.connect() as db:
            schema(db)

    def resources(self, now, refresh=False):
        today = now.astimezone(LOCAL).date()
        specs = {
            f"regional:{year}": (DIESEL.format(year=year), lambda raw: parse_regional_prices(raw, today),
                                  MARKET_MAX_AGE if year == today.year else timedelta(days=30))
            for year in (today.year - 1, today.year)
        }
        specs["stations"] = STATION_URL, parse_stations, STATION_MAX_AGE
        with self.connect() as db:
            cached = {key: read_source(db, key) for key in specs}
        pending = [(key, url, parser) for key, (url, parser, age) in specs.items()
                   if refresh and (cached[key][1] is None or now - cached[key][1] >= age)]
        errors = {}

        def download(task):
            key, url, parser = task
            try:
                return key, refresh_source(url, parser), datetime.now(UTC), url, None
            except (ProviderError, ValueError, TypeError, KeyError, EOFError, OSError, csv.Error) as exc:
                return key, None, None, url, str(exc)

        if pending:
            with ThreadPoolExecutor(max_workers=3) as workers:
                updates = list(workers.map(download, pending))
            with self.connect() as db:
                for key, body, fetched, url, error in updates:
                    if error:
                        errors[key] = error
                        continue
                    db.execute("""INSERT INTO fuel_source_cache VALUES (?,?,?,?)
                        ON CONFLICT(source) DO UPDATE SET fetched_utc=excluded.fetched_utc,
                        body=excluded.body, source_url=excluded.source_url""", (key, fetched.isoformat(), body, url))
                    cached[key] = body, fetched, url
        datasets, stations, sources = [], [], {}
        for key, (url, parser, max_age) in specs.items():
            body, fetched, source = cached[key]
            state = "missing" if fetched is None else "outdated" if now - fetched >= max_age else "cached"
            sources[key] = {"status": state, "url": source or url, "fetched_utc": fetched.isoformat() if fetched else None,
                            "error": errors.get(key)}
            if body is None:
                continue
            try:
                parsed = parser(body)
            except (ValueError, TypeError, KeyError, EOFError, OSError, csv.Error):
                sources[key].update(status="invalid", error="Stored provider data failed validation.")
                continue
            if key == "stations":
                stations = parsed
            else:
                datasets.append((source, parsed))
        return {"regional": market_series(datasets, today), "stations": stations,
                "sources": sources, "portal": PRICE_PORTAL}

    def list_scenarios(self, run_id, route, departure):
        with self.connect() as db:
            rows = db.execute("""SELECT id, created_utc, payload FROM fuel_scenarios
                WHERE run_id=? AND route=? AND departure=? ORDER BY id DESC LIMIT 30""",
                              (run_id, route, departure)).fetchall()
        return [{"id": row[0], "created_utc": row[1], **json.loads(row[2])} for row in rows]

    def add_scenario(self, run_id, row, result, now):
        with self.connect() as db:
            cursor = db.execute("""INSERT INTO fuel_scenarios
                (run_id,route,departure,created_utc,payload) VALUES (?,?,?,?,?)""",
                                (run_id, row["route"], row["departure_local"], now.isoformat(), json.dumps(result)))
            return {"id": cursor.lastrowid, "created_utc": now.isoformat(), **result}
