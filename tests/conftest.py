"""Shared test setup: in-memory cache, no real network, a fake OSRM server."""

from __future__ import annotations

import numpy as np
import pytest
import requests

from fuel.geo import cumulative_miles

METERS_PER_MILE = 1609.344


@pytest.fixture(autouse=True)
def memory_cache(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "tests"}}
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any real HTTP request in a test is a bug: fail loudly."""

    def blocked(*args, **kwargs):
        raise RuntimeError("Real network access is disabled in tests")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked)


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str | None = None):
        self.status_code = status_code
        self._payload = payload
        self._text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not JSON")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def osrm_payload(start: tuple[float, float], finish: tuple[float, float], points: int = 400) -> dict:
    """A straight-ish OSRM answer from start to finish ((lat, lon) pairs)."""
    lat = np.linspace(start[0], finish[0], points)
    lon = np.linspace(start[1], finish[1], points)
    miles = float(cumulative_miles(lat, lon)[-1])
    return {
        "code": "Ok",
        "routes": [
            {
                "distance": miles * METERS_PER_MILE,
                "duration": miles / 60 * 3600,
                "geometry": {"type": "LineString", "coordinates": [[float(x), float(y)] for x, y in zip(lon, lat)]},
            }
        ],
    }


class FakeOsrm:
    """Stands in for requests.get in fuel.routing; records every call."""

    def __init__(self, response=None, error: Exception | None = None):
        self.calls: list[str] = []
        self.response = response
        self.error = error

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        if self.error:
            raise self.error
        if self.response is not None:
            return self.response
        # Parse ".../driving/lon,lat;lon,lat" and answer with a straight route.
        a, b = url.rsplit("/", 1)[1].split(";")
        lon1, lat1 = map(float, a.split(","))
        lon2, lat2 = map(float, b.split(","))
        return FakeResponse(200, osrm_payload((lat1, lon1), (lat2, lon2)))


@pytest.fixture
def fake_osrm(monkeypatch):
    fake = FakeOsrm()
    monkeypatch.setattr("fuel.routing._http_get", fake)
    return fake
