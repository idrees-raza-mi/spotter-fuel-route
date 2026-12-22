# Fuel route API (Django)

Give a start and a finish in the USA. The API returns the driving route, the
**cheapest places to fuel up** (500-mile range, 10 miles per gallon), the
**total fuel cost**, and a link to a map. Prices come from the provided file.

- One call to the free routing API (OSRM) per new route. Repeats and the map page: **zero** calls.
- Our own work for a coast-to-coast trip takes **~70 ms** (measured, see below).
- The fuel plan is checked against a **brute-force solver** on thousands of random trips.

![Planner page: New York to Los Angeles, 6 fuel stops, $862.15](docs/map-ny-la.png)

## Run it (3 commands)

```bash
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py runserver
```

Open <http://127.0.0.1:8000/> (the planner page, see below) or call the API:

```bash
curl "http://127.0.0.1:8000/api/route/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA"
```

Tests: `pip install -r requirements-dev.txt && pytest` (132 tests, no network needed).
Postman: import `postman/spotter-fuel-route.postman_collection.json`: 8 trips and 7 errors. Each request
checks its own status code (and error code), and each answer is drawn on a map in the **Visualize** tab.

## API

`GET /api/route/` (or `POST` with the same fields as JSON)

| Parameter | Default | Meaning |
|---|---|---|
| `start`, `finish` | required | `City, ST` (e.g. `Chicago, IL`), `lat,lon` (e.g. `41.88,-87.63`), or free text |
| `corridor_miles` | 10 | a station counts if it is this close to the route |
| `range_miles` | 500 | vehicle range on a full tank |
| `mpg` | 10 | miles per gallon |
| `start_full` | false | `true`: the truck starts with a full tank that is already paid for |
| `stop_cost` | 10 | dollars added per stop when choosing stops (driver time). `0` = cheapest fuel only |
| `geometry` | simplified | `none` leaves the route line out of the answer |

**Why a stop cost?** The cheapest fuel bill for New York to Los Angeles needs 16 stops, some just to buy
1 gallon and save a few cents. Every stop also costs the driver time. So by default each stop
"costs" $10 when the stops are chosen: the plan then has 6 stops and the fuel costs $9.92 more ($862.15
instead of $852.23). `total_fuel_cost` is always fuel money only; the $10 is never added to it. Send
`stop_cost=0` for the pure cheapest plan. Every answer also shows that plan in `cheapest_possible`.

Other pages: `GET /api/health/`, and `GET /map/?start=...&finish=...` (the planner page with a trip filled in).

Errors are always JSON, never a stack trace:
`{"error": {"code": "range_gap", "message": "No fuel station for 612.3 miles, from ...", "details": {...}}}`

| Status | When (error `code`) |
|---|---|
| 400 | missing, blank or too-long input (`invalid_input`), broken JSON body (`parse_error`), place not found (`location_not_found`), point outside the USA (`outside_usa`), start = finish (`same_location`) |
| 405 | any method other than GET or POST (`method_not_allowed`) |
| 422 | no drivable route, a gap between stations longer than the range (`range_gap`), no station near the route (`no_stations_on_route`) |
| 502 / 504 | the routing or place-lookup service is down, busy, or too slow (timeout) |
| 503 | a data file (stations, towns, USA outline) is missing or broken (`data_unavailable`); the message says which `build_*` command rebuilds it |

Checked with curl on a local server (22 Dec 2026, route already cached):

| Request | Status | Error code |
|---|---|---|
| `GET ?start=New York, NY&finish=Los Angeles, CA` | 200 | (6 stops, $862.15) |
| `POST {"start": "Chicago, IL", "finish": "Denver, CO"}` | 200 | (2 stops, $287.46) |
| `GET ?start=Chicago, IL` (no finish) | 400 | `invalid_input` |
| `GET ?start=Toronto, ON&finish=Chicago, IL` | 400 | `outside_usa` |
| `GET ?start=Chicago, IL&finish=Chicago, IL` | 400 | `same_location` |
| `PUT` with a JSON body | 405 | `method_not_allowed` |
| `POST` with a cut-off JSON body | 400 | `parse_error` |
| `GET` New York to Los Angeles with `range_miles=100` | 422 | `range_gap` |

The same request three times gives the same answer (Dallas to Houston: $65.66, 1 stop, 0 outside calls).

## The planner page

One page at `/` (and `/map/`). The first screen says what it does and what to do first: type a start and
a finish, or click an example trip.

- **Form checks before sending:** both places are needed, at most 200 characters, start and finish must
  differ, trip options in range. Messages show under the field.
- **States:** an empty state before the first trip, a loading state (the page never freezes, a request
  stops after 60 s), the result, and an error card with a clear title and a "Try again" or "Edit the trip"
  button. Errors from the API (for example a place outside the USA) also show under the right field.
- **Result:** total fuel cost, distance, drive time, number of stops, the cheapest-possible note, and the
  stops in order (city, price, gallons, cost), with numbered pins on the map. Copy link and raw JSON.
- **Refresh and back button work:** each trip gets its own URL (`/map/?start=...&finish=...`). On first
  load the server plans that trip and puts the answer in the page, so a refresh costs no extra API call.
- **Light and dark theme, and phones:** at 390 px wide the map sits between the form and the stops, and
  nothing scrolls sideways.

| Dark theme | Phone (390 px) | Error on a phone |
|---|---|---|
| ![Dark theme](docs/planner-dark.png) | ![Phone](docs/planner-phone.png) | ![Error](docs/planner-phone-error.png) |

The empty start screen: [docs/planner-empty.png](docs/planner-empty.png).

### Example answer (real run, Dallas, TX to Houston, TX; route line shortened)

```json
{
  "start": {"query": "Dallas, TX", "label": "Dallas, TX", "lat": 32.79333, "lon": -96.76651, "source": "census_gazetteer"},
  "finish": {"query": "Houston, TX", "label": "Houston, TX", "lat": 29.78574, "lon": -95.38881, "source": "census_gazetteer"},
  "distance_miles": 238.3,
  "duration": {"seconds": 15304, "text": "4 h 15 min"},
  "total_fuel_cost": 65.66,
  "currency": "USD",
  "total_gallons": 23.83,
  "number_of_stops": 1,
  "fuel_stops": [
    {
      "order": 1, "station_id": 63669, "name": "One9 #1248", "address": "I-45, EXIT 271",
      "city": "Wilmer", "state": "TX", "lat": 32.59743, "lon": -96.6809,
      "distance_from_route_miles": 0.09, "mile_marker": 15.9, "price_per_gallon": 2.756,
      "gallons": 22.24, "cost": 61.28,
      "tank_on_arrival_gallons": 0.0, "tank_after_fill_gallons": 22.24, "fills_tank": false
    }
  ],
  "starting_fuel": {"gallons": 1.59, "miles_covered": 15.9, "price_per_gallon": 2.756, "cost": 4.38, "valued_at_station_id": 63669,
                    "explanation": "Fuel used from the start to the first stop, valued at that stop's price."},
  "cheapest_possible": {"total_fuel_cost": 65.66, "number_of_stops": 1, "note": "stop_cost=0: ..."},
  "map_url": "http://127.0.0.1:8000/map/?start=Dallas%2C+TX&finish=Houston%2C+TX",
  "external_api_calls": {"total": 1, "osrm_route": 1, "nominatim_geocode": 0},
  "route_cache": "miss",
  "timings_ms": {"resolve_locations": 0.2, "routing": 1444.4, "stations_near_route": 3.1, "fuel_optimizer": 3.6, "build_response": 0.1, "total": 1451.5},
  "stations_near_route": 37,
  "parameters": {"corridor_miles": 10.0, "range_miles": 500.0, "mpg": 10.0, "tank_gallons": 50.0, "start_full": false, "stop_cost": 10.0},
  "assumptions": ["Vehicle range 500 miles at 10 miles per gallon (tank = 50 gallons).", "..."],
  "route_geometry": {"type": "LineString", "coordinates": [[-96.76642, 32.79325], [-96.76769, 32.79169], "..."]}
}
```

`total_fuel_cost` = `starting_fuel.cost` + the cost of every stop (4.38 + 61.28 = 65.66), and
`total_gallons` = miles / mpg (238.3 / 10).

## Real numbers (live OSRM, this laptop, 21 Dec 2026)

| Trip | Miles | Stops | Fuel cost | Cheapest possible (`stop_cost=0`) | External calls | Response time |
|---|---|---|---|---|---|---|
| New York, NY to Los Angeles, CA | 2,810.5 | 6 | $862.15 | $852.23 with 16 stops | 1, then 0 | 2.43 s cold, **0.08 s** cached |
| Chicago, IL to Denver, CO | 1,002.7 | 2 | $287.46 | same | 1 | 1.84 s cold |
| Dallas, TX to Houston, TX | 238.3 | 1 | $65.66 | same | 1 | 1.47 s cold |
| Dallas to Houston, `start_full=true` | 238.3 | 0 | $0.00 | same | 0 (cached) | 0.03 s |

On a cold request almost all the time is the OSRM call (1.4 to 2.4 s). Our own work for New York to Los
Angeles (35,389 route points, 459 stations near the route): route shape ~130 ms once (then cached),
station search ~20-40 ms, optimiser ~15-30 ms, total ~70 ms on a cached route.

## How it works

1. **Read the inputs.** `City, ST` is looked up in a US Census town list stored in `data/us_places.csv`
   (no API call). `lat,lon` is used as given. Free text costs one Nominatim call (cached for 30 days).
   A point outside the USA outline (Census, 50 states + DC) is rejected with 400.
2. **Get the route.** One OSRM call (`overview=full`, GeoJSON) with a timeout. The result is cached
   by the rounded start/finish points (file cache, 7 days).
3. **Shrink the route shape.** Douglas-Peucker (vectorised numpy): 35,389 points become 3,310 for the
   station search (error < 0.02 mile) and 1,350 for the answer and the map.
4. **Find stations near the route.** Bounding box first, then the exact distance from each station to
   each route segment, piece by piece, all in numpy. Each station gets its distance from the road and
   its mile marker (distance along the route).
5. **Plan the fuel** (`fuel/optimizer.py`):
   - Stations in the same town share a point; only the cheapest of them is kept (exact).
   - `stop_cost = 0`: the classic greedy for the fixed-route gas station problem. At each station:
     if a cheaper station is reachable on this tank, buy just enough to get there; else if the finish is
     reachable, buy just enough to finish; else fill up. This gives the exact minimum cost.
   - `stop_cost > 0` (default $10): a dynamic program over (station, fuel in tank, in 0.5-mile steps)
     chooses which stations to use, minimising fuel cost + $10 per stop; then the greedy above decides
     the exact gallons at those stations. Why: the pure cheapest plan for New York to Los Angeles has 16
     stops, some to buy 1 gallon and save a few cents. With $10 per stop it has 6 stops and costs 1.2%
     more. The answer shows both (`cheapest_possible`).
6. **Answer** with the stops, costs, the simplified route as GeoJSON, a `map_url`, the number of
   external calls and the timings. The map page (Leaflet + OpenStreetMap tiles) uses the cached route.

## Design choices and why

- **Station coordinates are computed once, offline.** The price file has no coordinates, only towns
  ("I-44, EXIT 283 & US-69", "Big Cabin, OK"). `python manage.py build_stations` matches each town to the
  US Census Gazetteer (public domain), with name clean-up (St./Saint, Ft./Fort, Mc Alpin/McAlpin, accents,
  suffixes like "city" or "CDP"). Result, from 8,151 rows:
  - 620 rows are in Canada (AB, BC, MB, NB, NS, ON, QC, SK, YT): dropped, the route is US only.
  - 7,531 US rows, 6,626 unique station IDs. 568 IDs appear more than once with the same address and
    rack but different prices; the file has no date, so we **average** the prices and keep the most common
    name spelling.
  - 3,813 towns: 3,588 matched to a Census place and 94 to a Census county subdivision (townships);
    4 of these through a hand-checked alias (e.g. "Etters, PA" is the post office of Goldsboro borough).
    130 more by a one-time OpenStreetMap Nominatim lookup (1 request/second, cached in
    `data/nominatim_towns.json`). 1 town not found ("Saint Johns, FL").
  - **6,624 of 6,626 stations have coordinates; 2 are dropped.** Every station is inside the USA outline
    (tested). Report: `data/stations_report.json`.
  - Known approximation: a station sits at its town's centre, not at the exit. That is why the default
    corridor is 10 miles.
- **No database.** The station table is small (6,624 rows), read-only, and needed as numpy arrays for the
  geometry. It is loaded from CSV into memory once at start-up (~0.4 s with the town list). A database would add work per
  request for no gain here. In production I would keep stations in Postgres/PostGIS (prices change daily)
  and still cache the arrays in memory.
- **One routing call.** OSRM gives the route, the road distance and the time in one call. The route is
  cached, so the map page and repeated requests cost nothing. No retries, so a request never makes more
  than one routing call.
- **Django REST Framework, lightly.** One serializer validates the input; one exception handler gives
  every error the same JSON shape. JSON renderer only.
- **Numpy instead of Python loops** for the station search and the line simplification; no heavy GIS
  packages to install.

## Assumptions

- 500-mile range, 10 mpg, so a 50-gallon tank (all three can be changed per request).
- Default: the trip pays for all the fuel it burns (miles / 10 gallons). The truck leaves with just enough
  fuel to reach its first stop; that fuel is valued at the first stop's price. It arrives empty.
  With `start_full=true` the starting full tank is already paid for, and only fuel bought on the way counts.
- Price = the file's retail price. One price per station (average of its listings).
- A station is usable if its town centre is within `corridor_miles` of the route.
- Driving time is OSRM's car profile; a truck is slower.

## Limits

- Stations are at town centres (the file has no coordinates). Distances from the road are approximate,
  and a station in a big city may look farther from the highway than it is.
- The public OSRM demo server is free but has no uptime promise and is rate limited. For production:
  own OSRM/Valhalla server or a paid API.
- California has only 16 stations in the file, so trips there rely on stations in neighbouring states.
- The detour to a station (off the highway and back) is not added to the trip distance.
- A route that leaves the USA (for example Alaska to the lower 48 through Canada) gets no stations on
  the Canadian part, so it usually ends in a 422 range-gap error.
- The local cache is a file cache for one machine; use Redis when running several servers.

## With more time

- Geocode each station by its interstate exit (OpenStreetMap motorway junctions) instead of the town centre.
- Time windows and driver hours (HOS rules), so fuel stops can also be rest stops.
- Price freshness: load the daily price feed into Postgres, keep history.
- Add the detour distance to each stop's cost.
- Run OSRM ourselves (or add a second provider) for uptime, and add rate limiting on our API.

## Project layout

```
config/            Django settings and URLs
fuel/
  views.py         API view, planner page, input serializer
  errors.py        one JSON error shape for every error
  services.py      one request from start to end (resolve -> route -> stations -> plan -> answer)
  locations.py     "City, ST" / "lat,lon" / free text -> point in the USA
  routing.py       the OSRM call, errors, cache
  geo.py           distances, line simplification, stations near the route, USA outline
  optimizer.py     fuel plan: greedy (exact) + dynamic program with a stop cost
  stations.py      loads the data files once
  places.py        town-name matching (Census Gazetteer)
  data_build.py    offline data preparation (used by the build_* commands)
  management/commands/build_places.py, build_boundary.py, build_stations.py
  templates/fuel/  planner page: app.html, app.css, app.js (vanilla JS + Leaflet, no build step)
data/              fuel price file (copy), stations.csv, us_places.csv, us_boundary.json, reports
postman/           Postman collection (+ the visualizer script; rebuild: python scripts/build_postman.py)
docs/              screenshots
tests/             pytest: optimiser vs brute force, geometry, inputs, API (OSRM mocked), data
```

## Rebuild the data (not needed to run)

```bash
python manage.py build_places      # data/us_places.csv   (downloads the Census Gazetteer once)
python manage.py build_boundary    # data/us_boundary.json (Census cartographic boundary)
python manage.py build_stations    # data/stations.csv; add --nominatim to look up missing towns (1 req/s)
```

Data sources: fuel prices (provided), US Census Gazetteer 2025 and cartographic boundary files (public
domain), OpenStreetMap via OSRM and Nominatim (© OpenStreetMap contributors, ODbL).
