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
        from .errors import ApiError
        from .stations import preload

        try:
            preload()
        except (ApiError, FileNotFoundError) as exc:  # e.g. while running the build_* commands the first time
            # The server still starts; requests get a clear 503 "data_unavailable" until the file is fixed.
            logger.warning("Data not loaded at start-up: %s", exc)
