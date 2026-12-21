"""python manage.py build_places  ->  data/us_places.csv (town name -> point, for "City, ST" input)."""

from django.conf import settings
from django.core.management.base import BaseCommand

from fuel.data_build import CENSUS_PLACES_URL, download_and_extract, load_place_list
from fuel.places import build_index, write_places_csv


class Command(BaseCommand):
    help = "Build data/us_places.csv from the US Census Gazetteer places file (offline, run once)."

    def handle(self, *args, **options):
        cfg = settings.FUEL_ROUTE
        raw = settings.BASE_DIR / "data" / "raw" / "places"
        txt = download_and_extract(CENSUS_PLACES_URL, raw, ".txt", cfg["USER_AGENT"])
        index = build_index(load_place_list(txt))
        count = write_places_csv(index, cfg["PLACES_CSV"])
        self.stdout.write(self.style.SUCCESS(f"Wrote {count} places to {cfg['PLACES_CSV']}"))
