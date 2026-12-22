"""The fuel station table, loaded once into numpy arrays (read-only, ~6,500 rows).

If a data file is missing or broken, every request gets a clear 503 JSON error
("data_unavailable") that says which file and how to rebuild it, instead of a crash.
"""

from __future__ import annotations

import csv
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from django.conf import settings

from .errors import ApiError
from .geo import Boundary
from .places import PlaceIndex

logger = logging.getLogger("fuel")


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
        if not rows:
            raise ValueError("the file has no rows")
        table = cls(
            ids=np.array([int(r["id"]) for r in rows], dtype=np.int64),
            lat=np.array([float(r["lat"]) for r in rows]),
            lon=np.array([float(r["lon"]) for r in rows]),
            price=np.array([float(r["price"]) for r in rows]),
            names=[r["name"] for r in rows],
            addresses=[r["address"] for r in rows],
            cities=[r["city"] for r in rows],
            states=[r["state"] for r in rows],
        )
        if not (np.isfinite(table.price).all() and (table.price > 0).all()):
            raise ValueError("some prices are missing, zero or negative")
        return table


def _load[T](path: Path, loader: Callable[[Path], T], what: str, rebuild: str) -> T:
    try:
        return loader(path)
    except (OSError, KeyError, ValueError, TypeError, IndexError) as exc:
        logger.error("Could not load %s from %s: %s", what, path, exc)
        raise ApiError(
            503,
            "data_unavailable",
            f"The {what} file is missing or unreadable ({Path(path).name}). "
            f"The server needs it to plan trips. Rebuild it with: python manage.py {rebuild}",
            {"file": Path(path).name},
        ) from exc


@cache
def get_stations() -> StationTable:
    return _load(settings.FUEL_ROUTE["STATIONS_CSV"], StationTable.from_csv, "fuel station", "build_stations")


@cache
def get_places() -> PlaceIndex:
    return _load(settings.FUEL_ROUTE["PLACES_CSV"], PlaceIndex.from_csv, "US town list", "build_places")


def _boundary_from_json(path: Path) -> Boundary:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return Boundary(payload["rings"])


@cache
def get_boundary() -> Boundary:
    return _load(settings.FUEL_ROUTE["BOUNDARY_JSON"], _boundary_from_json, "USA outline", "build_boundary")


def preload() -> None:
    """Load all tables at start-up so the first request is as fast as the others."""
    get_stations()
    get_places()
    get_boundary()
