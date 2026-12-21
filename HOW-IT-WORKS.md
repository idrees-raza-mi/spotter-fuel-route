# How it works (simple English)

This file is for you, to explain the project in an interview or in the Loom video.
Short sentences. Every special word has a one-line meaning.

## The job in one sentence

The user gives a start and a finish in the USA. We find the road route, we find fuel
stations close to that road, and we choose where to buy fuel so the trip is cheap.

## The words

- **Route**: the line of the road trip, a list of points (latitude, longitude).
- **OSRM**: a free routing service on the internet. We ask it for the route. One call.
- **Cache**: a memory of old answers. If we already asked for the same route, we use the memory. No new call.
- **Corridor**: the band around the road. Default: 10 miles on each side.
- **Mile marker**: how far along the route a station is (mile 0 = start).
- **Range**: how far the truck can drive on a full tank: 500 miles.
- **mpg**: miles per gallon: 10. So the tank holds 500 / 10 = 50 gallons.
- **Greedy algorithm**: makes the best simple choice at each step, and never goes back.
- **Dynamic programming (DP)**: solve many small questions ("what is the cheapest way to be at station 5
  with 20 gallons?"), save the answers in a table, then build the full answer from the table.
- **Brute force**: try every possibility. Slow, but surely correct. We use it only in tests, to check the fast code.
- **Gazetteer**: a list of town names with their coordinates. Ours is from the US Census (free, public domain).
- **numpy**: a Python library that does math on whole arrays at once. Much faster than a Python loop.

## The steps of one request

1. **Read start and finish** (`fuel/locations.py`).
   - "Chicago, IL": we look in our town list (`data/us_places.csv`). No internet call.
   - "41.88,-87.63": we use the numbers directly.
   - Other text: one call to Nominatim (OpenStreetMap search). We remember the answer for 30 days.
   - If the point is not in the USA: error 400. We check with the USA outline (`data/us_boundary.json`).
2. **Get the route** (`fuel/routing.py`). One call to OSRM. We save the route in the cache.
   If OSRM is slow (timeout) we answer 504. If it is down we answer 502. No stack trace.
3. **Make the route lighter** (`fuel/geo.py`, `simplify`). New York to Los Angeles has 35,389 points.
   We remove points that are on an almost straight line (Douglas-Peucker method).
   We keep 3,310 points for the math and 1,350 points for the map.
4. **Find stations near the road** (`fuel/geo.py`, `stations_near_route`).
   - First a quick box test: drop stations far outside the route's box.
   - Then, piece by piece along the route, numpy computes the distance from each station to each
     small road segment. We keep the closest segment.
   - Result for each station: distance from the road, and mile marker.
5. **Choose the fuel stops** (`fuel/optimizer.py`).
   - Stations in the same town have the same point. We keep only the cheapest one of them.
   - The greedy rule at each station:
     - Is there a cheaper station I can reach with one tank? Buy only enough fuel to reach it.
     - If not, can I reach the finish? Buy only enough to finish.
     - If not, fill the tank (everything I can reach is more expensive).
   - This rule gives the cheapest possible fuel bill. Tests prove it against brute force.
   - Problem: the cheapest plan can stop 16 times, sometimes to buy 1 gallon to save 5 cents.
     A real driver loses 15 to 20 minutes for each stop.
   - So by default each stop "costs" $10 when we choose stops (`stop_cost`). A DP picks the stations
     with the lowest fuel cost + $10 per stop. Then the greedy rule computes the exact gallons.
   - New York to Los Angeles: 6 stops, $862.15. Cheapest possible: 16 stops, $852.23. We show both.
6. **Answer** (`fuel/services.py`, `fuel/views.py`): stops, gallons, costs, total, the route line,
   `map_url`, the number of external calls, and the time of each step.
7. **Map page** (`/map/`): Leaflet map with OpenStreetMap tiles. It reads the route from the cache,
   so it makes zero new calls.

## The money rule (assumptions)

- Default: the trip pays for all the fuel it burns. Miles / 10 = gallons. 2,810 miles = 281 gallons.
- The truck leaves with just enough fuel to reach the first stop. We charge that fuel at the price of
  the first stop. The truck arrives at the finish with an empty tank.
- Option `start_full=true`: the truck starts with a full tank that is already paid. We count only the
  fuel bought on the way. A short trip then needs no stop and costs $0.

## The data work (done once, before the app runs)

- The price file has 8,151 rows but **no coordinates**. It has the town and state.
- 620 rows are in Canada. We drop them (the trip is USA only).
- Some station IDs are in the file 2 to 6 times with different prices (568 IDs). There is no date, so we
  take the **average price**.
- We find each town in the Census list: 3,588 towns as a "place", 94 as a "county subdivision"
  (township). 130 small towns were found with OpenStreetMap (one time, 1 request per second, saved to a file).
- Result: 6,624 of 6,626 stations have coordinates. 2 are dropped ("Saint Johns, FL" not found).
- Limit: a station sits at the centre of its town, not at the exact highway exit.

## Numbers to remember

| | |
|---|---|
| New York to Los Angeles | 2,810 miles, 6 stops, $862.15 |
| First request (cold) | 2.4 s (OSRM takes ~2.2 s of it), 1 external call |
| Same request again | 0.08 s, 0 external calls |
| Our own work, coast to coast | ~70 ms |
| Tests | 113, no internet needed |

## The 8 questions an interviewer will probably ask

1. **How many calls do you make to the map/routing API?**
   One per new route. The route is cached by start and finish, so the same request again, and the
   map page, make zero calls. "City, ST" and "lat,lon" need no geocoding call. Free text needs one
   Nominatim call, and it is cached too. The answer shows the count in `external_api_calls`.

2. **The file has no coordinates. How do you know where the stations are?**
   Offline, once, I matched each station's town to the US Census town list. 6,624 of 6,626 stations
   got coordinates. The app never geocodes stations during a request. The station is at the town
   centre, so the distance to the road is approximate. That is why the corridor is 10 miles.

3. **How do you know your fuel plan is really the cheapest?**
   The greedy rule is a known, proven algorithm for this problem. I also wrote a brute-force solver in
   the tests. It tries every whole-gallon purchase at every station. On thousands of random small trips,
   my result is equal to the brute force. Same test for the version with a stop cost.

4. **Why is your default not the cheapest plan?**
   The cheapest plan for New York to Los Angeles has 16 stops, some for 1 gallon. Each stop costs a
   driver 15 to 20 minutes. With $10 per stop we get 6 stops for $9.92 more (1.2%). The answer also
   shows the cheapest plan, and `stop_cost=0` returns it.

5. **How is it fast?**
   Station data is loaded into memory once at start-up. The station search and the line simplification
   use numpy on whole arrays, not Python loops. Coast to coast, our own work is about 70 ms. Almost all
   of a cold request is the OSRM call; with the cache it is about 80 ms in total.

6. **Why no database?**
   The station table is small (6,624 rows) and read-only. The math needs it as numpy arrays in memory.
   A database would add work on each request and give nothing here. In production, prices change every
   day, so I would keep them in Postgres (or PostGIS) and still cache them in memory.

7. **What happens when something goes wrong?**
   Every error is JSON with a code and a message, never a stack trace. Bad input or a point outside the
   USA: 400. No route, or a gap between stations longer than 500 miles: 422 (the message says where).
   OSRM down: 502. OSRM too slow: 504. Tests cover each case with OSRM mocked.

8. **What would you improve with more time?**
   Place stations at the real highway exit, not the town centre. Add driver-hours rules so fuel stops
   are also rest stops. Load daily prices into a database. Run our own OSRM server for uptime. Add the
   small detour to each station to its cost.

## Loom plan (5 minutes)

1. (30 s) What it does: start + finish -> route, cheapest stops, total cost, one routing call.
2. (2 min) Postman: request 1 (New York -> Los Angeles, cold: `external_api_calls.total = 1`,
   timings), Visualize tab (map), request 2 (same trip: 0 calls, ~80 ms), request 5 or 6 (short trip),
   one error (Toronto -> 400). Open `map_url` in the browser.
3. (2 min) Code: `services.py` (the 5 steps), `routing.py` (one call + cache), `geo.py`
   (`stations_near_route`), `optimizer.py` (greedy rule + stop cost), `tests/test_optimizer.py`
   (brute-force check).
4. (30 s) Assumptions and limits (town centres, OSRM demo server), what I would do next.
