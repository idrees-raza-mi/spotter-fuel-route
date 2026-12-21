"""python manage.py build_boundary  ->  data/us_boundary.json (outline of the 50 states + DC)."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand

from fuel.data_build import CENSUS_NATION_URL, build_boundary, download_and_extract, parse_kml_rings


class Command(BaseCommand):
    help = "Build data/us_boundary.json from the Census cartographic boundary file (offline, run once)."

    def add_arguments(self, parser):
        parser.add_argument("--tolerance-miles", type=float, default=0.1, help="Simplification tolerance.")

    def handle(self, *args, **options):
        cfg = settings.FUEL_ROUTE
        raw = settings.BASE_DIR / "data" / "raw" / "boundary"
        kml = download_and_extract(CENSUS_NATION_URL, raw, ".kml", cfg["USER_AGENT"])
        rings = build_boundary(parse_kml_rings(kml), options["tolerance_miles"])
        payload = {
            "source": "US Census Bureau, cartographic boundary file cb_2025_us_nation_5m (public domain)",
            "note": "50 states + DC only; simplified; coordinates are [lon, lat]",
            "simplify_tolerance_miles": options["tolerance_miles"],
            "rings": rings,
        }
        cfg["BOUNDARY_JSON"].write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        vertices = sum(len(r) for r in rings)
        self.stdout.write(self.style.SUCCESS(f"Wrote {len(rings)} rings / {vertices} points to {cfg['BOUNDARY_JSON']}"))
