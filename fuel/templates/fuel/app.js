{% verbatim %}
(function () {
  "use strict";

  var initial = JSON.parse(document.getElementById("initial-state").textContent);
  var defaults = JSON.parse(document.getElementById("defaults").textContent);
  var $ = function (id) { return document.getElementById(id); };

  var form = $("trip-form");
  var resultsEl = $("results");
  var submitBtn = $("submit-btn");
  var submitLabel = submitBtn.querySelector(".submit-label");
  var mapNote = $("map-note");
  var optionsEl = $("options");
  var startFull = $("start_full");
  var fields = { start: $("start"), finish: $("finish"), stop_cost: $("stop_cost"), corridor_miles: $("corridor_miles") };
  var chips = Array.prototype.slice.call(document.querySelectorAll(".chip"));
  var isPhone = function () { return window.matchMedia("(max-width: 860px)").matches; };

  /* ---------- small helpers ---------- */
  var ICON = {
    pin: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>',
    pump: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 21V5a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v16"/><path d="M3 21h12"/><path d="M6 8h6"/><path d="M14 10h2a2 2 0 0 1 2 2v4a1.5 1.5 0 0 0 3 0V8.5L18 6"/></svg>',
    receipt: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 3h14v18l-3-2-2 2-2-2-2 2-2-2-3 2z"/><path d="M9 8h6M9 12h6M9 16h4"/></svg>',
    alert: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9v4"/><path d="M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>',
    retry: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12a9 9 0 0 1 15.5-6.3L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-15.5 6.3L3 16"/><path d="M3 21v-5h5"/></svg>',
    edit: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>',
    link: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/></svg>',
    code: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/></svg>'
  };
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function money(v) { return "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function num(v, d) { return Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }); }
  function shortDuration(seconds) {
    var m = Math.round(seconds / 60), h = Math.floor(m / 60);
    return h ? h + "h " + (m % 60) + "m" : m + " min";
  }
  /* The price file writes many names in capitals ("MAVERIK COUNTRY STORE #693"): show them in title case. */
  function niceName(name) {
    if (name !== name.toUpperCase()) return name;
    return name.toLowerCase().replace(/[a-z][a-z']*/g, function (w, i, all) {
      var prev = all.charAt(i - 1);
      return (w.length <= 2 && prev !== "-") ? w.toUpperCase() : w.charAt(0).toUpperCase() + w.slice(1);
    });
  }
  function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function toast(text) {
    var el = document.createElement("div");
    el.className = "toast"; el.setAttribute("role", "status"); el.textContent = text;
    document.body.appendChild(el);
    setTimeout(function () { el.remove(); }, 2200);
  }

  /* ---------- theme ---------- */
  var themeBtn = $("theme-btn");
  function currentTheme() { return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light"; }
  function applyTheme(theme, save) {
    document.documentElement.setAttribute("data-theme", theme);
    themeBtn.querySelector(".theme-label").textContent = theme === "dark" ? "Light" : "Dark";
    themeBtn.setAttribute("aria-label", theme === "dark" ? "Switch to light theme" : "Switch to dark theme");
    if (save) { try { localStorage.setItem("fuel-theme", theme); } catch (e) { /* private mode */ } }
    setTiles(theme);
    if (currentPlan) drawPlan(currentPlan, false);
  }
  themeBtn.addEventListener("click", function () { applyTheme(currentTheme() === "dark" ? "light" : "dark", true); });

  /* ---------- map ---------- */
  var US_BOUNDS = L.latLngBounds([24.4, -124.8], [49.4, -66.9]);
  var map = L.map("map", { zoomSnap: 0.25, worldCopyJump: false });
  map.fitBounds(US_BOUNDS, { padding: [12, 12] });
  var tiles = null;
  function setTiles(theme) {
    if (tiles) return; // one tile layer; the theme only changes its CSS filter
    tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors · Route: OSRM'
    }).addTo(map);
  }
  var planLayer = L.layerGroup().addTo(map);
  var stopMarkers = [];

  function showMapNote(html) { mapNote.innerHTML = html; mapNote.hidden = false; }
  function hideMapNote() { mapNote.hidden = true; mapNote.innerHTML = ""; }

  function popupHtml(s) {
    return '<div class="pop-title">' + s.order + ". " + esc(niceName(s.name)) + "</div>" +
      '<div class="pop-sub">' + esc(s.address) + ", " + esc(s.city) + ", " + esc(s.state) + "</div>" +
      '<table class="pop-table">' +
      "<tr><td>Mile</td><td>" + num(s.mile_marker, 0) + "</td></tr>" +
      "<tr><td>Price</td><td>$" + s.price_per_gallon.toFixed(3) + "/gal</td></tr>" +
      "<tr><td>Buy</td><td>" + num(s.gallons, 1) + " gal</td></tr>" +
      "<tr><td>Cost</td><td>" + money(s.cost) + "</td></tr>" +
      "<tr><td>Tank</td><td>" + num(s.tank_on_arrival_gallons, 1) + " to " + num(s.tank_after_fill_gallons, 1) + " gal</td></tr>" +
      "<tr><td>Off the route</td><td>about " + num(s.distance_from_route_miles, 1) + " mi</td></tr></table>";
  }

  function drawPlan(plan, fit) {
    planLayer.clearLayers();
    stopMarkers = [];
    var coords = (plan.route_geometry && plan.route_geometry.coordinates) || [];
    var line = coords.map(function (c) { return [c[1], c[0]]; });
    var routeLine = null;
    if (line.length > 1) {
      L.polyline(line, { color: cssVar("--route-halo"), weight: 9, opacity: 0.95, interactive: false }).addTo(planLayer);
      routeLine = L.polyline(line, { color: cssVar("--route"), weight: 4.5, opacity: 1, interactive: false }).addTo(planLayer);
    }
    function endpoint(pt, color, label) {
      L.circleMarker([pt.lat, pt.lon], { radius: 8, color: cssVar("--route-halo"), weight: 3, fillColor: color, fillOpacity: 1 })
        .bindTooltip(label + ": " + esc(pt.label), { direction: "top", offset: [0, -6] }).addTo(planLayer);
    }
    endpoint(plan.start, cssVar("--start"), "Start");
    endpoint(plan.finish, cssVar("--finish"), "Finish");
    plan.fuel_stops.forEach(function (s, i) {
      var marker = L.marker([s.lat, s.lon], {
        icon: L.divIcon({ className: "pin", html: "<span>" + s.order + "</span>", iconSize: [28, 28], iconAnchor: [14, 14] }),
        title: s.order + ". " + niceName(s.name), keyboard: true, zIndexOffset: 1000
      }).bindPopup(popupHtml(s), { autoPanPadding: [30, 30] }).addTo(planLayer);
      marker.on("click", function () { highlightStop(i, false); });
      stopMarkers.push(marker);
    });
    if (fit !== false) {
      map.invalidateSize();
      var bounds = routeLine ? routeLine.getBounds() : L.latLngBounds([[plan.start.lat, plan.start.lon], [plan.finish.lat, plan.finish.lon]]);
      map.fitBounds(bounds, { padding: isPhone() ? [24, 24] : [56, 56] });
    }
  }

  function clearPlanFromMap() { planLayer.clearLayers(); stopMarkers = []; }

  function highlightStop(i, fromList) {
    var rows = resultsEl.querySelectorAll(".tl.stop");
    rows.forEach(function (r, k) { r.classList.toggle("active", k === i); });
    stopMarkers.forEach(function (m, k) {
      var el = m.getElement();
      if (el) el.classList.toggle("active", k === i);
    });
    var marker = stopMarkers[i];
    if (!marker) return;
    if (fromList) {
      map.setView(marker.getLatLng(), Math.max(map.getZoom(), 8));
      marker.openPopup();
      if (isPhone()) document.querySelector(".mapwrap").scrollIntoView({ behavior: "smooth", block: "start" });
    } else if (rows[i] && !isPhone()) {
      rows[i].scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  /* ---------- form values, validation ---------- */
  function readParams() {
    return {
      start: fields.start.value.trim(),
      finish: fields.finish.value.trim(),
      stop_cost: fields.stop_cost.value.trim(),
      corridor_miles: fields.corridor_miles.value.trim(),
      start_full: startFull.checked
    };
  }
  function fillForm(p) {
    if (p.start != null) fields.start.value = p.start;
    if (p.finish != null) fields.finish.value = p.finish;
    if (p.stop_cost != null) fields.stop_cost.value = p.stop_cost;
    if (p.corridor_miles != null) fields.corridor_miles.value = p.corridor_miles;
    if (p.start_full != null) startFull.checked = !!p.start_full;
  }
  function paramsFromUrl(search) {
    var q = new URLSearchParams(search);
    return {
      start: (q.get("start") || "").trim(),
      finish: (q.get("finish") || "").trim(),
      stop_cost: q.get("stop_cost") || String(defaults.stop_cost),
      corridor_miles: q.get("corridor_miles") || String(defaults.corridor_miles),
      start_full: ["1", "true", "on", "yes"].indexOf((q.get("start_full") || "").toLowerCase()) >= 0
    };
  }
  function toQuery(p) {
    var q = new URLSearchParams();
    q.set("start", p.start);
    q.set("finish", p.finish);
    if (p.stop_cost !== "" && Number(p.stop_cost) !== Number(defaults.stop_cost)) q.set("stop_cost", p.stop_cost);
    if (p.corridor_miles !== "" && Number(p.corridor_miles) !== Number(defaults.corridor_miles)) q.set("corridor_miles", p.corridor_miles);
    if (p.start_full) q.set("start_full", "true");
    return q.toString();
  }
  function samePlace(a, b) {
    var norm = function (s) {
      return s.toLowerCase().replace(/[\s,]*(usa|us|united states)\s*$/, "").replace(/[\s,]+/g, " ").trim();
    };
    return norm(a) !== "" && norm(a) === norm(b);
  }
  function inRange(value, min, max) {
    if (value === "") return true; // empty = use the default
    var n = Number(value);
    return isFinite(n) && n >= min && n <= max;
  }
  function validate(p) {
    var errs = {};
    if (!p.start) errs.start = "Enter where the trip starts, like Chicago, IL.";
    else if (p.start.length > 200) errs.start = "Keep it under 200 characters.";
    if (!p.finish) errs.finish = "Enter where the trip ends, like Denver, CO.";
    else if (p.finish.length > 200) errs.finish = "Keep it under 200 characters.";
    if (!errs.start && !errs.finish && samePlace(p.start, p.finish)) errs.finish = "Start and finish are the same place. Pick a different finish.";
    if (!inRange(p.stop_cost, 0, 1000)) errs.stop_cost = "Enter a number from 0 to 1000.";
    if (!inRange(p.corridor_miles, 0.5, 50)) errs.corridor_miles = "Enter a number from 0.5 to 50.";
    return errs;
  }
  function setFieldError(name, message) {
    var input = fields[name];
    if (!input) return;
    input.setAttribute("aria-invalid", message ? "true" : "false");
    $(name + "-msg").textContent = message || "";
  }
  function clearFieldErrors() { Object.keys(fields).forEach(function (n) { setFieldError(n, ""); }); }
  function showFieldErrors(errs) {
    clearFieldErrors();
    var first = null;
    ["start", "finish", "stop_cost", "corridor_miles"].forEach(function (n) {
      if (errs[n]) { setFieldError(n, errs[n]); if (!first) first = n; }
    });
    if (first === "stop_cost" || first === "corridor_miles") optionsEl.open = true;
    if (first) fields[first].focus();
    return first;
  }
  Object.keys(fields).forEach(function (n) {
    fields[n].addEventListener("input", function () { if (fields[n].getAttribute("aria-invalid") === "true") setFieldError(n, ""); });
  });

  /* ---------- states ---------- */
  function setBusy(busy) {
    submitBtn.disabled = busy;
    form.classList.toggle("is-loading", busy);
    submitLabel.textContent = busy ? "Planning..." : "Plan fuel stops";
    chips.forEach(function (c) { c.disabled = busy; });
    resultsEl.setAttribute("aria-busy", busy ? "true" : "false");
  }

  function renderEmpty() {
    currentPlan = null;
    clearPlanFromMap();
    map.fitBounds(US_BOUNDS, { padding: [12, 12] });
    showMapNote(ICON.pin + "<span>Plan a trip to see the route here</span>");
    resultsEl.innerHTML =
      '<div class="card state-card empty-card">' +
      "<h2>Your fuel plan will show here</h2>" +
      "<p>Pick an example trip above, or type your own start and finish.</p>" +
      '<ul class="empty-list">' +
      "<li>" + ICON.pin + "<span>Where to stop, in order along the route</span></li>" +
      "<li>" + ICON.pump + "<span>How many gallons to buy and what each stop costs</span></li>" +
      "<li>" + ICON.receipt + "<span>The total fuel bill for the whole trip</span></li>" +
      "</ul></div>";
  }

  function renderLoading(p) {
    showMapNote('<span class="spin-dark" aria-hidden="true"></span><span>Finding the route</span>');
    resultsEl.innerHTML =
      '<p class="loading-text">Planning ' + esc(p.start) + " to " + esc(p.finish) + "</p>" +
      '<p class="loading-sub">A new route takes about 2 seconds (one call to the routing service). A route planned before comes back at once.</p>' +
      '<div class="skeleton" aria-hidden="true">' +
      '<div class="skel" style="height:82px"></div>' +
      '<div class="skel" style="height:62px"></div>' +
      '<div class="skel" style="height:48px"></div><div class="skel" style="height:48px"></div><div class="skel" style="height:48px"></div>' +
      "</div>";
  }

  var ERROR_TITLES = {
    invalid_input: "Please check the trip details",
    invalid_coordinates: "Those coordinates don't look right",
    outside_usa: "That place is outside the USA",
    location_not_found: "We couldn't find that place",
    same_location: "Start and finish are the same place",
    no_route: "There is no road route between these places",
    range_gap: "A stretch of road has no fuel station in range",
    no_stations_on_route: "No fuel stations near this route",
    no_fuel_plan: "This trip can't be fuelled with the stations we have",
    routing_timeout: "The routing service took too long",
    geocoding_timeout: "The place search took too long",
    routing_unavailable: "The routing service is not answering",
    routing_rate_limited: "The routing service is busy",
    routing_bad_response: "The routing service sent a bad answer",
    routing_error: "The routing service returned an error",
    geocoding_unavailable: "The place search service is not answering",
    data_unavailable: "Station data is missing on the server",
    internal_error: "Something went wrong on the server",
    network: "Can't reach the server",
    client_timeout: "This is taking too long"
  };
  var HINTS = {
    outside_usa: "Both places must be in the 50 states or DC, like Tulsa, OK.",
    location_not_found: "Write it as City, ST (like Tulsa, OK) or as lat,lon (like 41.88,-87.63).",
    invalid_coordinates: "Write coordinates as lat,lon, like 41.88,-87.63.",
    range_gap: "Try a larger \"Max miles off the route\" in Trip options, or another start or finish.",
    no_stations_on_route: "Try a larger \"Max miles off the route\" in Trip options.",
    no_route: "Both places must be reachable by road from each other."
  };
  var FIELD_TEXT = {
    outside_usa: "This place is outside the USA.",
    location_not_found: "We couldn't find this place.",
    invalid_coordinates: "Write coordinates as lat,lon."
  };
  var RETRYABLE = ["routing_timeout", "geocoding_timeout", "routing_unavailable", "routing_rate_limited", "routing_bad_response",
    "routing_error", "geocoding_unavailable", "internal_error", "network", "client_timeout", "data_unavailable"];
  var OPTION_FIXES = ["range_gap", "no_stations_on_route", "no_fuel_plan"];

  function renderError(err) {
    err = err || { code: "internal_error", message: "Unexpected server error." };
    currentPlan = null;
    clearPlanFromMap();
    hideMapNote();
    var code = err.code || "internal_error";
    var details = err.details || {};

    // Put the message next to the field it is about.
    var fieldErrs = {};
    if (code === "invalid_input" && details.fields) {
      Object.keys(details.fields).forEach(function (k) {
        var v = details.fields[k];
        fieldErrs[k] = Array.isArray(v) ? v[0] : String(v);
      });
    } else if (details.field && fields[details.field]) {
      fieldErrs[details.field] = FIELD_TEXT[code] || err.message;
    } else if (code === "same_location") {
      fieldErrs.finish = "Pick a different finish.";
    }
    clearFieldErrors();
    Object.keys(fieldErrs).forEach(function (k) { setFieldError(k, fieldErrs[k]); });

    var retry = RETRYABLE.indexOf(code) >= 0;
    var fixOptions = OPTION_FIXES.indexOf(code) >= 0;
    var actions = "";
    if (retry) actions += '<button type="button" class="ghost" data-action="retry">' + ICON.retry + "Try again</button>";
    if (fixOptions) actions += '<button type="button" class="ghost" data-action="options">' + ICON.edit + "Change trip options</button>";
    if (!retry) actions += '<button type="button" class="ghost" data-action="edit">' + ICON.edit + "Edit the trip</button>";
    var hint = HINTS[code] ? '<p class="hint">' + esc(HINTS[code]) + "</p>" : "";

    resultsEl.innerHTML =
      '<div class="card state-card error-card" role="alert">' +
      '<div class="error-head">' + ICON.alert + "<div>" +
      "<h2>" + esc(ERROR_TITLES[code] || "The trip could not be planned") + "</h2>" +
      "<p>" + esc(err.message) + "</p>" + hint +
      "</div></div>" +
      '<div class="actions">' + actions + "</div></div>";

    resultsEl.querySelectorAll("[data-action]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var action = btn.getAttribute("data-action");
        if (action === "retry" && lastParams) run(lastParams, false);
        if (action === "options") { optionsEl.open = true; fields.corridor_miles.focus(); fields.corridor_miles.select(); }
        if (action === "edit") {
          var target = Object.keys(fieldErrs)[0] || "start";
          if (target === "stop_cost" || target === "corridor_miles") optionsEl.open = true;
          (fields[target] || fields.start).focus();
        }
      });
    });
  }

  function renderResult(plan) {
    currentPlan = plan;
    hideMapNote();
    clearFieldErrors();
    var p = plan.parameters;
    var sf = plan.starting_fuel;
    var cp = plan.cheapest_possible;
    var stops = plan.fuel_stops;
    var avg = plan.total_gallons > 0 ? plan.total_fuel_cost / plan.total_gallons : 0;
    var query = toQuery(lastParams || readParams());

    var html =
      '<div class="result-head">' +
      '<h2 class="result-title">' + esc(plan.start.label) + ' <span class="to">to</span> ' + esc(plan.finish.label) + "</h2>" +
      '<div class="result-actions">' +
      '<button type="button" class="ghost" id="copy-link" title="Copy a link to this plan">' + ICON.link + "Copy link</button>" +
      '<a class="ghost" href="/api/route/?' + esc(query) + '&amp;geometry=none" target="_blank" rel="noopener" title="Open the API answer">' + ICON.code + "JSON</a>" +
      "</div></div>" +

      '<div class="total"><div><div class="total-label">Fuel cost for the trip</div>' +
      '<div class="total-value num">' + money(plan.total_fuel_cost) + "</div></div>" +
      '<div class="total-side num">' + num(plan.total_gallons, 1) + " gallons" +
      (avg ? "<br>" + "$" + avg.toFixed(3) + "/gal average" : "") + "</div></div>" +

      '<div class="stats">' +
      '<div class="stat"><div class="stat-label">Distance</div><div class="stat-value num">' + num(plan.distance_miles, 0) + " mi</div></div>" +
      '<div class="stat"><div class="stat-label">Drive time</div><div class="stat-value num">' + shortDuration(plan.duration.seconds) + "</div></div>" +
      '<div class="stat"><div class="stat-label">Fuel stops</div><div class="stat-value num">' + plan.number_of_stops + "</div></div>" +
      "</div>";

    if (p.stop_cost > 0 && cp && cp.number_of_stops !== plan.number_of_stops) {
      var extra = plan.total_fuel_cost - cp.total_fuel_cost;
      html += '<div class="note">The cheapest possible bill is <strong>' + money(cp.total_fuel_cost) + "</strong> with " +
        cp.number_of_stops + " stops. This plan counts $" + num(p.stop_cost, 0) + " of driver time per stop, so it stops " +
        plan.number_of_stops + (plan.number_of_stops === 1 ? " time" : " times") + " for " + money(extra) + " more.</div>";
    }

    html += '<h3 class="section-title">Where to fuel up</h3><ol class="timeline">';
    var startMeta = sf.price_per_gallon === null
      ? "Leaves with a full tank (" + num(sf.gallons, 0) + " gal), already paid for"
      : "Leaves with " + num(sf.gallons, 1) + " gal for the first " + num(sf.miles_covered, 0) + " mi, at stop 1's price";
    html += '<li class="tl endpoint start"><div class="tl-mark"><span class="dot"></span></div>' +
      '<div><div class="tl-name">' + esc(plan.start.label) + '</div><div class="tl-meta">' + esc(startMeta) + "</div></div>" +
      '<div class="tl-cost num">' + (sf.price_per_gallon === null ? "<strong>$0.00</strong>paid before" : "<strong>" + money(sf.cost) + "</strong>" + num(sf.gallons, 1) + " gal") + "</div></li>";

    stops.forEach(function (s) {
      html += '<li class="tl stop" tabindex="0" role="button" aria-label="Show stop ' + s.order + ' on the map">' +
        '<div class="tl-mark">' + s.order + "</div>" +
        '<div><div class="tl-name">' + esc(niceName(s.name)) + "</div>" +
        '<div class="tl-meta num">' + esc(s.city) + ", " + esc(s.state) + " · mile " + num(s.mile_marker, 0) + " · $" + s.price_per_gallon.toFixed(3) + "/gal</div></div>" +
        '<div class="tl-cost num"><strong>' + money(s.cost) + "</strong>" + num(s.gallons, 1) + " gal</div></li>";
    });
    html += '<li class="tl endpoint finish"><div class="tl-mark"><span class="dot"></span></div>' +
      '<div><div class="tl-name">' + esc(plan.finish.label) + '</div><div class="tl-meta num">Arrive at mile ' + num(plan.distance_miles, 0) + "</div></div><div></div></li>";
    html += "</ol>";
    if (!stops.length) html += '<p class="none-needed">No stop needed: the starting tank covers the whole trip.</p>';

    html += '<details class="assumptions"><summary>How this plan was made</summary><ul>' +
      plan.assumptions.map(function (a) { return "<li>" + esc(a) + "</li>"; }).join("") + "</ul></details>";
    var calls = plan.external_api_calls ? plan.external_api_calls.total : 0;
    html += '<p class="foot num">' + plan.stations_near_route + " stations within " + num(p.corridor_miles, 1).replace(/\.0$/, "") +
      " mi of the route. Outside calls for this answer: " + calls + (plan.route_cache === "hit" ? " (route from cache)" : "") + ".</p>";

    resultsEl.innerHTML = html;
    drawPlan(plan, true);

    resultsEl.querySelectorAll(".tl.stop").forEach(function (row, i) {
      row.addEventListener("click", function () { highlightStop(i, true); });
      row.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); highlightStop(i, true); }
      });
    });
    $("copy-link").addEventListener("click", function () {
      var url = location.href;
      if (navigator.clipboard && window.isSecureContext !== false) {
        navigator.clipboard.writeText(url).then(function () { toast("Link copied"); }, function () { toast("Could not copy. The link is in the address bar."); });
      } else {
        toast("Could not copy. The link is in the address bar.");
      }
    });
    document.title = "Fuel plan: " + plan.start.label + " to " + plan.finish.label + " · Fuel Route planner";
  }

  function reveal(el, block) {
    if (!el) return;
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: block });
  }

  /* ---------- the request ---------- */
  var controller = null;
  var lastParams = null;
  var currentPlan = null;

  function run(params, push) {
    lastParams = params;
    if (controller) controller.abort();
    var mine = new AbortController();
    controller = mine;
    var timedOut = false;
    var timer = setTimeout(function () { timedOut = true; mine.abort(); }, 60000);
    var query = toQuery(params);
    if (push !== false) {
      var url = "/map/?" + query;
      if (location.pathname + location.search !== url) history.pushState({ params: params }, "", url);
    }
    setBusy(true);
    renderLoading(params);

    fetch("/api/route/?" + query, { signal: mine.signal, headers: { Accept: "application/json" } })
      .then(function (res) {
        return res.json().then(function (body) { return { res: res, body: body }; }, function () { return { res: res, body: null }; });
      })
      .then(function (out) {
        if (mine !== controller) return; // a newer request took over
        if (out.res.ok && out.body && Array.isArray(out.body.fuel_stops)) {
          renderResult(out.body);
          reveal(isPhone() ? document.querySelector(".mapwrap") : resultsEl, "start");
        } else {
          renderError((out.body && out.body.error) || { code: "internal_error", message: "The server answered with HTTP " + out.res.status + "." });
          reveal(resultsEl.firstElementChild, "nearest");
        }
      })
      .catch(function (e) {
        if (mine !== controller) return;
        if (e && e.name === "AbortError" && !timedOut) return;
        setTimeout(function () { reveal(resultsEl.firstElementChild, "nearest"); }, 0);
        renderError(timedOut
          ? { code: "client_timeout", message: "No answer after 60 seconds. The routing service may be slow right now." }
          : { code: "network", message: navigator.onLine === false
              ? "You seem to be offline. Check your connection, then try again."
              : "Could not reach the server. Check that it is running, then try again." });
      })
      .then(function () {
        clearTimeout(timer);
        if (mine === controller) setBusy(false);
      });
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var params = readParams();
    var errs = validate(params);
    if (showFieldErrors(errs)) return;
    if (submitBtn.disabled) return; // already planning: ignore double submits
    run(params, true);
  });

  chips.forEach(function (chip) {
    chip.addEventListener("click", function () {
      fillForm({ start: chip.getAttribute("data-start"), finish: chip.getAttribute("data-finish") });
      clearFieldErrors();
      run(readParams(), true);
    });
  });

  $("swap-btn").addEventListener("click", function () {
    var a = fields.start.value;
    fields.start.value = fields.finish.value;
    fields.finish.value = a;
    clearFieldErrors();
    fields.start.focus();
  });

  window.addEventListener("popstate", function (e) {
    var params = (e.state && e.state.params) || paramsFromUrl(location.search);
    fillForm(params);
    clearFieldErrors();
    if (params.start || params.finish) run(params, false);
    else { if (controller) controller.abort(); setBusy(false); renderEmpty(); }
  });

  /* ---------- start ---------- */
  applyTheme(currentTheme(), false);
  if (initial.state === "result" && initial.plan) {
    lastParams = readParams();
    history.replaceState({ params: lastParams }, "");
    renderResult(initial.plan);
  } else if (initial.state === "error") {
    lastParams = readParams();
    history.replaceState({ params: lastParams }, "");
    renderError(initial.error);
  } else {
    renderEmpty();
  }
})();
{% endverbatim %}
