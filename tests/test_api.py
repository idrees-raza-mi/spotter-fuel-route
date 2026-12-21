"""The HTTP API, end to end, with the OSRM server replaced by a fake (no real network)."""

import numpy as np
import pytest
import requests

from fuel.geo import MILES_PER_DEGREE
from fuel.stations import StationTable
from tests.conftest import FakeOsrm, FakeResponse

URL = "/api/route/"
START, FINISH = "40.0,-100.0", "40.0,-90.0"  # a straight ~530-mile trip along latitude 40


def table(rows):
    """rows: (id, lat, lon, price)"""
    return StationTable(
        ids=np.array([r[0] for r in rows]),
        lat=np.array([r[1] for r in rows], dtype=float),
        lon=np.array([r[2] for r in rows], dtype=float),
        price=np.array([r[3] for r in rows], dtype=float),
        names=[f"Station {r[0]}" for r in rows],
        addresses=["I-00, EXIT 1"] * len(rows),
        cities=["Town"] * len(rows),
        states=["KS"] * len(rows),
    )


@pytest.fixture
def stations(monkeypatch):
    rows = [
        (1, 40.0, -99.5, 3.50),
        (2, 40.0, -97.0, 3.00),
        (3, 40.0, -94.0, 3.20),
        (4, 40.0, -92.0, 2.90),
        (5, 40.0 + 20 / MILES_PER_DEGREE, -95.0, 1.00),  # 20 miles off the route: must be ignored
    ]
    monkeypatch.setattr("fuel.services.get_stations", lambda: table(rows))


def test_plan_is_cheapest_and_uses_one_routing_call(client, fake_osrm, stations):
    response = client.get(URL, {"start": START, "finish": FINISH})
    assert response.status_code == 200
    body = response.json()

    assert len(fake_osrm.calls) == 1
    assert body["external_api_calls"] == {"total": 1, "osrm_route": 1, "nominatim_geocode": 0}
    assert body["route_cache"] == "miss"

    # Cheapest station within the first 500 miles is #4 ($2.90): one stop, every gallon at $2.90.
    assert body["number_of_stops"] == 1
    stop = body["fuel_stops"][0]
    assert (stop["station_id"], stop["price_per_gallon"]) == (4, 2.9)
    assert body["total_gallons"] == pytest.approx(body["distance_miles"] / 10, abs=0.02)
    assert body["total_fuel_cost"] == pytest.approx(body["total_gallons"] * 2.9, abs=0.02)
    assert body["total_fuel_cost"] == round(body["starting_fuel"]["cost"] + stop["cost"], 2)
    assert body["stations_near_route"] == 4  # the station 20 miles away is not counted

    for key in ("map_url", "timings_ms", "assumptions", "route_geometry", "duration", "cheapest_possible"):
        assert key in body
    assert body["route_geometry"]["type"] == "LineString"
    assert body["map_url"].startswith("http://testserver/map/?start=")


def test_repeat_request_makes_zero_external_calls(client, fake_osrm, stations):
    first = client.get(URL, {"start": START, "finish": FINISH}).json()
    second = client.get(URL, {"start": START, "finish": FINISH}).json()
    assert len(fake_osrm.calls) == 1
    assert second["external_api_calls"]["total"] == 0
    assert second["route_cache"] == "hit"
    assert second["total_fuel_cost"] == first["total_fuel_cost"]


def test_map_page_uses_the_cached_route(client, fake_osrm, stations):
    body = client.get(URL, {"start": START, "finish": FINISH}).json()
    page = client.get(body["map_url"].replace("http://testserver", ""))
    assert page.status_code == 200
    html = page.content.decode()
    assert "leaflet" in html and "Station 4" in html
    assert len(fake_osrm.calls) == 1  # the map did not call OSRM again


def test_post_json_body(client, fake_osrm, stations):
    response = client.post(URL, {"start": START, "finish": FINISH, "start_full": True}, content_type="application/json")
    assert response.status_code == 200
    body = response.json()
    # ~530 miles with a full 500-mile tank: buy only what is missing, at the cheapest place.
    assert body["parameters"]["start_full"] is True
    assert body["starting_fuel"]["cost"] == 0
    assert body["total_gallons"] == pytest.approx(body["distance_miles"] / 10 - 50, abs=0.02)


def test_short_trip_with_full_tank_needs_no_stop(client, fake_osrm, stations):
    body = client.get(URL, {"start": START, "finish": "40.0,-95.0", "start_full": "true"}).json()
    assert body["number_of_stops"] == 0
    assert body["total_fuel_cost"] == 0


def test_geometry_can_be_left_out(client, fake_osrm, stations):
    body = client.get(URL, {"start": START, "finish": FINISH, "geometry": "none"}).json()
    assert "route_geometry" not in body


def test_gap_longer_than_range_is_a_clear_422(client, fake_osrm, stations):
    response = client.get(URL, {"start": START, "finish": FINISH, "range_miles": 100})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "range_gap"
    assert error["details"]["gap_miles"] > 100


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"start": START}, "finish"),
        ({"start": START, "finish": FINISH, "corridor_miles": 0}, "corridor_miles"),
        ({"start": START, "finish": FINISH, "mpg": "fast"}, "mpg"),
        ({"start": START, "finish": FINISH, "stop_cost": -1}, "stop_cost"),
    ],
)
def test_invalid_input_is_400(client, fake_osrm, params, field):
    response = client.get(URL, params)
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_input"
    assert field in error["details"]["fields"]
    assert fake_osrm.calls == []


def test_outside_usa_is_400_without_routing_call(client, fake_osrm):
    response = client.get(URL, {"start": "Toronto, ON", "finish": "Chicago, IL"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "outside_usa"
    assert fake_osrm.calls == []


def test_same_start_and_finish(client, fake_osrm):
    response = client.get(URL, {"start": "Chicago, IL", "finish": "chicago, il"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "same_location"


@pytest.mark.parametrize(
    ("fake", "status", "code"),
    [
        (FakeOsrm(error=requests.Timeout("slow")), 504, "routing_timeout"),
        (FakeOsrm(error=requests.ConnectionError("down")), 502, "routing_unavailable"),
        (FakeOsrm(response=FakeResponse(400, {"code": "NoRoute", "message": "Impossible route"})), 422, "no_route"),
        (FakeOsrm(response=FakeResponse(429, None)), 502, "routing_rate_limited"),
        (FakeOsrm(response=FakeResponse(502, None)), 502, "routing_bad_response"),
        (FakeOsrm(response=FakeResponse(400, {"code": "InvalidQuery"})), 502, "routing_error"),
    ],
)
def test_routing_failures_become_clean_json_errors(client, monkeypatch, stations, fake, status, code):
    monkeypatch.setattr("fuel.routing._http_get", fake)
    response = client.get(URL, {"start": START, "finish": FINISH})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "Traceback" not in response.content.decode()
    assert len(fake.calls) == 1  # no retries: never more than one routing call


def test_unexpected_error_is_a_clean_500(client, monkeypatch):
    def boom(_):
        raise ValueError("bug")

    monkeypatch.setattr("fuel.views.plan_trip", boom)
    response = client.get(URL, {"start": START, "finish": FINISH})
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "internal_error", "message": "Unexpected server error."}}


def test_map_page_error(client, fake_osrm):
    response = client.get("/map/", {"start": "Toronto, ON", "finish": "Chicago, IL"})
    assert response.status_code == 400
    assert "outside the USA" in response.content.decode()


def test_index_and_health(client):
    assert client.get("/").status_code == 200
    health = client.get("/api/health/").json()
    assert health["status"] == "ok" and health["stations"] > 6000


def test_real_station_table_long_trip(client, fake_osrm):
    """Real station file, fake straight route Chicago -> Denver (~900 miles)."""
    body = client.get(URL, {"start": "Chicago, IL", "finish": "Denver, CO", "corridor_miles": 25}).json()
    assert body["number_of_stops"] >= 1  # 911 miles: start fuel (<=500 mi) + one fill (<=500 mi)
    marks = [0.0] + [s["mile_marker"] for s in body["fuel_stops"]] + [body["distance_miles"]]
    assert all(b - a <= 500 for a, b in zip(marks, marks[1:]))
    assert body["timings_ms"]["total"] < 1000
