"""The whole request in one place: resolve points -> route -> stations near route -> fuel plan."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from time import perf_counter

from .errors import ApiError
from .geo import CorridorMatch, haversine_miles, stations_near_route
from .locations import Location, resolve_location
from .optimizer import FuelPlan, NoFuelPlan, optimise
from .routing import Route, get_route
from .stations import StationTable, get_stations

logger = logging.getLogger("fuel")


@dataclass(frozen=True)
class TripRequest:
    start: str
    finish: str
    corridor_miles: float = 10.0
    range_miles: float = 500.0
    mpg: float = 10.0
    start_full: bool = False
    stop_cost: float = 10.0
    include_geometry: bool = True


def plan_trip(req: TripRequest) -> dict:
    t0 = perf_counter()
    start, start_calls = resolve_location(req.start, "start")
    finish, finish_calls = resolve_location(req.finish, "finish")
    if float(haversine_miles(start.lat, start.lon, finish.lat, finish.lon)) < 0.1:
        raise ApiError(400, "same_location", "Start and finish are the same place.")
    t1 = perf_counter()

    route, from_cache = get_route(start, finish)
    t2 = perf_counter()

    table = get_stations()
    match = stations_near_route(route.lat, route.lon, route.miles, table.lat, table.lon, req.corridor_miles)
    t3 = perf_counter()

    miles = match.mile_marker.tolist()
    prices = table.price[match.station_index].tolist()
    options = dict(range_miles=req.range_miles, mpg=req.mpg, start_full=req.start_full)
    try:
        plan = optimise(miles, prices, route.distance_miles, stop_cost=req.stop_cost, **options)
        # For transparency: the lowest possible fuel bill, ignoring the time each stop takes.
        cheapest = optimise(miles, prices, route.distance_miles, stop_cost=0.0, **options) if req.stop_cost else plan
    except NoFuelPlan as exc:
        raise ApiError(422, exc.code, exc.message, exc.details) from exc
    t4 = perf_counter()

    result = _build_response(req, start, finish, route, table, match, plan)
    result["cheapest_possible"] = {
        "total_fuel_cost": _total_cost(cheapest),
        "number_of_stops": len(cheapest.purchases),
        "note": "stop_cost=0: the lowest possible fuel bill, even if it means extra stops for a few gallons.",
    }
    t5 = perf_counter()
    routing_calls = 0 if from_cache else 1
    result["external_api_calls"] = {
        "total": routing_calls + start_calls + finish_calls,
        "osrm_route": routing_calls,
        "nominatim_geocode": start_calls + finish_calls,
    }
    result["route_cache"] = "hit" if from_cache else "miss"
    result["timings_ms"] = {
        "resolve_locations": _ms(t1 - t0),
        "routing": _ms(t2 - t1),
        "stations_near_route": _ms(t3 - t2),
        "fuel_optimizer": _ms(t4 - t3),
        "build_response": _ms(t5 - t4),
        "total": _ms(t5 - t0),
    }
    logger.info(
        "%s -> %s: %.0f mi, %d stops, $%.2f, external calls %d, route cache %s, %.0f ms",
        start.label,
        finish.label,
        route.distance_miles,
        len(plan.purchases),
        result["total_fuel_cost"],
        result["external_api_calls"]["total"],
        result["route_cache"],
        result["timings_ms"]["total"],
    )
    return result


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


def _total_cost(plan: FuelPlan) -> float:
    """Sum of the rounded line items, so the numbers in the answer add up exactly."""
    return round(round(plan.starting_cost, 2) + sum(round(p.cost, 2) for p in plan.purchases), 2)


def _build_response(
    req: TripRequest,
    start: Location,
    finish: Location,
    route: Route,
    table: StationTable,
    match: CorridorMatch,
    plan: FuelPlan,
) -> dict:
    capacity = req.range_miles / req.mpg

    def station_info(k: int) -> dict:
        """k = position in the corridor match list."""
        i = int(match.station_index[k])
        return {
            "station_id": int(table.ids[i]),
            "name": table.names[i],
            "address": table.addresses[i],
            "city": table.cities[i],
            "state": table.states[i],
            "lat": round(float(table.lat[i]), 5),
            "lon": round(float(table.lon[i]), 5),
            "distance_from_route_miles": round(float(match.offset_miles[k]), 2),
        }

    # Replay the plan to show the tank level at each stop (helps to check the plan by eye).
    fuel, pos = plan.starting_gallons, 0.0
    stops = []
    for order, p in enumerate(plan.purchases, start=1):
        fuel -= (p.mile - pos) / req.mpg
        arrival = max(fuel, 0.0)
        fuel = arrival + p.gallons
        pos = p.mile
        stops.append(
            {
                "order": order,
                **station_info(p.station),
                "mile_marker": round(p.mile, 1),
                "price_per_gallon": round(p.price, 3),
                "gallons": round(p.gallons, 2),
                "cost": round(p.cost, 2),
                "tank_on_arrival_gallons": round(arrival, 2),
                "tank_after_fill_gallons": round(fuel, 2),
                "fills_tank": abs(fuel - capacity) < 1e-6,
            }
        )

    if plan.starting_price is not None:
        k = plan.starting_station
        starting_fuel = {
            "gallons": round(plan.starting_gallons, 2),
            "miles_covered": round(plan.starting_gallons * req.mpg, 1),
            "price_per_gallon": round(plan.starting_price, 3),
            "cost": round(plan.starting_cost, 2),
            "valued_at_station_id": int(table.ids[match.station_index[k]]),
            "explanation": "Fuel used from the start to the first stop, valued at that stop's price.",
        }
    else:
        starting_fuel = {
            "gallons": round(plan.starting_gallons, 2),
            "miles_covered": round(min(plan.starting_gallons * req.mpg, route.distance_miles), 1),
            "price_per_gallon": None,
            "cost": 0.0,
            "valued_at_station_id": None,
            "explanation": "The truck starts with a full tank that is already paid for (not counted).",
        }

    total_cost = _total_cost(plan)
    hours, minutes = divmod(round(route.duration_seconds / 60), 60)
    result = {
        "start": start.as_dict(),
        "finish": finish.as_dict(),
        "distance_miles": round(route.distance_miles, 1),
        "duration": {"seconds": round(route.duration_seconds), "text": f"{hours} h {minutes} min"},
        "total_fuel_cost": total_cost,
        "currency": "USD",
        "total_gallons": round(plan.total_gallons, 2),
        "number_of_stops": len(stops),
        "fuel_stops": stops,
        "starting_fuel": starting_fuel,
        "stations_near_route": len(match.station_index),
        "parameters": {
            "corridor_miles": req.corridor_miles,
            "range_miles": req.range_miles,
            "mpg": req.mpg,
            "tank_gallons": round(capacity, 2),
            "start_full": req.start_full,
            "stop_cost": req.stop_cost,
        },
        "assumptions": _assumptions(req, route),
    }
    if req.include_geometry:
        result["route_geometry"] = {"type": "LineString", "coordinates": route.display}
    return result


def _assumptions(req: TripRequest, route: Route) -> list[str]:
    tank = req.range_miles / req.mpg
    lines = [
        f"Vehicle range {req.range_miles:g} miles at {req.mpg:g} miles per gallon (tank = {tank:g} gallons).",
    ]
    if req.start_full:
        lines.append(
            "start_full=true: the truck leaves with a full tank that is already paid for. "
            "Only fuel bought on the way is counted, and the truck arrives (nearly) empty."
        )
    else:
        lines.append(
            "The trip pays for all the fuel it burns "
            f"({route.distance_miles:,.0f} miles / {req.mpg:g} mpg = {route.distance_miles / req.mpg:,.1f} gallons). "
            "The truck leaves with just enough fuel to reach its first stop; that fuel is valued at the first "
            "stop's price. The truck arrives with an empty tank."
        )
    if req.stop_cost:
        lines.append(
            f"To choose the stops, each stop also counts as ${req.stop_cost:g} (driver time), so the truck does "
            "not stop to buy a gallon and save a few cents. total_fuel_cost is fuel only. "
            "stop_cost=0 gives the cheapest possible fuel bill (see cheapest_possible)."
        )
    else:
        lines.append("stop_cost=0: the plan is the cheapest possible fuel bill, whatever the number of stops.")
    lines += [
        "Prices come from the provided file. Stations that share an ID are merged and their prices averaged.",
        "The file has no coordinates, so each station is placed at the centre of its town (US Census data). "
        "Distances from the road are therefore approximate.",
        f"A station is used only if it is within {req.corridor_miles:g} miles of the route.",
        "Route, distance and driving time come from the public OSRM server (OpenStreetMap data, car profile).",
    ]
    return lines
