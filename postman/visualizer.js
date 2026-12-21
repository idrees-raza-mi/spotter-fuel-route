// Collection-level test script: checks + a map inside Postman's "Visualize" tab.
// (Kept in its own file for reading; build_postman.py copies it into the collection.)
const isJson = (pm.response.headers.get("Content-Type") || "").includes("application/json");
pm.test("response is JSON", () => pm.expect(isJson).to.be.true);
const body = isJson ? pm.response.json() : {};

if (pm.response.code === 200 && body.external_api_calls) {
    pm.test("at most one routing call", () => pm.expect(body.external_api_calls.osrm_route).to.be.at.most(1));
    pm.test("no gap between fuel points is longer than the range", () => {
        const marks = [0].concat(body.fuel_stops.map((s) => s.mile_marker)).concat([body.distance_miles]);
        const range = body.parameters.range_miles;
        for (let i = 1; i < marks.length; i++) pm.expect(marks[i] - marks[i - 1]).to.be.at.most(range + 0.5);
    });
    console.log("total cost $" + body.total_fuel_cost + ", stops " + body.number_of_stops +
        ", external calls " + body.external_api_calls.total + ", server ms " + body.timings_ms.total);
}
if (pm.response.code >= 400 && body.error) {
    pm.test("error has a code and a message", () => pm.expect(body.error).to.have.keys(["code", "message"].concat(body.error.details ? ["details"] : [])));
}

const template = `
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  body { margin: 0; font: 13px/1.4 system-ui, sans-serif; color: #0f172a; }
  #head { padding: 10px 12px; border-bottom: 1px solid #e2e8f0; }
  #head b { font-size: 15px; }
  #map { height: 460px; }
  .pin span { width: 24px; height: 24px; border-radius: 50%; background: #0f172a; color: #fff; border: 2px solid #fff;
              display: grid; place-items: center; font-weight: 700; font-size: 12px; box-shadow: 0 1px 4px rgba(0,0,0,.4); }
  table { border-collapse: collapse; width: 100%; } td, th { padding: 4px 8px; border-bottom: 1px solid #eef2f7; text-align: left; }
  .leaflet-tile-pane { filter: grayscale(.75) contrast(.92) brightness(1.04); }
</style>
<div id="head"></div>
<div id="map"></div>
<table id="stops"></table>
<script>
pm.getData(function (err, data) {
  const plan = data.plan;
  const money = (v) => "$" + v.toFixed(2);
  document.getElementById("head").innerHTML =
    "<b>" + plan.start.label + " &rarr; " + plan.finish.label + "</b><br>" +
    plan.distance_miles + " mi &middot; " + plan.duration.text + " &middot; " + plan.number_of_stops + " stops &middot; fuel " +
    money(plan.total_fuel_cost) + " &middot; external calls " + plan.external_api_calls.total + " (route cache " + plan.route_cache + ")";
  const map = L.map("map");
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "&copy; OpenStreetMap contributors" }).addTo(map);
  const line = L.polyline(plan.route_geometry.coordinates.map((c) => [c[1], c[0]]), { color: "#1d4ed8", weight: 4 }).addTo(map);
  L.circleMarker([plan.start.lat, plan.start.lon], { radius: 7, color: "#fff", weight: 2, fillColor: "#047857", fillOpacity: 1 }).addTo(map);
  L.circleMarker([plan.finish.lat, plan.finish.lon], { radius: 7, color: "#fff", weight: 2, fillColor: "#b91c1c", fillOpacity: 1 }).addTo(map);
  let rows = "<tr><th>#</th><th>Station</th><th>Mile</th><th>$/gal</th><th>Gallons</th><th>Cost</th></tr>";
  plan.fuel_stops.forEach(function (s) {
    L.marker([s.lat, s.lon], { icon: L.divIcon({ className: "pin", html: "<span>" + s.order + "</span>", iconSize: [24, 24], iconAnchor: [12, 12] }) })
      .bindPopup("<b>" + s.order + ". " + s.name + "</b><br>" + s.city + ", " + s.state + "<br>$" + s.price_per_gallon.toFixed(3) +
                 "/gal &middot; " + s.gallons.toFixed(2) + " gal &middot; " + money(s.cost)).addTo(map);
    rows += "<tr><td>" + s.order + "</td><td>" + s.name + " (" + s.city + ", " + s.state + ")</td><td>" + s.mile_marker +
            "</td><td>" + s.price_per_gallon.toFixed(3) + "</td><td>" + s.gallons.toFixed(2) + "</td><td>" + money(s.cost) + "</td></tr>";
  });
  document.getElementById("stops").innerHTML = rows;
  map.fitBounds(line.getBounds(), { padding: [20, 20] });
});
</script>`;

if (pm.response.code === 200 && body.route_geometry) {
    pm.visualizer.set(template, { plan: body });
}
