"""Write postman/spotter-fuel-route.postman_collection.json (run: python scripts/build_postman.py)."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def get(name, description, **params):
    query = [{"key": k, "value": str(v)} for k, v in params.items()]
    raw = "{{baseUrl}}/api/route/?" + "&".join(f"{q['key']}={q['value']}" for q in query)
    return {
        "name": name,
        "request": {
            "method": "GET",
            "description": description,
            "url": {"raw": raw, "host": ["{{baseUrl}}"], "path": ["api", "route", ""], "query": query},
        },
    }


def post(name, description, body):
    return {
        "name": name,
        "request": {
            "method": "POST",
            "description": description,
            "header": [{"key": "Content-Type", "value": "application/json"}],
            "body": {"mode": "raw", "raw": json.dumps(body, indent=2), "options": {"raw": {"language": "json"}}},
            "url": {"raw": "{{baseUrl}}/api/route/", "host": ["{{baseUrl}}"], "path": ["api", "route", ""]},
        },
    }


NY, LA = "New York, NY", "Los Angeles, CA"
trips = [
    get(
        "1. Long trip: New York -> Los Angeles",
        "Cold: one OSRM call. Open the Visualize tab for the map.",
        start=NY,
        finish=LA,
    ),
    get(
        "2. Same trip again (cached: 0 external calls)",
        "Same inputs: the route comes from the cache.",
        start=NY,
        finish=LA,
    ),
    get(
        "3. Cheapest possible (stop_cost=0)",
        "Pure minimum fuel bill; may stop for a few gallons to save cents.",
        start=NY,
        finish=LA,
        stop_cost=0,
    ),
    get("4. Chicago -> Denver", "About 1,000 miles.", start="Chicago, IL", finish="Denver, CO"),
    get(
        "5. Short trip: Dallas -> Houston",
        "Under 500 miles: one stop at the cheapest station on the way.",
        start="Dallas, TX",
        finish="Houston, TX",
    ),
    get(
        "6. Short trip with a full tank: no stop needed",
        "start_full=true: the starting tank is already paid.",
        start="Dallas, TX",
        finish="Houston, TX",
        start_full="true",
    ),
    get(
        "7. Coordinates as input",
        "lat,lon works too (no geocoding call).",
        start="41.8781,-87.6298",
        finish="39.7392,-104.9903",
    ),
    post(
        "8. POST with a JSON body",
        "Same API with POST.",
        {"start": "Chicago, IL", "finish": "Denver, CO", "corridor_miles": 15, "geometry": "none"},
    ),
]
errors = [
    get("Error: start outside the USA (400)", "Toronto is in Canada.", start="Toronto, ON", finish="Chicago, IL"),
    get("Error: coordinates outside the USA (400)", "Mexico City.", start="19.4326,-99.1332", finish="Dallas, TX"),
    get("Error: missing finish (400)", "Validation error with field details.", start="Chicago, IL"),
    get(
        "Error: range too short for a gap (422)",
        "With a 100-mile range some gaps between stations are too long.",
        start=NY,
        finish=LA,
        range_miles=100,
    ),
    get("Error: same start and finish (400)", "", start="Chicago, IL", finish="Chicago, IL"),
]
collection = {
    "info": {
        "name": "Spotter fuel route API",
        "description": "Cheapest fuel stops along a US route. Start the server, then run the requests. "
        "Set baseUrl if you do not use http://127.0.0.1:8000.",
        "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
    },
    "variable": [{"key": "baseUrl", "value": "http://127.0.0.1:8000"}],
    "event": [
        {
            "listen": "test",
            "script": {
                "type": "text/javascript",
                "exec": (ROOT / "postman" / "visualizer.js").read_text().splitlines(),
            },
        }
    ],
    "item": [
        {"name": "Trips", "item": trips},
        {"name": "Errors", "item": errors},
        {
            "name": "Health",
            "request": {
                "method": "GET",
                "url": {"raw": "{{baseUrl}}/api/health/", "host": ["{{baseUrl}}"], "path": ["api", "health", ""]},
            },
        },
    ],
}
out = ROOT / "postman" / "spotter-fuel-route.postman_collection.json"
out.write_text(json.dumps(collection, indent=2) + "\n", encoding="utf-8")
print(f"Wrote {out}")
