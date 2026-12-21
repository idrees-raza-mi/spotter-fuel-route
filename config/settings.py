"""Django settings for the fuel route API.

Local development defaults; every value that matters can be changed with an
environment variable. No database is used: the station table is a read-only CSV
loaded into memory once.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    return default if value is None else value.strip().lower() in {"1", "true", "yes", "on"}


# Dev-only key; set DJANGO_SECRET_KEY in any real deployment.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-not-secret-fuel-route-assessment")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1],testserver").split(",")

INSTALLED_APPS = [
    "rest_framework",
    "fuel",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# No database: nothing in this app is written, and stations are read from data/stations.csv.
DATABASES = {}

# Route results are cached so a repeated request (or the map page) makes zero routing calls.
# File cache survives a server restart, which is handy for demos; tests use an in-memory cache.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.environ.get("DJANGO_CACHE_DIR", str(BASE_DIR / ".cache" / "django")),
        "OPTIONS": {"MAX_ENTRIES": 2000},
    }
}

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser", "rest_framework.parsers.FormParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "fuel.errors.api_exception_handler",
}

FUEL_ROUTE = {
    "STATIONS_CSV": BASE_DIR / "data" / "stations.csv",
    "PLACES_CSV": BASE_DIR / "data" / "us_places.csv",
    "BOUNDARY_JSON": BASE_DIR / "data" / "us_boundary.json",
    "OSRM_BASE_URL": os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org"),
    "NOMINATIM_SEARCH_URL": os.environ.get("NOMINATIM_SEARCH_URL", "https://nominatim.openstreetmap.org/search"),
    # Free text like "Times Square, New York" needs one Nominatim call (cached). "City, ST" and
    # "lat,lon" never do. Set to 0 to allow only offline inputs.
    "ALLOW_FREE_TEXT_GEOCODING": env_bool("FUEL_ALLOW_FREE_TEXT_GEOCODING", True),
    "USER_AGENT": "fuel-route-assessment/1.0",
    "HTTP_CONNECT_TIMEOUT_S": 5,
    "HTTP_READ_TIMEOUT_S": float(os.environ.get("FUEL_HTTP_READ_TIMEOUT_S", "25")),
    "ROUTE_CACHE_SECONDS": 7 * 24 * 3600,
    "GEOCODE_CACHE_SECONDS": 30 * 24 * 3600,
    "DEFAULT_CORRIDOR_MILES": 10.0,
    "DEFAULT_RANGE_MILES": 500.0,
    "DEFAULT_MPG": 10.0,
    # Dollars added per stop when CHOOSING stops (about 15-20 min of driver time). 0 = cheapest fuel only.
    "DEFAULT_STOP_COST": 10.0,
    "BOUNDARY_TOLERANCE_MILES": 1.0,
    # Route shape used for the station search (fine) and for the response / map (lighter).
    "ANALYSIS_SIMPLIFY_MILES": 0.02,
    "DISPLAY_SIMPLIFY_MILES": 0.1,
    "PRELOAD_DATA": env_bool("FUEL_PRELOAD_DATA", True),
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "loggers": {"fuel": {"handlers": ["console"], "level": os.environ.get("FUEL_LOG_LEVEL", "INFO")}},
}
