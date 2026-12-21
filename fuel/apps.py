import logging

from django.apps import AppConfig
from django.conf import settings

logger = logging.getLogger("fuel")


class FuelConfig(AppConfig):
    name = "fuel"
    verbose_name = "Fuel route planner"

    def ready(self) -> None:
        # Load the station table, the town list and the US outline once, at start-up,
        # so the first request is as fast as the next ones.
        if not settings.FUEL_ROUTE.get("PRELOAD_DATA"):
            return
        from .stations import preload

        try:
            preload()
        except FileNotFoundError as exc:  # e.g. while running the build_* commands for the first time
            logger.warning("Data file missing, skipping preload: %s", exc)
