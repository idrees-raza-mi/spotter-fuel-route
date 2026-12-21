"""The fuel optimizer must give the true minimum cost.

We prove it on many random small trips by comparing with a brute-force search
that tries every whole-gallon purchase at every station. (With whole-number
distances and tank size, the best plan always uses whole gallons, so the brute
force finds the true minimum.)
"""

from __future__ import annotations

import math
import random

import pytest

from fuel.optimizer import (
    NoStationsError,
    RangeGapError,
    cheapest_per_position,
    next_cheaper,
    optimise,
    plan_fuel,
)


def brute_force_cost(miles, prices, trip, range_miles, mpg, start_full, stop_cost=0.0) -> float:
    """Exact minimum of (fuel cost + stop_cost x stops), by dynamic programming over
    (station, whole gallons in tank), trying every possible purchase at every station."""
    capacity = range_miles // mpg

    def cheapest_from(first: int, fuel: int, pos: int, first_stop_paid: bool = False) -> float:
        states = {fuel: 0.0}  # gallons in tank -> cheapest cost so far
        for i in range(first, len(miles)):
            used = (miles[i] - pos) // mpg
            states = {f - used: c for f, c in states.items() if f - used >= 0}
            if not states:
                return math.inf
            after: dict[int, float] = {}
            for f, c in states.items():
                for buy in range(capacity - f + 1):
                    penalty = stop_cost if buy > 0 and not (first_stop_paid and i == first) else 0.0
                    cost = c + buy * prices[i] + penalty
                    if cost < after.get(f + buy, math.inf):
                        after[f + buy] = cost
            states, pos = after, miles[i]
        used = (trip - pos) // mpg
        finals = [c for f, c in states.items() if f - used >= 0]
        return min(finals) if finals else math.inf

    if start_full:
        return cheapest_from(0, capacity, 0)
    best = math.inf
    for j, mile in enumerate(miles):  # try every possible first stop
        if mile <= range_miles:
            starting_fuel_cost = prices[j] * (mile // mpg)
            best = min(best, starting_fuel_cost + stop_cost + cheapest_from(j, 0, mile, first_stop_paid=True))
    return best


def stops_in(plan) -> int:
    stations = {p.station for p in plan.purchases}
    if plan.starting_station is not None:
        stations.add(plan.starting_station)
    return len(stations)


def simulate(plan, trip, range_miles, mpg):
    """Replay the plan and check the tank never goes below empty or above full."""
    capacity = range_miles / mpg
    fuel, pos = plan.starting_gallons, 0.0
    for p in plan.purchases:
        fuel -= (p.mile - pos) / mpg
        assert fuel >= -1e-6, "ran out of fuel"
        fuel += p.gallons
        assert fuel <= capacity + 1e-6, "tank overfilled"
        pos = p.mile
    fuel -= (trip - pos) / mpg
    assert fuel >= -1e-6, "ran out of fuel before the finish"
    return fuel


def random_trip(rng: random.Random, mpg: int):
    range_miles = rng.randint(3, 12) * mpg
    trip = rng.randint(1, 40) * mpg
    n = rng.randint(0, 8)
    miles = sorted(rng.randint(0, trip // mpg) * mpg for _ in range(n))
    price_pool = [2.9, 3.0, 3.1, 3.25, 3.5, 4.0]
    prices = [rng.choice(price_pool) if rng.random() < 0.5 else round(rng.uniform(2.7, 4.5), 3) for _ in miles]
    return miles, prices, trip, range_miles


@pytest.mark.parametrize("start_full", [False, True])
@pytest.mark.parametrize("mpg", [1, 10])
def test_matches_brute_force_on_random_trips(start_full, mpg):
    rng = random.Random(20261221 + mpg + int(start_full))
    feasible = 0
    for _ in range(1500):
        miles, prices, trip, range_miles = random_trip(rng, mpg)
        expected = brute_force_cost(miles, prices, trip, range_miles, mpg, start_full)
        try:
            plan = plan_fuel(miles, prices, trip, range_miles=range_miles, mpg=mpg, start_full=start_full)
        except (RangeGapError, NoStationsError):
            assert expected == math.inf, (miles, prices, trip, range_miles)
            continue
        feasible += 1
        assert plan.total_cost == pytest.approx(expected, abs=1e-6), (miles, prices, trip, range_miles)
        left = simulate(plan, trip, range_miles, mpg)
        if not start_full:
            assert plan.total_gallons == pytest.approx(trip / mpg)
            assert left == pytest.approx(0.0, abs=1e-6)
    assert feasible > 300  # make sure the test really exercised the optimizer


def test_hand_worked_example():
    # Stations: mile 100 $3.00, mile 300 $2.00, mile 600 $4.00. Trip 900 miles, 500-mile range, 10 mpg.
    plan = plan_fuel([100, 300, 600], [3.0, 2.0, 4.0], 900, range_miles=500, mpg=10)
    # First stop = cheapest on the first tank (mile 300). The 30 gallons used to get there cost $2.00 each.
    assert plan.starting_station == 1
    assert plan.starting_gallons == pytest.approx(30)
    # At mile 300 nothing cheaper is in reach and the finish is 600 miles away: fill up (50 gal).
    # At mile 600 the finish is 300 miles away: buy just 10 more gallons (20 are still in the tank).
    assert [(p.mile, round(p.gallons, 6)) for p in plan.purchases] == [(300, 50.0), (600, 10.0)]
    assert plan.total_cost == pytest.approx(30 * 2 + 50 * 2 + 10 * 4)
    assert plan.total_gallons == pytest.approx(90)


def test_buys_just_enough_to_reach_a_cheaper_station():
    # Mile 100 costs $3.00; mile 550 costs $2.00 and is 450 miles later (inside one tank).
    plan = plan_fuel([100, 550], [3.0, 2.0], 1000, range_miles=500, mpg=10)
    # At mile 100 buy only the 45 gallons needed to reach mile 550, then buy the rest there.
    assert [(p.mile, round(p.gallons, 6)) for p in plan.purchases] == [(100, 45.0), (550, 45.0)]
    assert plan.total_cost == pytest.approx(10 * 3.0 + 45 * 3.0 + 45 * 2.0)


def test_cheapest_first_stop_is_used_even_if_others_come_earlier():
    plan = plan_fuel([0, 100, 200], [4.0, 3.0, 2.0], 600, range_miles=500, mpg=10)
    # Cheapest on the first tank is mile 200 ($2): drive there on the starting fuel, fill up, finish.
    assert plan.starting_station == 2
    assert [p.mile for p in plan.purchases] == [200]
    assert plan.total_cost == pytest.approx(60 * 2.0)


def test_start_full_short_trip_needs_no_stop():
    plan = plan_fuel([50, 120], [3.5, 3.1], 300, range_miles=500, mpg=10, start_full=True)
    assert plan.purchases == []
    assert plan.total_cost == 0
    assert plan.total_gallons == 0


def test_default_short_trip_has_one_stop_at_cheapest_station():
    plan = plan_fuel([50, 120], [3.5, 3.1], 300, range_miles=500, mpg=10)
    assert plan.starting_station == 1
    assert [p.mile for p in plan.purchases] == [120]
    assert plan.total_cost == pytest.approx(30 * 3.1)


def test_gap_longer_than_range_is_reported():
    with pytest.raises(RangeGapError) as err:
        plan_fuel([100, 700], [3.0, 3.0], 900, range_miles=500, mpg=10)
    assert err.value.details["gap_start_mile"] == 100
    assert err.value.details["gap_end_mile"] == 700
    assert "600.0 miles" in err.value.message


def test_gap_from_start_is_reported():
    with pytest.raises(RangeGapError) as err:
        plan_fuel([501], [3.0], 900, range_miles=500, mpg=10)
    assert err.value.details["gap_start_mile"] == 0


def test_no_stations_on_default_mode():
    with pytest.raises(NoStationsError):
        plan_fuel([], [], 100, range_miles=500, mpg=10)


def test_tie_on_cheapest_first_stop_takes_the_farthest():
    plan = plan_fuel([10, 400], [3.0, 3.0], 800, range_miles=500, mpg=10)
    assert plan.starting_station == 1


def test_next_cheaper():
    assert next_cheaper([3, 4, 2, 2, 5, 1]) == [2, 2, 5, 5, 5, None]


def test_input_must_be_sorted():
    with pytest.raises(ValueError):
        plan_fuel([200, 100], [3.0, 3.0], 300)


@pytest.mark.parametrize("start_full", [False, True])
@pytest.mark.parametrize("stop_cost", [0.0, 0.4, 3.0, 12.0])
def test_optimise_with_stop_cost_matches_brute_force(start_full, stop_cost):
    """optimise() = DP to choose the stops + exact purchases. It must reach the true
    minimum of  fuel cost + stop_cost x stops."""
    rng = random.Random(7 + int(stop_cost * 10) + int(start_full))
    checked = 0
    for _ in range(700):
        range_miles = rng.choice([10, 20, 25, 40, 50])  # range/1000 divides whole miles: DP is exact
        trip = rng.randint(1, 4 * range_miles)
        n = rng.randint(0, 8)
        miles = sorted(rng.randint(0, trip) for _ in range(n))
        prices = [round(rng.uniform(2.7, 4.5), 2) for _ in miles]
        expected = brute_force_cost(miles, prices, trip, range_miles, 1, start_full, stop_cost)
        try:
            plan = optimise(
                miles, prices, trip, range_miles=range_miles, mpg=1, start_full=start_full, stop_cost=stop_cost
            )
        except (RangeGapError, NoStationsError):
            assert expected == math.inf
            continue
        checked += 1
        assert plan.total_cost + stop_cost * stops_in(plan) == pytest.approx(expected, abs=1e-6), (
            miles,
            prices,
            trip,
            range_miles,
        )
        simulate(plan, trip, range_miles, 1)
    assert checked > 200


def test_stop_cost_removes_tiny_top_ups():
    # Prices fall by 1 cent every 20 miles: the pure cheapest plan stops everywhere.
    miles = list(range(0, 1000, 20))
    prices = [3.50 - 0.01 * k for k in range(len(miles))]
    cheapest = optimise(miles, prices, 1000, stop_cost=0)
    practical = optimise(miles, prices, 1000, stop_cost=10)
    assert len(cheapest.purchases) > 20
    assert len(practical.purchases) <= 3
    assert practical.total_cost >= cheapest.total_cost  # a little more fuel money, far fewer stops


def test_same_town_keeps_only_the_cheapest():
    assert cheapest_per_position([10, 10, 10, 50], [3.2, 3.0, 3.1, 3.5]) == [1, 3]
