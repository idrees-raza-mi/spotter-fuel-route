"""Cheapest way to buy fuel along a fixed route ("fixed-route gas station problem").

Input: stations along the route (mile marker + price), trip length, range, mpg.
Output: where to stop and how many gallons to buy at each stop.

The rule at each station (classic greedy, proven optimal; see tests/test_optimizer.py
where it is checked against a brute-force search on thousands of random cases):

* If a cheaper station is reachable on one tank, buy only enough to reach the
  first such station.
* Otherwise, if the destination is reachable on one tank, buy only enough to finish.
* Otherwise fill the tank (everything reachable is more expensive than here).

Two ways to start the trip:

* default ("pay for the whole trip"): the truck leaves with just enough fuel to
  reach its first stop, and that fuel is valued at the first stop's price. Then
  the trip pays for every gallon it burns (miles / mpg). The best first stop is
  the cheapest station within the first tank (proof in `plan_fuel`).
* start_full: the truck leaves with a full tank that is already paid for; only
  the fuel bought on the way is counted.

Stop cost: the pure cheapest plan sometimes stops to buy 1 gallon to save a few
cents. `optimise(..., stop_cost=10)` first chooses WHICH stations to use with a
dynamic program that minimises  fuel cost + stop_cost x stops  (`choose_stops`),
then `plan_fuel` decides exactly how much to buy at those stations.
stop_cost=0 gives the exact cheapest plan.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

EPS = 1e-9


@dataclass(frozen=True, slots=True)
class Purchase:
    station: int  # index into the input lists
    mile: float
    price: float
    gallons: float
    cost: float


@dataclass(frozen=True, slots=True)
class FuelPlan:
    purchases: list[Purchase]
    starting_gallons: float  # fuel in the tank when the truck leaves
    starting_price: float | None  # price used to value that fuel (None = already paid, not counted)
    starting_station: int | None  # station whose price values the starting fuel
    total_gallons: float  # gallons the trip pays for
    total_cost: float

    @property
    def starting_cost(self) -> float:
        return self.starting_gallons * self.starting_price if self.starting_price is not None else 0.0


class NoFuelPlan(Exception):
    """The trip cannot be fuelled with the given stations."""

    code = "no_fuel_plan"

    def __init__(self, message: str, **details: float):
        super().__init__(message)
        self.message = message
        self.details = details


class RangeGapError(NoFuelPlan):
    code = "range_gap"


class NoStationsError(NoFuelPlan):
    code = "no_stations_on_route"


def next_cheaper(prices: Sequence[float]) -> list[int | None]:
    """For each station, the index of the first later station with a strictly lower price.

    One pass with a stack ("next smaller element"), O(n).
    """
    result: list[int | None] = [None] * len(prices)
    stack: list[int] = []
    for i, price in enumerate(prices):
        while stack and prices[stack[-1]] > price:
            result[stack.pop()] = i
        stack.append(i)
    return result


def check_gaps(miles: Sequence[float], trip_miles: float, range_miles: float) -> None:
    """Raise RangeGapError if two fuel points (or start/finish) are more than one tank apart."""
    points = [0.0, *miles, trip_miles]
    for a, b in zip(points, points[1:]):
        if b - a > range_miles + EPS:
            where_from = "the start" if a == 0.0 else f"the station at mile {a:.1f}"
            where_to = "the finish" if b == trip_miles else f"the next station at mile {b:.1f}"
            raise RangeGapError(
                f"No fuel station for {b - a:.1f} miles, from {where_from} to {where_to}; "
                f"the vehicle range is {range_miles:g} miles.",
                gap_start_mile=round(a, 1),
                gap_end_mile=round(b, 1),
                gap_miles=round(b - a, 1),
                range_miles=range_miles,
            )


def plan_fuel(
    miles: Sequence[float],
    prices: Sequence[float],
    trip_miles: float,
    range_miles: float = 500.0,
    mpg: float = 10.0,
    start_full: bool = False,
) -> FuelPlan:
    """Minimum-cost fuel plan. `miles` must be sorted ascending and within [0, trip_miles]."""
    if len(miles) != len(prices):
        raise ValueError("miles and prices must have the same length")
    if any(b < a for a, b in zip(miles, miles[1:])):
        raise ValueError("miles must be sorted")
    capacity = range_miles / mpg
    check_gaps(miles, trip_miles, range_miles)

    if start_full:
        purchases = _greedy(miles, prices, trip_miles, range_miles, mpg, first=0, pos=0.0, fuel=capacity)
        bought = sum(p.gallons for p in purchases)
        return FuelPlan(
            purchases=purchases,
            starting_gallons=capacity,
            starting_price=None,
            starting_station=None,
            total_gallons=bought,
            total_cost=sum(p.cost for p in purchases),
        )

    if not miles:
        raise NoStationsError(
            "No fuel station was found near this route, so the fuel cost cannot be priced. "
            "Try a wider corridor_miles, or start_full=true for a short trip."
        )
    # Best first stop = cheapest station within the first tank.
    # Why: the fuel used before the first stop is valued at that stop's price, and the
    # truck arrives there empty. Any plan whose first stop is another station pays at least
    # this price for the same miles (an exchange argument), so we lose nothing.
    # Ties: take the farthest one (fewer stops, same cost).
    reachable = [i for i, m in enumerate(miles) if m <= range_miles + EPS]
    first = min(reachable, key=lambda i: (prices[i], -miles[i]))
    starting_gallons = miles[first] / mpg
    purchases = _greedy(miles, prices, trip_miles, range_miles, mpg, first=first, pos=miles[first], fuel=0.0)
    starting_cost = starting_gallons * prices[first]
    return FuelPlan(
        purchases=purchases,
        starting_gallons=starting_gallons,
        starting_price=prices[first],
        starting_station=first,
        total_gallons=starting_gallons + sum(p.gallons for p in purchases),
        total_cost=starting_cost + sum(p.cost for p in purchases),
    )


def _greedy(
    miles: Sequence[float],
    prices: Sequence[float],
    trip_miles: float,
    range_miles: float,
    mpg: float,
    *,
    first: int,
    pos: float,
    fuel: float,
) -> list[Purchase]:
    capacity = range_miles / mpg
    cheaper = next_cheaper(prices)
    purchases: list[Purchase] = []
    for i in range(first, len(miles)):
        fuel -= (miles[i] - pos) / mpg
        pos = miles[i]
        if fuel < -1e-6:  # cannot happen after check_gaps; kept as a safety net
            raise RangeGapError("Ran out of fuel before a station.", mile=round(pos, 1))
        fuel = max(fuel, 0.0)

        j = cheaper[i]
        if j is not None and miles[j] - pos <= range_miles + EPS:
            target = (miles[j] - pos) / mpg  # just enough to reach the cheaper station
        elif trip_miles - pos <= range_miles + EPS:
            target = (trip_miles - pos) / mpg  # just enough to finish
        else:
            target = capacity  # nothing cheaper in reach: fill up
        target = min(target, capacity)
        buy = target - fuel
        if buy > EPS:
            purchases.append(Purchase(i, pos, prices[i], buy, buy * prices[i]))
            fuel = target
    return purchases


def choose_stops(
    miles: Sequence[float],
    prices: Sequence[float],
    trip_miles: float,
    range_miles: float = 500.0,
    mpg: float = 10.0,
    start_full: bool = False,
    stop_cost: float = 0.0,
    levels: int = 1000,
) -> list[int]:
    """Choose WHICH stations to stop at, minimising  fuel cost + stop_cost x number of stops.

    Why: the pure cheapest plan sometimes stops to buy 1 gallon to save 5 cents. A
    small cost per stop (driver time) removes those stops. `plan_fuel` then decides
    exactly how much to buy at the chosen stations.

    Dynamic programming over (station, fuel in tank). Fuel is counted in steps of
    range/levels miles (0.5 mile for a 500-mile range); for each station and each
    fuel level we keep the cheapest cost, then walk back to read the stops.
    """
    n = len(miles)
    if n == 0:
        return []
    step = range_miles / levels  # miles of driving per fuel step
    cap = levels
    pos = np.rint(np.asarray(miles, dtype=float) / step).astype(np.int64)
    finish = int(round(trip_miles / step))
    step_price = np.asarray(prices, dtype=float) * step / mpg  # dollars per fuel step
    level = np.arange(cap + 1)

    choice = np.zeros((n, cap + 1), dtype=np.int8)  # 0 drive past, 1 stop, 2 first stop (default mode)
    source = np.zeros((n, cap + 1), dtype=np.int16)  # fuel level on arrival, when we stop
    after = np.full(cap + 1, np.inf)  # cheapest cost to LEAVE the current station with each fuel level

    for i in range(n):
        arrive = np.full(cap + 1, np.inf)
        if i == 0:
            if start_full:
                arrive[max(cap - int(pos[0]), 0)] = 0.0
        else:
            hop = min(int(pos[i] - pos[i - 1]), cap)
            arrive[: cap + 1 - hop] = after[hop:]

        # Stop here and fill from level f up to level g:  min over f <= g of arrive[f] + (g - f) * price.
        level_cost = level * step_price[i]
        shifted = arrive - level_cost
        best = np.minimum.accumulate(shifted)
        source[i] = np.maximum.accumulate(np.where(shifted == best, level, 0))
        stop = best + level_cost + stop_cost
        choice[i] = stop < arrive
        after = np.minimum(arrive, stop)

        if not start_full and miles[i] <= range_miles + EPS:
            # This station as the FIRST stop: arrive empty, the fuel used so far is valued at this price.
            first = pos[i] * step_price[i] + stop_cost + level_cost
            choice[i][first < after] = 2
            after = np.minimum(after, first)

    need = min(max(finish - int(pos[-1]), 0), cap)
    g = need + int(np.argmin(after[need:]))
    if not np.isfinite(after[g]):
        raise RangeGapError("No feasible fuel plan.")

    stops: list[int] = []
    for i in range(n - 1, -1, -1):
        c = int(choice[i, g])
        if c == 2:
            stops.append(i)
            break
        if c == 1:
            stops.append(i)
            g = int(source[i, g])
        if i > 0:
            g += min(int(pos[i] - pos[i - 1]), cap)
    return stops[::-1]


def cheapest_per_position(miles: Sequence[float], prices: Sequence[float]) -> list[int]:
    """Stations of one town share the same point, so the same mile marker.
    Only the cheapest of them can ever be useful (exact, not a heuristic)."""
    best: dict[float, int] = {}
    for i, (mile, price) in enumerate(zip(miles, prices)):
        key = round(mile, 6)
        if key not in best or price < prices[best[key]]:
            best[key] = i
    return sorted(best.values(), key=lambda i: (miles[i], i))


def optimise(
    miles: Sequence[float],
    prices: Sequence[float],
    trip_miles: float,
    range_miles: float = 500.0,
    mpg: float = 10.0,
    start_full: bool = False,
    stop_cost: float = 0.0,
) -> FuelPlan:
    """Main entry point. Station indices in the result refer to the input lists."""
    keep = cheapest_per_position(miles, prices)
    if stop_cost > 0 and keep:
        sub_miles = [miles[i] for i in keep]
        sub_prices = [prices[i] for i in keep]
        check_gaps(sub_miles, trip_miles, range_miles)
        chosen = choose_stops(sub_miles, sub_prices, trip_miles, range_miles, mpg, start_full, stop_cost)
        keep_chosen = [keep[i] for i in chosen]
        try:
            return _plan_on(keep_chosen, miles, prices, trip_miles, range_miles, mpg, start_full)
        except NoFuelPlan:
            pass  # rounding edge case in the DP: fall back to the exact cheapest plan
    return _plan_on(keep, miles, prices, trip_miles, range_miles, mpg, start_full)


def _plan_on(subset, miles, prices, trip_miles, range_miles, mpg, start_full) -> FuelPlan:
    plan = plan_fuel(
        [miles[i] for i in subset],
        [prices[i] for i in subset],
        trip_miles,
        range_miles=range_miles,
        mpg=mpg,
        start_full=start_full,
    )
    return replace(
        plan,
        purchases=[replace(p, station=subset[p.station]) for p in plan.purchases],
        starting_station=None if plan.starting_station is None else subset[plan.starting_station],
    )
