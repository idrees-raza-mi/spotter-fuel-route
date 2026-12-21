"""HTTP layer: validate input, call the service, shape the answer."""

from __future__ import annotations

from urllib.parse import urlencode

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .errors import ApiError
from .services import TripRequest, plan_trip
from .stations import get_places, get_stations

CFG = settings.FUEL_ROUTE


class RouteQuerySerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, help_text='"City, ST", "lat,lon" or free text')
    finish = serializers.CharField(max_length=200)
    corridor_miles = serializers.FloatField(min_value=0.5, max_value=50, default=CFG["DEFAULT_CORRIDOR_MILES"])
    range_miles = serializers.FloatField(min_value=50, max_value=3000, default=CFG["DEFAULT_RANGE_MILES"])
    mpg = serializers.FloatField(min_value=1, max_value=100, default=CFG["DEFAULT_MPG"])
    start_full = serializers.BooleanField(default=False)
    stop_cost = serializers.FloatField(min_value=0, max_value=1000, default=CFG["DEFAULT_STOP_COST"])
    geometry = serializers.ChoiceField(choices=["simplified", "none"], default="simplified")

    def to_trip(self) -> TripRequest:
        d = self.validated_data
        return TripRequest(
            start=d["start"],
            finish=d["finish"],
            corridor_miles=d["corridor_miles"],
            range_miles=d["range_miles"],
            mpg=d["mpg"],
            start_full=d["start_full"],
            stop_cost=d["stop_cost"],
            include_geometry=d["geometry"] != "none",
        )


# Order of keys in the answer: the summary first, the big route shape last.
_KEY_ORDER = [
    "start",
    "finish",
    "distance_miles",
    "duration",
    "total_fuel_cost",
    "currency",
    "total_gallons",
    "number_of_stops",
    "fuel_stops",
    "starting_fuel",
    "cheapest_possible",
    "map_url",
    "external_api_calls",
    "route_cache",
    "timings_ms",
    "stations_near_route",
    "parameters",
    "assumptions",
    "route_geometry",
]


class RouteView(APIView):
    """GET /api/route/?start=Chicago, IL&finish=Denver, CO  (POST with a JSON body works too)."""

    def get(self, request: Request) -> Response:
        return self._plan(request, request.query_params)

    def post(self, request: Request) -> Response:
        return self._plan(request, request.data)

    def _plan(self, request: Request, data) -> Response:
        serializer = RouteQuerySerializer(data=data)
        serializer.is_valid(raise_exception=True)
        trip = serializer.to_trip()
        result = plan_trip(trip)
        result["map_url"] = request.build_absolute_uri(map_path(trip))
        return Response({key: result[key] for key in _KEY_ORDER if key in result})


class HealthView(APIView):
    def get(self, request: Request) -> Response:
        return Response({"status": "ok", "stations": len(get_stations()), "places": len(get_places())})


def map_path(trip: TripRequest) -> str:
    params = {"start": trip.start, "finish": trip.finish}
    if trip.corridor_miles != CFG["DEFAULT_CORRIDOR_MILES"]:
        params["corridor_miles"] = f"{trip.corridor_miles:g}"
    if trip.range_miles != CFG["DEFAULT_RANGE_MILES"]:
        params["range_miles"] = f"{trip.range_miles:g}"
    if trip.mpg != CFG["DEFAULT_MPG"]:
        params["mpg"] = f"{trip.mpg:g}"
    if trip.start_full:
        params["start_full"] = "true"
    if trip.stop_cost != CFG["DEFAULT_STOP_COST"]:
        params["stop_cost"] = f"{trip.stop_cost:g}"
    return reverse("fuel:map") + "?" + urlencode(params)


def map_view(request: HttpRequest) -> HttpResponse:
    """HTML map of the plan. Uses the cached route, so it makes no extra routing call."""
    serializer = RouteQuerySerializer(data=request.GET)
    if not serializer.is_valid():
        return _error_page(request, 400, "Please give a start and a finish.", serializer.errors)
    trip = serializer.to_trip()
    try:
        plan = plan_trip(trip)
    except ApiError as exc:
        return _error_page(request, exc.status, exc.message, exc.details)
    api_url = reverse("fuel:route") + "?" + map_path(trip).split("?", 1)[1] + "&geometry=none"
    return render(request, "fuel/map.html", {"plan": plan, "api_url": api_url})


def index_view(request: HttpRequest) -> HttpResponse:
    return render(request, "fuel/index.html")


def _error_page(request: HttpRequest, status: int, message: str, details) -> HttpResponse:
    context = {"status": status, "message": message, "details": details}
    return render(request, "fuel/error.html", context, status=status)
