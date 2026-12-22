"""Write postman/spotter-fuel-route.postman_collection.json (run: python scripts/build_postman.py)."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def checks(status, code=None):
    """Request-level test: the expected HTTP status (and error code for errors)."""
    lines = [f'pm.test("status is {status}", () => pm.response.to.have.status({status}));']
    if code:
        expect = f'pm.expect(pm.response.json().error.code).to.eql("{code}")'
        lines.append(f'pm.test("error code is {code}", () => {expect});')
    return [{"listen": "test", "script": {"type": "text/javascript", "exec": lines}}]


def get(name, description, status=200, code=None, **params):
    query = [{"key": k, "value": str(v)} for k, v in params.items()]
    raw = "{{baseUrl}}/api/route/?" + "&".join(f"{q['key']}={q['value']}" for q in query)
    return {
        "name": name,
        "event": checks(status, code),
        "request": {
            "method": "GET",
            "description": description,
            "url": {"raw": raw, "host": ["{{baseUrl}}"], "path": ["api", "route", ""], "query": query},
        },
    }


def post(name, description, body, method="POST", status=200, code=None):
    raw_body = body if isinstance(body, str) else json.dumps(body, indent=2)
    return {
        "name": name,
        "event": checks(status, code),
        "request": {
            "method": method,
            "description": description,
            "header": [{"key": "Content-Type", "value": "application/json"}],
            "body": {"mode": "raw", "raw": raw_body, "options": {"raw": {"language": "json"}}},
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
    get(
        "Error: start outside the USA (400)",
        "Toronto is in Canada.",
        400,
        "outside_usa",
        start="Toronto, ON",
        finish="Chicago, IL",
    ),
    get(
        "Error: coordinates outside the USA (400)",
        "Mexico City.",
        400,
        "outside_usa",
        start="19.4326,-99.1332",
        finish="Dallas, TX",
    ),
    get(
        "Error: missing finish (400)",
        "Validation error, with field details.",
        400,
        "invalid_input",
        start="Chicago, IL",
    ),
    get(
        "Error: range too short for a gap (422)",
        "With a 100-mile range some gaps between stations are too long.",
        422,
        "range_gap",
        start=NY,
        finish=LA,
        range_miles=100,
    ),
    get("Error: same start and finish (400)", "", 400, "same_location", start="Chicago, IL", finish="Chicago, IL"),
    post(
        "Error: wrong method PUT (405)",
        "Only GET and POST are allowed.",
        {"start": "Chicago, IL", "finish": "Denver, CO"},
        method="PUT",
        status=405,
        code="method_not_allowed",
    ),
    post(
        "Error: broken JSON body (400)",
        "The body is cut off, so it is not valid JSON.",
        '{"start": "Chicago',
        status=400,
        code="parse_error",
    ),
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
