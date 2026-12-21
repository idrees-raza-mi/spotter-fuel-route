import pytest

from fuel.places import place_key, short_alias, strip_type_suffix
from fuel.stations import get_places


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("St. Louis", "Saint Louis"),
        ("Ft. Worth", "Fort Worth"),
        ("Mt. Vernon", "Mount Vernon"),
        ("N Little Rock", "North Little Rock"),
        ("Mc Donough", "McDonough"),
        ("Coeur d'Alene", "Coeur D Alene"),
        ("Española", "Espanola"),
        ("Winston-Salem", "Winston Salem"),
        ("  Effingham   ", "EFFINGHAM"),
    ],
)
def test_place_key_matches_spelling_variants(a, b):
    assert place_key(a) == place_key(b)


@pytest.mark.parametrize(
    ("census_name", "base"),
    [
        ("Tomah city", "Tomah"),
        ("Abanda CDP", "Abanda"),
        ("Boise City city", "Boise City"),
        ("Indianapolis city (balance)", "Indianapolis"),
        ("Nashville-Davidson metropolitan government (balance)", "Nashville-Davidson"),
        ("Juneau city and borough", "Juneau"),
        ("Carson City", "Carson City"),
    ],
)
def test_strip_type_suffix(census_name, base):
    assert strip_type_suffix(census_name) == base


def test_short_alias_for_consolidated_cities():
    assert short_alias("Nashville-Davidson") == "Nashville"
    assert short_alias("Louisville/Jefferson County") == "Louisville"
    assert short_alias("Chicago") is None


@pytest.mark.parametrize(
    ("city", "state", "lat", "lon"),
    [
        ("Chicago", "IL", 41.84, -87.68),
        ("New York", "NY", 40.66, -73.94),
        ("Los Angeles", "CA", 34.02, -118.41),
        ("Nashville", "TN", 36.17, -86.78),
        ("Louisville", "KY", 38.22, -85.74),
        ("Honolulu", "HI", 21.32, -157.85),
        ("Boise", "ID", 43.60, -116.23),
        ("St. Louis", "MO", 38.64, -90.25),
        ("saint louis", "mo", 38.64, -90.25),
        ("Washington", "DC", 38.90, -77.02),
    ],
)
def test_lookup_real_cities(city, state, lat, lon):
    place = get_places().lookup(city, state)
    assert place is not None
    assert place.lat == pytest.approx(lat, abs=0.05)
    assert place.lon == pytest.approx(lon, abs=0.05)


def test_lookup_unknown_city():
    assert get_places().lookup("Gotham", "NJ") is None
    assert get_places().lookup("Chicago", "TX") is None
