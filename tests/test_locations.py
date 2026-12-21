import pytest
import requests

from fuel.errors import ApiError
from fuel.locations import resolve_location
from tests.conftest import FakeResponse


class FakeNominatim:
    def __init__(self, results=None, error=None):
        self.results = results if results is not None else []
        self.error = error
        self.calls = 0

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls += 1
        if self.error:
            raise self.error
        return FakeResponse(200, self.results)


@pytest.fixture
def nominatim(monkeypatch):
    fake = FakeNominatim([{"lat": "40.758", "lon": "-73.9855", "display_name": "Times Square, New York, USA"}])
    monkeypatch.setattr("fuel.locations._http_get", fake)
    return fake


def test_coordinates_need_no_external_call():
    loc, calls = resolve_location("41.8781, -87.6298", "start")
    assert (loc.lat, loc.lon, loc.source, calls) == (41.8781, -87.6298, "coordinates", 0)


def test_city_state_uses_the_offline_census_list():
    loc, calls = resolve_location("Chicago, IL", "start")
    assert loc.source == "census_gazetteer"
    assert calls == 0
    assert loc.label == "Chicago, IL"


def test_city_state_accepts_country_suffix_and_lowercase():
    loc, calls = resolve_location("denver, co, USA", "finish")
    assert loc.label == "Denver, CO" and calls == 0


@pytest.mark.parametrize("text", ["43.6532,-79.3832", "Toronto, ON", "19.4326,-99.1332"])
def test_points_outside_usa_are_rejected(text):
    with pytest.raises(ApiError) as err:
        resolve_location(text, "start")
    assert err.value.status == 400
    assert err.value.code == "outside_usa"


def test_swapped_lon_lat_gets_a_hint():
    with pytest.raises(ApiError) as err:
        resolve_location("-87.6298,41.8781", "start")
    assert err.value.code == "outside_usa"
    assert "lat,lon" in err.value.message


def test_invalid_coordinates():
    with pytest.raises(ApiError) as err:
        resolve_location("123.0,45.0", "start")
    assert err.value.code == "invalid_coordinates"


def test_free_text_calls_nominatim_once_then_uses_cache(nominatim):
    loc, calls = resolve_location("Times Square, New York", "start")
    assert (calls, loc.source) == (1, "nominatim")
    loc2, calls2 = resolve_location("times square,   new york", "start")
    assert (calls2, loc2.source) == (0, "nominatim_cache")
    assert nominatim.calls == 1


def test_unknown_city_falls_back_to_nominatim(nominatim):
    loc, calls = resolve_location("Breezewood, PA", "start")
    assert calls == 1 and loc.source == "nominatim"


def test_free_text_not_found(monkeypatch):
    monkeypatch.setattr("fuel.locations._http_get", FakeNominatim([]))
    with pytest.raises(ApiError) as err:
        resolve_location("Nowhere Special Place", "finish")
    assert (err.value.status, err.value.code) == (400, "location_not_found")


def test_free_text_service_down(monkeypatch):
    monkeypatch.setattr("fuel.locations._http_get", FakeNominatim(error=requests.ConnectionError("down")))
    with pytest.raises(ApiError) as err:
        resolve_location("Somewhere In Kansas", "start")
    assert (err.value.status, err.value.code) == (502, "geocoding_unavailable")


def test_free_text_can_be_switched_off(settings, nominatim):
    settings.FUEL_ROUTE = {**settings.FUEL_ROUTE, "ALLOW_FREE_TEXT_GEOCODING": False}
    with pytest.raises(ApiError) as err:
        resolve_location("Times Square, New York", "start")
    assert err.value.code == "location_not_found"
    assert nominatim.calls == 0


def test_empty_input():
    with pytest.raises(ApiError) as err:
        resolve_location("   ", "start")
    assert err.value.status == 400
