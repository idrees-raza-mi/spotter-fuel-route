import numpy as np
import pytest

from fuel.geo import (
    MILES_PER_DEGREE,
    Boundary,
    cumulative_miles,
    haversine_miles,
    simplify,
    stations_near_route,
)
from fuel.stations import get_boundary


def test_haversine_known_distance():
    # New York City -> Los Angeles, great-circle distance is about 2,445 miles.
    assert float(haversine_miles(40.7128, -74.0060, 34.0522, -118.2437)) == pytest.approx(2445, abs=5)


def test_cumulative_miles_starts_at_zero_and_adds_up():
    lat = np.array([40.0, 40.0, 40.0])
    lon = np.array([-100.0, -99.0, -98.0])
    miles = cumulative_miles(lat, lon)
    assert miles[0] == 0
    assert miles[2] == pytest.approx(2 * miles[1])


def test_simplify_drops_points_on_a_straight_line():
    lat = np.full(101, 40.0)
    lon = np.linspace(-100, -99, 101)
    assert simplify(lat, lon, 0.01).tolist() == [0, 100]


def test_simplify_keeps_a_real_corner_and_respects_tolerance():
    rng = np.random.default_rng(1)
    lat = np.concatenate([np.full(50, 40.0), np.linspace(40.0, 41.0, 50)]) + rng.normal(0, 0.0001, 100)
    lon = np.concatenate([np.linspace(-100, -99, 50), np.full(50, -99.0)]) + rng.normal(0, 0.0001, 100)
    keep = simplify(lat, lon, 0.05)
    assert 49 in keep or 50 in keep  # the corner survives
    assert len(keep) < 20
    # Every removed point is close to the simplified line.
    cos = np.cos(np.radians(lat.mean()))
    x, y = lon * cos * MILES_PER_DEGREE, lat * MILES_PER_DEGREE
    for a, b in zip(keep[:-1], keep[1:]):
        for i in range(a + 1, b):
            ab = np.array([x[b] - x[a], y[b] - y[a]])
            ap = np.array([x[i] - x[a], y[i] - y[a]])
            t = np.clip(ap @ ab / (ab @ ab), 0, 1)
            assert np.hypot(*(ap - t * ab)) <= 0.05 + 1e-9


def straight_route(points=200):
    """A route along latitude 40 from longitude -100 to -98 (about 106 miles)."""
    lat = np.full(points, 40.0)
    lon = np.linspace(-100.0, -98.0, points)
    return lat, lon, cumulative_miles(lat, lon)


def test_stations_near_route_distance_and_mile_marker():
    lat, lon, miles = straight_route()
    north_5mi = 40.0 + 5 / MILES_PER_DEGREE
    north_15mi = 40.0 + 15 / MILES_PER_DEGREE
    st_lat = np.array([north_5mi, north_15mi, 40.0, 40.0])
    st_lon = np.array([-99.0, -99.0, -98.5, -97.0])  # 4th is 50+ miles past the end
    match = stations_near_route(lat, lon, miles, st_lat, st_lon, corridor_miles=10, piece_size=16)

    assert match.station_index.tolist() == [0, 2]  # sorted by mile marker
    assert match.offset_miles[0] == pytest.approx(5.0, abs=0.05)
    assert match.offset_miles[1] == pytest.approx(0.0, abs=1e-6)
    half_way = miles[-1] / 2
    assert match.mile_marker[0] == pytest.approx(half_way, abs=0.2)
    assert match.mile_marker[1] == pytest.approx(miles[-1] * 0.75, abs=0.2)


def test_stations_near_route_same_result_for_any_piece_size():
    lat, lon, miles = straight_route(500)
    rng = np.random.default_rng(3)
    st_lat = 40.0 + rng.uniform(-0.3, 0.3, 300)
    st_lon = rng.uniform(-100.2, -97.8, 300)
    a = stations_near_route(lat, lon, miles, st_lat, st_lon, 8, piece_size=7)
    b = stations_near_route(lat, lon, miles, st_lat, st_lon, 8, piece_size=1000)
    assert a.station_index.tolist() == b.station_index.tolist()
    assert np.allclose(a.offset_miles, b.offset_miles)


def test_stations_near_route_with_no_station():
    lat, lon, miles = straight_route()
    match = stations_near_route(lat, lon, miles, np.array([30.0]), np.array([-80.0]), 10)
    assert len(match.station_index) == 0


def test_boundary_square_and_tolerance():
    square = Boundary([[(-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)]])
    assert square.contains(0.0, 0.0)
    assert not square.contains(0.0, 1.05)  # ~3.5 miles outside
    assert square.contains(0.0, 1.01, tolerance_miles=1.0)  # ~0.7 miles outside: accepted


@pytest.mark.parametrize(
    ("name", "lat", "lon", "inside"),
    [
        ("Chicago", 41.8781, -87.6298, True),
        ("Honolulu", 21.3069, -157.8583, True),
        ("Anchorage", 61.2181, -149.9003, True),
        ("Key West", 24.5551, -81.7800, True),
        ("Toronto", 43.6532, -79.3832, False),
        ("Vancouver", 49.2827, -123.1207, False),
        ("Mexico City", 19.4326, -99.1332, False),
        ("Monterrey", 25.6866, -100.3161, False),
        ("San Juan, Puerto Rico", 18.4655, -66.1057, False),
        ("Atlantic Ocean", 35.0, -60.0, False),
    ],
)
def test_us_boundary(name, lat, lon, inside):
    assert get_boundary().contains(lat, lon, tolerance_miles=1.0) is inside, name
