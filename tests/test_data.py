"""The offline data build and the committed data files."""

import csv
from pathlib import Path

import pytest
from django.conf import settings

from fuel.data_build import clean_and_dedupe, geocode_stations
from fuel.places import US_STATES, Place
from fuel.stations import get_boundary, get_stations


def row(station_id, name, city, state, price):
    return {
        "OPIS Truckstop ID": str(station_id),
        "Truckstop Name": name,
        "Address": "I-44, EXIT 283",
        "City": city,
        "State": state,
        "Rack ID": "307",
        "Retail Price": str(price),
    }


def test_clean_drops_canada_and_merges_duplicate_ids():
    rows = [
        row(1, "PILOT #1", "Tomah", "WI", 3.0),
        row(1, "PILOT TRAVEL CENTER #1", "Tomah", "WI", 3.2),
        row(1, "PILOT #1", "Tomah", "WI", 3.4),
        row(2, "FLYING J", "Calgary", "AB", 1.5),
        row(3, "LOVES", "Big Cabin", "OK", 3.1),
    ]
    stations, report = clean_and_dedupe(rows)
    assert [s.station_id for s in stations] == [1, 3]
    merged = stations[0]
    assert merged.price == pytest.approx(3.2)  # average of 3.0, 3.2, 3.4
    assert merged.name == "PILOT #1"  # most common spelling
    assert merged.listings == 3
    assert (report.rows_outside_usa, report.unique_us_stations, report.duplicate_ids) == (1, 2, 1)


def test_clean_rejects_unknown_state_codes():
    with pytest.raises(ValueError):
        clean_and_dedupe([row(1, "X", "Somewhere", "ZZ", 3.0)])


def test_geocode_order_place_then_subdivision_then_fallback():
    stations, _ = clean_and_dedupe(
        [
            row(1, "A", "St. Louis", "MO", 3.0),  # Census place, spelled differently
            row(2, "B", "Lodi", "NJ", 3.0),  # only a county subdivision ("Lodi township")
            row(3, "C", "Breezewood", "PA", 3.0),  # only the fallback knows it
            row(4, "D", "Nowhere", "KS", 3.0),  # nobody knows it: dropped
        ]
    )
    places = [Place("Saint Louis", "MO", 38.6, -90.2, 0)]
    subdivisions = [Place("Lodi", "NJ", 40.9, -74.1, 3)]
    asked = []

    def fallback(city, state):
        asked.append(city)
        return (40.0, -78.2) if city == "Breezewood" else None

    located, report = geocode_stations(stations, places, subdivisions, fallback)
    assert [s.geocode for s in located] == ["census_place", "census_county_subdivision", "nominatim"]
    assert asked == ["Breezewood", "Nowhere"]
    assert report.unresolved_towns == ["Nowhere, KS"]
    assert report.stations_dropped == 1


def test_committed_station_table_is_clean():
    path = Path(settings.FUEL_ROUTE["STATIONS_CSV"])
    with open(path, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    ids = [r["id"] for r in rows]
    assert len(rows) > 6500
    assert len(ids) == len(set(ids))  # one row per station
    assert {r["state"] for r in rows} <= US_STATES
    prices = [float(r["price"]) for r in rows]
    assert min(prices) > 2.5 and max(prices) < 6.5


def test_every_station_is_inside_the_usa():
    table = get_stations()
    boundary = get_boundary()
    outside = [i for i in range(len(table)) if not boundary.contains(table.lat[i], table.lon[i], 1.0)]
    assert outside == []
