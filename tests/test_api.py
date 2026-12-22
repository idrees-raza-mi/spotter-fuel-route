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


# ---------------------------------------------------------------------------
# Edge cases: bad input, wrong method, broken data files, the planner page.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"start": "   ", "finish": FINISH}, "start"),
        ({"start": START, "finish": ""}, "finish"),
        ({"start": "x" * 201, "finish": FINISH}, "start"),
    ],
)
def test_blank_or_too_long_place_is_a_clear_400(client, fake_osrm, params, field):
    response = client.get(URL, params)
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_input"
    assert field in error["details"]["fields"]
    assert error["message"].startswith("Please check the input.") and field in error["message"]
    assert fake_osrm.calls == []


def test_gibberish_place_is_a_clear_400(client, fake_osrm, monkeypatch):
    monkeypatch.setattr("fuel.locations._http_get", lambda *args, **kwargs: FakeResponse(200, []))
    response = client.get(URL, {"start": "qwzxv blorp", "finish": "Chicago, IL"})
    assert response.status_code == 400
    error = response.json()["error"]
    assert (error["code"], error["details"]["field"]) == ("location_not_found", "start")
    assert fake_osrm.calls == []


def test_geocoder_timeout_is_a_clean_504(client, fake_osrm, monkeypatch):
    def slow(*args, **kwargs):
        raise requests.Timeout("slow")

    monkeypatch.setattr("fuel.locations._http_get", slow)
    response = client.get(URL, {"start": "Times Square, New York", "finish": "Chicago, IL"})
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "geocoding_timeout"
    assert fake_osrm.calls == []


@pytest.mark.parametrize("method", ["put", "patch", "delete"])
def test_wrong_http_method_is_a_json_405(client, method):
    response = getattr(client, method)(URL)
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def test_malformed_json_body_is_a_json_400(client, fake_osrm):
    response = client.post(URL, data='{"start": "Chicago, IL", oops', content_type="application/json")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "parse_error"
    assert fake_osrm.calls == []


def test_no_station_near_the_route_is_a_clear_422(client, fake_osrm, monkeypatch):
    monkeypatch.setattr("fuel.services.get_stations", lambda: table([(1, 30.0, -80.0, 3.0)]))  # far from the route
    # Short trip (~265 miles, inside the range): nothing to price the fuel with.
    response = client.get(URL, {"start": START, "finish": "40.0,-95.0"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "no_stations_on_route"
    # Long trip (~530 miles): the first 500 miles have no station at all.
    response = client.get(URL, {"start": START, "finish": FINISH})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "range_gap"


def test_stop_cost_default_and_zero(client, fake_osrm, stations):
    default = client.get(URL, {"start": START, "finish": FINISH}).json()
    assert default["parameters"]["stop_cost"] == 10.0
    cheapest = client.get(URL, {"start": START, "finish": FINISH, "stop_cost": 0}).json()
    assert cheapest["parameters"]["stop_cost"] == 0.0
    assert cheapest["total_fuel_cost"] == cheapest["cheapest_possible"]["total_fuel_cost"]
    assert cheapest["total_fuel_cost"] <= default["total_fuel_cost"]


@pytest.fixture
def fresh_data_tables():
    """Forget the loaded tables before and after, so a test can point at a broken file."""
    from fuel import stations as module

    loaders = (module.get_stations, module.get_places, module.get_boundary)
    for loader in loaders:
        loader.cache_clear()
    yield
    for loader in loaders:
        loader.cache_clear()


def test_missing_station_file_is_a_clear_503(client, settings, tmp_path, fresh_data_tables):
    settings.FUEL_ROUTE = {**settings.FUEL_ROUTE, "STATIONS_CSV": tmp_path / "missing.csv"}
    response = client.get("/api/health/")
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "data_unavailable"
    assert "build_stations" in error["message"]
    assert "Traceback" not in response.content.decode()


@pytest.mark.parametrize(
    "content",
    [
        "wrong,header\n1,2\n",  # missing columns
        "id,name,address,city,state,lat,lon,price\n",  # no rows
        "id,name,address,city,state,lat,lon,price\n1,A,I-1,Town,KS,40.0,-99.5,0\n",  # zero price
    ],
)
def test_broken_station_file_is_a_clear_503(client, settings, tmp_path, fresh_data_tables, fake_osrm, content):
    broken = tmp_path / "stations.csv"
    broken.write_text(content, encoding="utf-8")
    settings.FUEL_ROUTE = {**settings.FUEL_ROUTE, "STATIONS_CSV": broken}
    response = client.get(URL, {"start": START, "finish": FINISH})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "data_unavailable"


def test_home_page_explains_what_to_do(client):
    response = client.get("/")
    assert response.status_code == 200
    html = response.content.decode()
    assert "Cheapest fuel stops for a truck trip across the USA" in html
    assert 'id="trip-form"' in html and "Plan fuel stops" in html
    assert '"state": "empty"' in html


def test_planner_page_shows_input_errors_with_400(client, fake_osrm):
    response = client.get("/map/", {"start": "", "finish": "Chicago, IL"})
    assert response.status_code == 400
    assert "Please check the input." in response.content.decode()
    assert fake_osrm.calls == []


def test_planner_page_never_shows_a_stack_trace(client, monkeypatch):
    def boom(_):
        raise ValueError("bug")

    monkeypatch.setattr("fuel.views.plan_trip", boom)
    response = client.get("/map/", {"start": START, "finish": FINISH})
    assert response.status_code == 500
    html = response.content.decode()
    assert "Unexpected server error." in html and "Traceback" not in html


def test_planner_page_keeps_the_inputs_after_refresh(client, fake_osrm, stations):
    response = client.get("/map/", {"start": START, "finish": FINISH, "stop_cost": "0", "start_full": "true"})
    assert response.status_code == 200
    html = response.content.decode()
    assert f'value="{START}"' in html and 'value="0"' in html and "checked" in html
    assert '"state": "result"' in html
