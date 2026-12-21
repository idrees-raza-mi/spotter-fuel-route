"""Driving route from the free public OSRM server: exactly one HTTP call per new route.

Results are cached (Django cache) by the rounded start/finish points, so a repeated
request, or opening the map page, makes zero routing calls.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache

from .errors import ApiError
from .geo import cumulative_miles, simplify
from .locations import Location

logger = logging.getLogger("fuel")

METERS_PER_MILE = 1609.344
CACHE_VERSION = "v1"


@dataclass(frozen=True)
class Route:
    distance_miles: float
    duration_seconds: float
    lat: np.ndarray  # route shape used for the station search
    lon: np.ndarray
    miles: np.ndarray  # distance along the route at each point (matches OSRM's total)
    display: list[list[float]]  # lighter [lon, lat] shape for the JSON response and the map
    osrm_points: int


def _http_get(url: str, **kwargs) -> requests.Response:
    """The only place that talks to OSRM (tests replace this function)."""
    return requests.get(url, **kwargs)


def route_cache_key(start: Location, finish: Location) -> str:
    # 5 decimals ~ 1 metre: the same request always hits the same cache entry.
    return f"route:{CACHE_VERSION}:{start.lat:.5f},{start.lon:.5f};{finish.lat:.5f},{finish.lon:.5f}"


def get_route(start: Location, finish: Location) -> tuple[Route, bool]:
    """Return (route, came_from_cache)."""
    key = route_cache_key(start, finish)
    route = cache.get(key)
    if route is not None:
        return route, True
    route = build_route(fetch_osrm(start, finish))
    cache.set(key, route, settings.FUEL_ROUTE["ROUTE_CACHE_SECONDS"])
    return route, False


def fetch_osrm(start: Location, finish: Location) -> dict:
    """The single external routing call. Errors become clean JSON errors (502 / 504 / 422)."""
    cfg = settings.FUEL_ROUTE
    url = (
        f"{cfg['OSRM_BASE_URL'].rstrip('/')}/route/v1/driving/"
        f"{start.lon:.6f},{start.lat:.6f};{finish.lon:.6f},{finish.lat:.6f}"
    )
    params = {"overview": "full", "geometries": "geojson", "steps": "false", "alternatives": "false"}
    try:
        response = _http_get(
            url,
            params=params,
            headers={"User-Agent": cfg["USER_AGENT"]},
            timeout=(cfg["HTTP_CONNECT_TIMEOUT_S"], cfg["HTTP_READ_TIMEOUT_S"]),
        )
    except requests.Timeout as exc:
        raise ApiError(504, "routing_timeout", "The routing service (OSRM) did not answer in time.") from exc
    except requests.RequestException as exc:
        logger.warning("OSRM request failed: %s", exc)
        raise ApiError(502, "routing_unavailable", "Could not reach the routing service (OSRM).") from exc

    if response.status_code == 429:
        raise ApiError(502, "routing_rate_limited", "The free routing service is busy (rate limit). Try again soon.")
    try:
        data = response.json()
    except ValueError as exc:
        raise ApiError(
            502, "routing_bad_response", f"The routing service answered with HTTP {response.status_code}."
        ) from exc

    code = data.get("code")
    if code == "Ok" and data.get("routes"):
        return data
    if code in {"NoRoute", "NoSegment"}:
        raise ApiError(422, "no_route", "No drivable route was found between start and finish.", {"osrm_code": code})
    raise ApiError(
        502,
        "routing_error",
        "The routing service returned an error.",
        {"osrm_code": code, "osrm_message": data.get("message")},
    )


def build_route(data: dict) -> Route:
    cfg = settings.FUEL_ROUTE
    best = data["routes"][0]
    coords = np.asarray(best["geometry"]["coordinates"], dtype=float)
    if coords.ndim != 2 or len(coords) < 2:
        raise ApiError(502, "routing_bad_response", "The routing service returned an empty route.")
    lon_all, lat_all = coords[:, 0], coords[:, 1]
    distance_miles = float(best["distance"]) / METERS_PER_MILE

    keep = simplify(lat_all, lon_all, cfg["ANALYSIS_SIMPLIFY_MILES"])
    lat, lon = lat_all[keep], lon_all[keep]
    miles = cumulative_miles(lat, lon)
    if miles[-1] > 0:
        miles *= distance_miles / miles[-1]  # use OSRM's road distance as the reference length

    shown = simplify(lat, lon, cfg["DISPLAY_SIMPLIFY_MILES"])  # from the already-simplified shape: faster
    display = [[round(float(lon[i]), 5), round(float(lat[i]), 5)] for i in shown]
    return Route(
        distance_miles=distance_miles,
        duration_seconds=float(best["duration"]),
        lat=lat,
        lon=lon,
        miles=miles,
        display=display,
        osrm_points=len(coords),
    )
