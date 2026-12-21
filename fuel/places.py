"""Town names -> coordinates, using the US Census Gazetteer (public domain).

The same name rules are used in two places:
* offline, to give every fuel station the coordinates of its town;
* at request time, to turn "Chicago, IL" into a point with zero API calls.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

# 50 states + DC. Territories (PR, GU, ...) are not reachable by road from the mainland.
US_STATES: frozenset[str] = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV "
    "NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
)
CANADIAN_PROVINCES: frozenset[str] = frozenset("AB BC MB NB NL NS NT NU ON PE QC SK YT".split())

# Words that are written in short form in one source and in full in the other.
_ABBREVIATIONS = {
    "st": "saint",
    "ste": "sainte",
    "ft": "fort",
    "mt": "mount",
    "mtn": "mountain",
    "pt": "point",
    "n": "north",
    "s": "south",
    "e": "east",
    "w": "west",
    "no": "north",
    "so": "south",
    "hts": "heights",
    "spgs": "springs",
    "spg": "springs",
    "jct": "junction",
    "twp": "township",
    "ctr": "center",
    "lk": "lake",
}

# The Gazetteer writes the legal type after the name ("Tomah city", "Abanda CDP").
# Longest first, so "city and borough" wins over "borough".
_TYPE_SUFFIXES = (
    " metropolitan government",
    " consolidated government",
    " unified government",
    " metro government",
    " city and borough",
    " charter township",
    " urban county",
    " municipality",
    " corporation",
    " plantation",
    " township",
    " borough",
    " village",
    " city",
    " town",
    " CDP",
    " CCD",
)


def place_key(name: str) -> str:
    """Make a matching key: 'St. Louis' and 'Saint Louis' -> 'saintlouis'."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    text = text.lower().replace("&", " and ").replace("'", "").replace("`", "")
    tokens = re.findall(r"[a-z0-9]+", text)
    return "".join(_ABBREVIATIONS.get(token, token) for token in tokens)


def strip_type_suffix(gazetteer_name: str) -> str:
    """'Indianapolis city (balance)' -> 'Indianapolis'."""
    name = gazetteer_name.strip()
    if name.endswith(" (balance)"):
        name = name[: -len(" (balance)")]
    for suffix in _TYPE_SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def short_alias(base_name: str) -> str | None:
    """Consolidated city-counties have long Census names.

    'Nashville-Davidson' -> 'Nashville', 'Louisville/Jefferson County' -> 'Louisville'.
    """
    first = re.split(r"[-/,]", base_name, maxsplit=1)[0].strip()
    return first if first and first != base_name else None


# Census LSAD codes of consolidated city-county governments.
_CONSOLIDATED_LSAD = frozenset({"00", "UC", "MG", "UG", "CG"})

# A few big cities whose Census name differs from the everyday name.
_MANUAL_ALIASES = {
    ("ID", "Boise"): "Boise City",
    ("HI", "Honolulu"): "Urban Honolulu",
}


@dataclass(frozen=True, slots=True)
class Place:
    name: str
    state: str
    lat: float
    lon: float
    rank: int  # lower is better: 0 incorporated place, 1 CDP, 2 alias, 3 county subdivision
    land_area: float = 0.0

    @property
    def label(self) -> str:
        return f"{self.name}, {self.state}"


def read_gazetteer(path: Path, *, is_county_subdivision: bool = False) -> list[Place]:
    """Read a Census Gazetteer file (tab separated in the zip; we accept '|' or tab)."""
    places: list[Place] = []
    with open(path, encoding="utf-8-sig", newline="") as handle:
        first_line = handle.readline()
        delimiter = "|" if "|" in first_line else "\t"
        handle.seek(0)
        reader = csv.DictReader(handle, delimiter=delimiter)
        reader.fieldnames = [f.strip() for f in reader.fieldnames or []]
        for row in reader:
            state = row["USPS"].strip()
            if state not in US_STATES:
                continue
            base = strip_type_suffix(row["NAME"])
            if is_county_subdivision:
                lowered = base.lower()
                if lowered.startswith(("district ", "precinct ")) or "unorganized" in lowered:
                    continue
                rank = 3
            else:
                rank = 0 if row.get("FUNCSTAT", "").strip() == "A" else 1
            place = Place(
                name=base,
                state=state,
                lat=float(row["INTPTLAT"]),
                lon=float(row["INTPTLONG"]),
                rank=rank,
                land_area=float(row.get("ALAND_SQMI") or 0.0),
            )
            places.append(place)
            alias = short_alias(base) if row.get("LSAD", "").strip() in _CONSOLIDATED_LSAD else None
            if alias:
                places.append(Place(alias, state, place.lat, place.lon, 2, place.land_area))
    return places


def with_manual_aliases(places: list[Place]) -> list[Place]:
    """Add the everyday names of a few big cities (rank 2, so a real place always wins)."""
    by_name = {(p.state, p.name): p for p in places if p.rank <= 1}
    extra = []
    for (state, alias), census_name in _MANUAL_ALIASES.items():
        target = by_name.get((state, census_name))
        if target:
            extra.append(Place(alias, state, target.lat, target.lon, 2, target.land_area))
    return places + extra


def build_index(places: list[Place]) -> dict[tuple[str, str], Place]:
    """One best place per (state, key): best rank, then the bigger area (the main town)."""
    index: dict[tuple[str, str], Place] = {}
    for place in places:
        key = (place.state, place_key(place.name))
        current = index.get(key)
        if current is None or (place.rank, -place.land_area) < (current.rank, -current.land_area):
            index[key] = place
    return index


class PlaceIndex:
    """Fast in-memory lookup of 'City, ST' built from data/us_places.csv."""

    def __init__(self, index: dict[tuple[str, str], Place]):
        self._index = index

    def __len__(self) -> int:
        return len(self._index)

    @classmethod
    def from_csv(cls, path: Path) -> PlaceIndex:
        index: dict[tuple[str, str], Place] = {}
        with open(path, encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                index[(row["state"], row["key"])] = Place(
                    name=row["name"],
                    state=row["state"],
                    lat=float(row["lat"]),
                    lon=float(row["lon"]),
                    rank=int(row["rank"]),
                )
        return cls(index)

    def lookup(self, city: str, state: str) -> Place | None:
        return self._index.get((state.strip().upper(), place_key(city)))


def write_places_csv(index: dict[tuple[str, str], Place], path: Path) -> int:
    """Save the compact lookup table used at request time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["state", "key", "name", "lat", "lon", "rank"])
        for (state, key), place in sorted(index.items()):
            writer.writerow([state, key, place.name, f"{place.lat:.5f}", f"{place.lon:.5f}", place.rank])
    return len(index)
