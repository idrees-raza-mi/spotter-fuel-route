"""The fuel station table, loaded once into numpy arrays (read-only, ~6,500 rows)."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from django.conf import settings

from .geo import Boundary
from .places import PlaceIndex


@dataclass(frozen=True)
class StationTable:
    ids: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    price: np.ndarray
    names: list[str]
    addresses: list[str]
    cities: list[str]
    states: list[str]

    def __len__(self) -> int:
        return len(self.ids)

    @classmethod
    def from_csv(cls, path: Path) -> StationTable:
        with open(path, encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        return cls(
            ids=np.array([int(r["id"]) for r in rows], dtype=np.int64),
            lat=np.array([float(r["lat"]) for r in rows]),
            lon=np.array([float(r["lon"]) for r in rows]),
            price=np.array([float(r["price"]) for r in rows]),
            names=[r["name"] for r in rows],
            addresses=[r["address"] for r in rows],
            cities=[r["city"] for r in rows],
            states=[r["state"] for r in rows],
        )


@cache
def get_stations() -> StationTable:
    return StationTable.from_csv(settings.FUEL_ROUTE["STATIONS_CSV"])


@cache
def get_places() -> PlaceIndex:
    return PlaceIndex.from_csv(settings.FUEL_ROUTE["PLACES_CSV"])


@cache
def get_boundary() -> Boundary:
    payload = json.loads(Path(settings.FUEL_ROUTE["BOUNDARY_JSON"]).read_text(encoding="utf-8"))
    return Boundary(payload["rings"])


def preload() -> None:
    """Load all tables at start-up so the first request is as fast as the others."""
    get_stations()
    get_places()
    get_boundary()
