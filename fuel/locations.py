"""Turn the user's start / finish text into a point inside the USA.

Accepted forms (first match wins):
1. "lat,lon"          e.g. "41.8781,-87.6298"      -> no external call
2. "City, ST"         e.g. "Chicago, IL"            -> Census Gazetteer, no external call
3. free text          e.g. "Times Square, New York" -> one Nominatim call (cached), if enabled
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from .errors import ApiError
from .places import CANADIAN_PROVINCES, US_STATES
from .stations import get_boundary, get_places

_COORDINATES = re.compile(r"^\s*([-+]?\d{1,3}(?:\.\d+)?)\s*[,;\s]\s*([-+]?\d{1,3}(?:\.\d+)?)\s*$")
_CITY_STATE = re.compile(
    r"^\s*(?P<city>[^,]+?)\s*,\s*(?P<state>[A-Za-z]{2})\s*(?:,\s*(?:USA|US|United States))?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Location:
    query: str
    label: str
    lat: float
    lon: float
    source: str  # coordinates | census_gazetteer | nominatim | nominatim_cache

    def as_dict(self) -> dict:
        return {
            "query": self.query,
            "label": self.label,
            "lat": round(self.lat, 5),
            "lon": round(self.lon, 5),
            "source": self.source,
        }


def resolve_location(text: str, field: str) -> tuple[Location, int]:
    """Return the location and the number of external API calls made (0 or 1)."""
    text = text.strip()
    if not text:
        raise ApiError(400, "invalid_input", f"'{field}' is empty.", {"field": field})

    if match := _COORDINATES.match(text):
        lat, lon = float(match.group(1)), float(match.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ApiError(400, "invalid_coordinates", f"'{field}' is not a valid 'lat,lon' pair.", {"field": field})
        _require_usa(lat, lon, field, text, hint=True)
        return Location(text, f"{lat:.5f}, {lon:.5f}", lat, lon, "coordinates"), 0

    if match := _CITY_STATE.match(text):
        city, state = match.group("city"), match.group("state").upper()
        if state in CANADIAN_PROVINCES:
            raise _outside_usa(field, text)
        if state in US_STATES:
            place = get_places().lookup(city, state)
            if place:
                return Location(text, place.label, place.lat, place.lon, "census_gazetteer"), 0

    return _geocode_free_text(text, field)


def _require_usa(lat: float, lon: float, field: str, text: str, hint: bool = False) -> None:
    tolerance = settings.FUEL_ROUTE["BOUNDARY_TOLERANCE_MILES"]
    if get_boundary().contains(lat, lon, tolerance_miles=tolerance):
        return
    error = _outside_usa(field, text)
    if hint and get_boundary().contains(lon, lat, tolerance_miles=tolerance):
        error.message += " It looks like 'lon,lat'; please send 'lat,lon'."
    raise error


def _outside_usa(field: str, text: str) -> ApiError:
    return ApiError(
        400,
        "outside_usa",
        f"'{field}' ({text}) is outside the USA. Start and finish must both be in the USA.",
        {"field": field},
    )


def _geocode_free_text(text: str, field: str) -> tuple[Location, int]:
    cfg = settings.FUEL_ROUTE
    if not cfg["ALLOW_FREE_TEXT_GEOCODING"]:
        raise ApiError(
            400,
            "location_not_found",
            f"Could not understand '{field}' ({text}). Use 'City, ST' (e.g. 'Chicago, IL') or 'lat,lon'.",
            {"field": field},
        )
    key = "geocode:v1:" + hashlib.sha1(" ".join(text.lower().split()).encode()).hexdigest()
    cached = cache.get(key)
    calls = 0
    if cached is None:
        cached = _nominatim_search(text)
        calls = 1
        cache.set(key, cached, cfg["GEOCODE_CACHE_SECONDS"])
    if not cached.get("found"):
        raise ApiError(
            400,
            "location_not_found",
            f"Could not find '{field}' ({text}) in the USA. Try 'City, ST' or 'lat,lon'.",
            {"field": field},
        )
    _require_usa(cached["lat"], cached["lon"], field, text)
    source = "nominatim" if calls else "nominatim_cache"
    return Location(text, cached["label"], cached["lat"], cached["lon"], source), calls


def _http_get(url: str, **kwargs) -> requests.Response:
    """The only place that talks to Nominatim at request time (tests replace this function)."""
    return requests.get(url, **kwargs)


def _nominatim_search(text: str) -> dict:
    cfg = settings.FUEL_ROUTE
    try:
        response = _http_get(
            cfg["NOMINATIM_SEARCH_URL"],
            params={"q": text, "countrycodes": "us", "format": "jsonv2", "limit": 1},
            headers={"User-Agent": cfg["USER_AGENT"]},
            timeout=(cfg["HTTP_CONNECT_TIMEOUT_S"], 10),
        )
        response.raise_for_status()
        results = response.json()
    except requests.Timeout as exc:
        raise ApiError(504, "geocoding_timeout", "The geocoding service did not answer in time.") from exc
    except (requests.RequestException, ValueError) as exc:
        raise ApiError(502, "geocoding_unavailable", "Could not reach the geocoding service.") from exc
    if not results:
        return {"found": False}
    best = results[0]
    label = best.get("display_name", text)
    return {"found": True, "lat": float(best["lat"]), "lon": float(best["lon"]), "label": label}
