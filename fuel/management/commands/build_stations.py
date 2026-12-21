"""python manage.py build_stations [--nominatim]  ->  data/stations.csv (stations with coordinates).

Runs once, offline. The API never geocodes a station at request time.
"""

import json
from dataclasses import asdict
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from fuel.data_build import (
    CENSUS_COUSUBS_URL,
    CENSUS_PLACES_URL,
    NominatimTownLookup,
    clean_and_dedupe,
    download_and_extract,
    geocode_stations,
    load_place_list,
    read_fuel_file,
    write_stations_csv,
)
from fuel.places import read_gazetteer


class Command(BaseCommand):
    help = "Clean the fuel price file and give every station the coordinates of its town."

    def add_arguments(self, parser):
        data = settings.BASE_DIR / "data"
        parser.add_argument("--fuel-csv", type=Path, default=data / "fuel-prices-for-be-assessment.csv")
        parser.add_argument(
            "--nominatim",
            action="store_true",
            help="Look up towns missing from the Census files on OpenStreetMap Nominatim "
            "(max 1 request/second, cached in data/nominatim_towns.json).",
        )

    def handle(self, *args, **options):
        cfg = settings.FUEL_ROUTE
        data = settings.BASE_DIR / "data"
        places_txt = download_and_extract(CENSUS_PLACES_URL, data / "raw" / "places", ".txt", cfg["USER_AGENT"])
        cousubs_txt = download_and_extract(CENSUS_COUSUBS_URL, data / "raw" / "cousubs", ".txt", cfg["USER_AGENT"])

        stations, clean_report = clean_and_dedupe(read_fuel_file(options["fuel_csv"]))
        cache_file = data / "nominatim_towns.json"
        fallback = NominatimTownLookup(cache_file, cfg["USER_AGENT"]) if options["nominatim"] else None
        if fallback is None and cache_file.exists():
            # Re-use earlier answers without making any new request.
            cached = NominatimTownLookup(cache_file, cfg["USER_AGENT"])
            fallback = lambda city, state: (  # noqa: E731
                (hit["lat"], hit["lon"]) if (hit := cached.cache.get(f"{city}|{state}")) else None
            )
        located, geo_report = geocode_stations(
            stations,
            load_place_list(places_txt),
            read_gazetteer(cousubs_txt, is_county_subdivision=True),
            fallback,
        )
        write_stations_csv(located, cfg["STATIONS_CSV"])

        report = {"clean": asdict(clean_report), "geocode": asdict(geo_report)}
        if getattr(fallback, "errors", None):
            report["nominatim_errors"] = fallback.errors
        (data / "stations_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        self.stdout.write(json.dumps(report, indent=2))
        self.stdout.write(self.style.SUCCESS(f"Wrote {len(located)} stations to {cfg['STATIONS_CSV']}"))
