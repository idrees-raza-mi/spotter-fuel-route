"""Offline data preparation. Runs once on a developer machine, never during a request.

* `us_places.csv`   - town name -> point, for "City, ST" input (Census Gazetteer)
* `us_boundary.json`- outline of the USA, to reject points outside it (Census cartographic file)
* `stations.csv`    - the fuel price file, cleaned, de-duplicated, with coordinates

The management commands in fuel/management/commands are thin wrappers around this module.
"""

from __future__ import annotations

import csv
import io
import json
import re
import statistics
import time
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import requests

from .geo import simplify
from .places import (
    CANADIAN_PROVINCES,
    US_STATES,
    Place,
    build_index,
    place_key,
    read_gazetteer,
    with_manual_aliases,
)

CENSUS_PLACES_URL = (
    "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2025_Gazetteer/2025_Gaz_place_national.zip"
)
CENSUS_COUSUBS_URL = (
    "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2025_Gazetteer/2025_Gaz_cousubs_national.zip"
)
CENSUS_NATION_URL = "https://www2.census.gov/geo/tiger/GENZ2025/kml/cb_2025_us_nation_5m.zip"
NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"


def download_and_extract(url: str, folder: Path, suffix: str, user_agent: str) -> Path:
    """Download a Census zip once and return the extracted file with `suffix` (.txt / .kml)."""
    folder.mkdir(parents=True, exist_ok=True)
    existing = sorted(p for p in folder.glob(f"*{suffix}") if p.is_file())
    if existing:
        return existing[0]
    response = requests.get(url, headers={"User-Agent": user_agent}, timeout=120)
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = [n for n in archive.namelist() if n.endswith(suffix) and "/" not in n]
        if not names:
            raise RuntimeError(f"No {suffix} file in {url}")
        target = folder / names[0]
        target.write_bytes(archive.read(names[0]))
    return target


# --------------------------------------------------------------------------- places


def load_place_list(places_txt: Path) -> list[Place]:
    return with_manual_aliases(read_gazetteer(places_txt))


# --------------------------------------------------------------------------- boundary

# Keep the 50 states + DC; drop Puerto Rico and the island territories.
_KEEP_BOXES = (
    (24.0, 50.0, -125.5, -66.0),  # lower 48 (+ DC)
    (51.0, 72.0, -180.0, -129.0),  # Alaska
    (51.0, 54.0, 172.0, 180.0),  # Aleutian islands west of 180
    (18.5, 23.0, -161.0, -154.0),  # Hawaii
)


def parse_kml_rings(kml_path: Path) -> list[list[tuple[float, float]]]:
    text = kml_path.read_text(encoding="utf-8")
    rings = []
    for block in re.findall(r"<coordinates>(.*?)</coordinates>", text, flags=re.S):
        ring = []
        for triple in block.split():
            lon, lat, *_ = triple.split(",")
            ring.append((float(lon), float(lat)))
        rings.append(ring)
    return rings


def build_boundary(rings: list[list[tuple[float, float]]], tolerance_miles: float) -> list[list[list[float]]]:
    kept = []
    for ring in rings:
        pts = np.asarray(ring, dtype=float)
        lat_c, lon_c = float(pts[:, 1].mean()), float(pts[:, 0].mean())
        if not any(a <= lat_c <= b and c <= lon_c <= d for a, b, c, d in _KEEP_BOXES):
            continue
        idx = simplify(pts[:, 1], pts[:, 0], tolerance_miles)
        if len(idx) < 4:
            continue
        kept.append([[round(float(pts[i, 0]), 4), round(float(pts[i, 1]), 4)] for i in idx])
    return kept


# --------------------------------------------------------------------------- stations


@dataclass(slots=True)
class StationRecord:
    station_id: int
    name: str
    address: str
    city: str
    state: str
    price: float
    listings: int
    lat: float | None = None
    lon: float | None = None
    geocode: str = ""


@dataclass(slots=True)
class CleanReport:
    rows_in_file: int
    rows_outside_usa: int
    us_rows: int
    unique_us_stations: int
    duplicate_ids: int


def read_fuel_file(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(handle)]


def clean_and_dedupe(rows: list[dict[str, str]]) -> tuple[list[StationRecord], CleanReport]:
    """Drop non-US rows and merge rows that share an OPIS Truckstop ID.

    Rule for duplicates: same ID = same physical truck stop (address, city, state and
    rack ID are identical; only the name spelling and the price differ). The file has no
    date column, so we cannot tell which price is newest: we use the average price and
    the most common name spelling.
    """
    us_rows = [r for r in rows if r["State"] in US_STATES]
    unknown = {r["State"] for r in rows if r["State"] not in US_STATES and r["State"] not in CANADIAN_PROVINCES}
    if unknown:
        raise ValueError(f"Unexpected state codes in fuel file: {sorted(unknown)}")
    groups: dict[int, list[dict[str, str]]] = defaultdict(list)
    for row in us_rows:
        groups[int(row["OPIS Truckstop ID"])].append(row)

    stations = []
    for station_id, group in sorted(groups.items()):
        first = group[0]
        name = Counter(r["Truckstop Name"] for r in group).most_common(1)[0][0]
        stations.append(
            StationRecord(
                station_id=station_id,
                name=name,
                address=first["Address"],
                city=first["City"],
                state=first["State"],
                price=statistics.fmean(float(r["Retail Price"]) for r in group),
                listings=len(group),
            )
        )
    report = CleanReport(
        rows_in_file=len(rows),
        rows_outside_usa=len(rows) - len(us_rows),
        us_rows=len(us_rows),
        unique_us_stations=len(stations),
        duplicate_ids=sum(1 for g in groups.values() if len(g) > 1),
    )
    return stations, report


class NominatimTownLookup:
    """One-time lookup of the few towns the Census files do not have.

    Polite use of the free OpenStreetMap service: max 1 request per second, a generic
    User-Agent, and every answer (also "not found") is saved to a JSON cache file, so a
    second run makes zero requests.
    """

    def __init__(self, cache_path: Path, user_agent: str, min_interval_s: float = 1.1):
        self.cache_path = cache_path
        self.user_agent = user_agent
        self.min_interval_s = min_interval_s
        self.requests_made = 0
        self.failures_in_a_row = 0
        self.errors: list[str] = []
        self._last_call = 0.0
        self._session = requests.Session()
        self.cache: dict[str, dict | None] = (
            json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        )

    def __call__(self, city: str, state: str) -> tuple[float, float] | None:
        key = f"{city}|{state}"
        if key not in self.cache:
            if self.failures_in_a_row >= 3:
                return None  # the service is struggling: stop asking, keep what we have
            try:
                self.cache[key] = self._search(city, state)
            except requests.RequestException as exc:
                self.failures_in_a_row += 1
                self.errors.append(f"{key}: {exc.__class__.__name__}")
                return None  # not cached, so a later run can retry
            self.failures_in_a_row = 0
            self._save()
        hit = self.cache[key]
        return (hit["lat"], hit["lon"]) if hit else None

    def _search(self, city: str, state: str) -> dict | None:
        wait = self.min_interval_s - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        self.requests_made += 1
        response = self._session.get(
            NOMINATIM_SEARCH_URL,
            params={
                "city": city,
                "state": state,
                "country": "United States",
                "format": "jsonv2",
                "addressdetails": 1,
                "limit": 5,
            },
            headers={"User-Agent": self.user_agent},
            timeout=(10, 30),
        )
        response.raise_for_status()
        for result in response.json():
            # Only accept a result that is really in the same state.
            if result.get("address", {}).get("ISO3166-2-lvl4") == f"US-{state}":
                return {
                    "lat": round(float(result["lat"]), 6),
                    "lon": round(float(result["lon"]), 6),
                    "display_name": result.get("display_name", ""),
                }
        return None

    def _save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, indent=1, sort_keys=True), encoding="utf-8")


# Postal town names in the fuel file that the Census knows under another name (checked by hand).
TOWN_ALIASES = {
    ("Hot Springs National Park", "AR"): "Hot Springs",  # USPS name of Hot Springs city
    ("Etters", "PA"): "Goldsboro",  # Etters is the post office of Goldsboro borough
    ("Pueblo Of Acoma", "NM"): "Acomita Lake",  # I-40 exit 102, Sky City Travel Center
    ("Mc Alpin", "FL"): "McAlpin-Wellborn",  # Census county subdivision around McAlpin
}


@dataclass(slots=True)
class GeocodeReport:
    towns: int
    by_place: int
    by_county_subdivision: int
    by_nominatim: int
    unresolved_towns: list[str]
    stations_with_coordinates: int
    stations_dropped: int
    nominatim_requests: int


def geocode_stations(
    stations: list[StationRecord],
    places: list[Place],
    county_subdivisions: list[Place],
    fallback: Callable[[str, str], tuple[float, float] | None] | None,
) -> tuple[list[StationRecord], GeocodeReport]:
    """Give every station the coordinates of its town. Order: Census place, Census county
    subdivision (townships), then the optional fallback (Nominatim)."""
    place_index = build_index(places)
    cousub_index = build_index(county_subdivisions)
    towns = sorted({(s.city, s.state) for s in stations})
    found: dict[tuple[str, str], tuple[float, float, str]] = {}
    counts = Counter()
    unresolved = []
    for city, state in towns:
        key = (state, place_key(TOWN_ALIASES.get((city, state), city)))
        if key in place_index:
            p = place_index[key]
            found[(city, state)] = (p.lat, p.lon, "census_place")
        elif key in cousub_index:
            p = cousub_index[key]
            found[(city, state)] = (p.lat, p.lon, "census_county_subdivision")
        elif fallback and (hit := fallback(city, state)):
            found[(city, state)] = (hit[0], hit[1], "nominatim")
        else:
            unresolved.append(f"{city}, {state}")
            continue
        counts[found[(city, state)][2]] += 1

    located = []
    for station in stations:
        hit = found.get((station.city, station.state))
        if hit:
            station.lat, station.lon, station.geocode = hit
            located.append(station)
    report = GeocodeReport(
        towns=len(towns),
        by_place=counts["census_place"],
        by_county_subdivision=counts["census_county_subdivision"],
        by_nominatim=counts["nominatim"],
        unresolved_towns=unresolved,
        stations_with_coordinates=len(located),
        stations_dropped=len(stations) - len(located),
        nominatim_requests=getattr(fallback, "requests_made", 0),
    )
    return located, report


STATION_COLUMNS = ["id", "name", "address", "city", "state", "price", "listings", "lat", "lon", "geocode"]


def write_stations_csv(stations: list[StationRecord], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(STATION_COLUMNS)
        for s in stations:
            writer.writerow(
                [
                    s.station_id,
                    s.name,
                    s.address,
                    s.city,
                    s.state,
                    f"{s.price:.5f}",
                    s.listings,
                    f"{s.lat:.5f}",
                    f"{s.lon:.5f}",
                    s.geocode,
                ]
            )
