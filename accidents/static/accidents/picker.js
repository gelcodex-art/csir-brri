/*
 * Site location on the report form: put a pin on the exact spot.
 *
 * Typing in "Describe the place" searches the map; the matches drop down under it.
 * Search is only a helper to get the map near the place - police landmarks
 * ("Tech Roundabout", "Bomso Traffic Light") are often not in any map index.
 * So the map opens at the chosen police station, and the person clicks the
 * spot. Places pinned on earlier reports are offered first in the search, so
 * a landmark only has to be found by hand once.
 */
(function () {
  "use strict";
  var form = document.getElementById("accident-form");
  var el = document.getElementById("pick-map");
  if (!form || !el || !window.BRRIMap) return;

  var $ = function (name) { return form.querySelector('[name="' + name + '"]'); };
  // The pin is kept as GPS latitude/longitude (hidden) for the maps; people see and type
  // 64 X / 65 Y on the Ghana National Grid, in feet (the same sums as ghana_grid.py).
  var latIn = $("latitude"), lngIn = $("longitude"), typed = $("site_location_text");
  var xIn = $("x_coordinate"), yIn = $("y_coordinate");
  var region = $("region"), station = $("police_station");
  var status = document.getElementById("loc-status");
  var clearBtn = document.getElementById("loc-clear");
  var results = document.getElementById("loc-results");
  var PIN_ZOOM = 14;            // a click places the pin only when zoomed in at least this far

  var created = BRRIMap.create("pick-map", { basemap: "Detailed map" });
  var map = created.map;
  if (!map) return;

  var pinIcon = L.divIcon({
    className: "loc-pin", iconSize: [30, 42], iconAnchor: [15, 41],
    html: '<svg viewBox="0 0 32 44"><path d="M16 1C7.700 1 1 7.700 1 16c0 11 15 27 15 27s15-16 15-27C31 7.700 24.300 1 16 1z"/><circle cx="16" cy="16" r="6"/></svg>',
  });
  var marker = null;

  function say(title, text, kind) {
    status.className = "loc-status" + (kind ? " " + kind : "");
    status.innerHTML = "";
    var b = document.createElement("strong"); b.textContent = title;
    var s = document.createElement("span"); s.textContent = text;
    status.appendChild(b); status.appendChild(s);
  }

  // ---- Ghana National Grid (EPSG:2136) <-> WGS 84 ----------------------------------
  var Grid = (function () {
    var A = 6378300, F = 1 / 296, LAT0 = (4 + 40 / 60) * Math.PI / 180, LON0 = -Math.PI / 180;
    var K0 = 0.99975, FE = 900000, FOOT = 0.3047997101815088, SHIFT = [-170, 33, 326];
    var WA = 6378137, WF = 1 / 298.257223563;
    var E2 = F * (2 - F), EP2 = E2 / (1 - E2), sin = Math.sin, cos = Math.cos, tan = Math.tan;
    function toXyz(lat, lon, a, f) {
      var e2 = f * (2 - f), n = a / Math.sqrt(1 - e2 * sin(lat) * sin(lat));
      return [n * cos(lat) * cos(lon), n * cos(lat) * sin(lon), n * (1 - e2) * sin(lat)];
    }
    function fromXyz(x, y, z, a, f) {
      var e2 = f * (2 - f), p = Math.sqrt(x * x + y * y), lat = Math.atan2(z, p * (1 - e2));
      for (var i = 0; i < 6; i++) {
        var n = a / Math.sqrt(1 - e2 * sin(lat) * sin(lat));
        lat = Math.atan2(z + e2 * n * sin(lat), p);
      }
      return [lat, Math.atan2(y, x)];
    }
    function meridian(p) {
      var e4 = E2 * E2, e6 = e4 * E2;
      return A * ((1 - E2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * p
        - (3 * E2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * sin(2 * p)
        + (15 * e4 / 256 + 45 * e6 / 1024) * sin(4 * p) - (35 * e6 / 3072) * sin(6 * p));
    }
    var M0 = meridian(LAT0), R = Math.PI / 180;
    return {
      /** WGS 84 degrees -> [X, Y] feet */
      to: function (lat, lng) {
        var g = toXyz(lat * R, lng * R, WA, WF);
        var pl = fromXyz(g[0] - SHIFT[0], g[1] - SHIFT[1], g[2] - SHIFT[2], A, F), p = pl[0];
        var n = A / Math.sqrt(1 - E2 * sin(p) * sin(p)), t = tan(p) * tan(p), c = EP2 * cos(p) * cos(p);
        var a = (pl[1] - LON0) * cos(p);
        var e = K0 * n * (a + (1 - t + c) * Math.pow(a, 3) / 6 + (5 - 18 * t + t * t + 72 * c - 58 * EP2) * Math.pow(a, 5) / 120);
        var no = K0 * (meridian(p) - M0 + n * tan(p) * (a * a / 2 + (5 - t + 9 * c + 4 * c * c) * Math.pow(a, 4) / 24
          + (61 - 58 * t + t * t + 600 * c - 330 * EP2) * Math.pow(a, 6) / 720));
        return [e / FOOT + FE, no / FOOT];
      },
      /** [X, Y] feet -> WGS 84 [lat, lng] degrees */
      from: function (x, y) {
        var e = (x - FE) * FOOT, no = y * FOOT;
        var mu = (M0 + no / K0) / (A * (1 - E2 / 4 - 3 * E2 * E2 / 64 - 5 * Math.pow(E2, 3) / 256));
        var e1 = (1 - Math.sqrt(1 - E2)) / (1 + Math.sqrt(1 - E2));
        var p1 = mu + (3 * e1 / 2 - 27 * Math.pow(e1, 3) / 32) * sin(2 * mu)
          + (21 * e1 * e1 / 16 - 55 * Math.pow(e1, 4) / 32) * sin(4 * mu)
          + (151 * Math.pow(e1, 3) / 96) * sin(6 * mu) + (1097 * Math.pow(e1, 4) / 512) * sin(8 * mu);
        var s1 = sin(p1), c1 = EP2 * cos(p1) * cos(p1), t1 = tan(p1) * tan(p1);
        var n1 = A / Math.sqrt(1 - E2 * s1 * s1), r1 = A * (1 - E2) / Math.pow(1 - E2 * s1 * s1, 1.5);
        var d = e / (n1 * K0);
        var p = p1 - (n1 * tan(p1) / r1) * (d * d / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 * c1 - 9 * EP2) * Math.pow(d, 4) / 24
          + (61 + 90 * t1 + 298 * c1 + 45 * t1 * t1 - 252 * EP2 - 3 * c1 * c1) * Math.pow(d, 6) / 720);
        var l = LON0 + (d - (1 + 2 * t1 + c1) * Math.pow(d, 3) / 6
          + (5 - 2 * c1 + 28 * t1 - 3 * c1 * c1 + 8 * EP2 + 24 * t1 * t1) * Math.pow(d, 5) / 120) / cos(p1);
        var g = toXyz(p, l, A, F);
        var w = fromXyz(g[0] + SHIFT[0], g[1] + SHIFT[1], g[2] + SHIFT[2], WA, WF);
        return [w[0] / R, w[1] / R];
      },
    };
  })();
  window.GhanaGrid = Grid;
  function num(el) {
    var t = (el && el.value || "").replace(/[,\s]/g, "");
    return t === "" || isNaN(Number(t)) ? null : Number(t);
  }
  function xyText(lat, lng) {
    var g = Grid.to(lat, lng);
    return "X " + Math.round(g[0]) + ", Y " + Math.round(g[1]) + " ft";
  }

  function current() {
    var lat = parseFloat(latIn.value), lng = parseFloat(lngIn.value);
    return isFinite(lat) && isFinite(lng) ? [lat, lng] : null;
  }

  /** Put the pin at lat/lng. `write` = also fill the pin and 64 X / 65 Y boxes. */
  function setPin(lat, lng, write) {
    if (write) {
      latIn.value = lat.toFixed(6);
      lngIn.value = lng.toFixed(6);
      if (xIn && yIn) {
        var g = Grid.to(lat, lng);
        xIn.value = Math.round(g[0]);
        yIn.value = Math.round(g[1]);
      }
    }
    if (!marker) {
      marker = L.marker([lat, lng], { icon: pinIcon, draggable: true, autoPan: true }).addTo(map);
      marker.on("dragend", function () {
        var p = marker.getLatLng();
        setPin(p.lat, p.lng, true);
      });
    } else {
      marker.setLatLng([lat, lng]);
    }
    clearBtn.hidden = false;
    say("Pin placed", xyText(lat, lng) + " - drag the pin to adjust.", "ok");
    BRRIMap.districtAt(lat, lng).then(function (d) {
      var now = current();
      if (!now || Math.abs(now[0] - lat) > 1e-6 || Math.abs(now[1] - lng) > 1e-6) return;
      if (d) say("Pin placed in " + d.name, xyText(lat, lng) + " - drag the pin to adjust.", "ok");
      else say("The pin is outside Ghana", "Click the right spot on the map again.", "bad");
    });
  }

  function clearPin() {
    latIn.value = ""; lngIn.value = "";
    if (xIn && yIn) { xIn.value = ""; yIn.value = ""; }
    if (marker) { map.removeLayer(marker); marker = null; }
    clearBtn.hidden = true;
    say("No pin on the map yet", "Zoom in to the place and click the exact spot.");
  }

  map.on("click", function (e) {
    if (map.getZoom() < PIN_ZOOM) {
      // Too far out to be exact: come closer to where they clicked instead.
      map.setView(e.latlng, Math.min(PIN_ZOOM + 1, map.getZoom() + 4));
      if (!current()) say("Zoomed in - now click the exact spot", "The pin is placed once roads and junctions are visible.");
      return;
    }
    setPin(e.latlng.lat, e.latlng.lng, true);
  });
  clearBtn.addEventListener("click", clearPin);

  // 64 X / 65 Y typed from the report move the pin (the typed numbers are kept as written).
  function fromBoxes() {
    var x = num(xIn), y = num(yIn);
    if (x == null || y == null) {
      if (!xIn.value.trim() && !yIn.value.trim()) clearPin();
      return;
    }
    var p = Grid.from(x, y);
    if (!(p[0] >= 4.5 && p[0] <= 11.3 && p[1] >= -3.4 && p[1] <= 1.3)) {
      say("This X/Y is outside Ghana", "Check 64 X and 65 Y (Ghana National Grid, in feet).", "bad");
      return;
    }
    latIn.value = p[0].toFixed(6);
    lngIn.value = p[1].toFixed(6);
    setPin(p[0], p[1], false);
    map.setView(p, Math.max(map.getZoom(), 16));
  }
  if (xIn && yIn) {
    xIn.addEventListener("change", fromBoxes);
    yIn.addEventListener("change", fromBoxes);
  }

  // ---- Where the map opens: saved pin > police station > region > Ghana -------------
  var stations = [], towns = [], districtRegion = {}, regionNames = {}, districtNames = {};
  function stationPoint() {
    var s = stations.filter(function (x) { return String(x[0]) === station.value; })[0];
    return s && s[5] != null ? [s[5], s[6]] : null;
  }
  function goToArea() {
    if (current()) return;                       // never move away from a placed pin
    var p = stationPoint();
    if (p) map.setView(p, 14);
    else if (region.value) created.fitRegion(region.value);
    else created.showGhana();
  }
  region.addEventListener("change", function () { setTimeout(goToArea, 0); });
  station.addEventListener("change", goToArea);

  var start = current();
  if (start) { setPin(start[0], start[1], false); map.setView(start, 16); }

  fetch("/api/locations.json", { credentials: "same-origin" }).then(function (r) { return r.json(); })
    .then(function (data) {
      stations = data.stations; towns = data.towns;
      data.regions.forEach(function (r) { regionNames[r[0]] = r[1]; });
      data.districts.forEach(function (d) { districtRegion[d[0]] = d[1]; districtNames[d[0]] = d[2]; });
      setTimeout(goToArea, 50);                  // after app.js has rebuilt the station list
    }).catch(function (e) { console.warn("Locations not loaded", e); });

  // ---- Search: earlier pins, then towns/suburbs, then an online place search ---------
  var seq = 0, timer = null;
  function near() {                              // where to look first
    return current() || stationPoint() || [map.getCenter().lat, map.getCenter().lng];
  }

  function show(items, note) {
    results.innerHTML = "";
    items.forEach(function (it) {
      var li = document.createElement("li");
      li.tabIndex = 0;
      var tag = document.createElement("span"); tag.className = "tag " + it.kind; tag.textContent = it.tag;
      var body = document.createElement("div");
      var name = document.createElement("strong"); name.textContent = it.name;
      var sub = document.createElement("small"); sub.textContent = it.sub;
      body.appendChild(name); body.appendChild(sub);
      li.appendChild(tag); li.appendChild(body);
      function pick() {
        results.hidden = true;
        if (it.kind === "pinned") {
          setPin(it.lat, it.lng, true);
          map.setView([it.lat, it.lng], 17);
          say("Pin placed where \"" + it.name + "\" was pinned before", "Check it is the same spot; drag the pin to adjust.", "ok");
        } else {
          map.setView([it.lat, it.lng], it.kind === "place" ? 17 : 15);
          if (!current()) say("Now click the exact spot", "The map is at " + it.name + ". Move it if needed, then click where the accident happened.");
        }
      }
      li.addEventListener("click", pick);
      li.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); pick(); } });
      results.appendChild(li);
    });
    if (note) {
      var li = document.createElement("li");
      li.className = "note"; li.textContent = note;
      results.appendChild(li);
    }
    results.hidden = !results.children.length;
  }

  function localTowns(q) {
    var words = q.toLowerCase().split(/[\s,]+/).filter(function (w) { return w.length > 2; });
    if (!words.length) return [];
    var here = near(), rid = Number(region.value);
    var hits = [];
    for (var i = 0; i < towns.length; i++) {
      var t = towns[i];
      if (t[5] == null) continue;
      var name = t[2].toLowerCase();
      var whole = name.indexOf(q.toLowerCase()) === 0;
      var word = words.some(function (w) { return name === w || name.indexOf(w) === 0; });
      if (!whole && !word) continue;
      if (rid && districtRegion[t[1]] !== rid) continue;      // only the region chosen in 2
      var d = BRRIMap.distanceKm(here[0], here[1], t[5], t[6]);
      hits.push({ kind: "town", tag: "Town", name: t[2], lat: t[5], lng: t[6], d: d,
                  sub: (districtNames[t[1]] || "") + ", " + (regionNames[districtRegion[t[1]]] || "") });
    }
    hits.sort(function (a, b) { return a.d - b.d; });
    return hits.slice(0, 5);
  }

  function run(q) {
    var mine = ++seq;
    q = q.trim();
    if (q.length < 3) { results.hidden = true; return; }
    var items = localTowns(q);
    show(items, "Searching...");
    var here = near(), rid = region.value;
    var pinned = fetch("/api/pins.json?q=" + encodeURIComponent(q) + (rid ? "&region=" + rid : ""),
                       { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : { pins: [] }; })
      .then(function (d) {
        return d.pins.map(function (p) {
          return { kind: "pinned", tag: "Pinned before", name: p.name, lat: p.lat, lng: p.lng,
                   sub: "Report " + p.report + " - click to use the same spot" };
        });
      }).catch(function () { return []; });
    // Photon: free OpenStreetMap place search, nearest results first. Limited to the
    // region chosen in 2 (its outline), or to Ghana when no region is chosen yet.
    var shape = rid ? BRRIMap.regionShape(rid) : Promise.resolve(null);
    var online = shape.then(function (area) {
      var bbox = area ? area.bbox.map(function (n) { return n.toFixed(4); }).join(",") : "-3.35,4.6,1.3,11.25";
      return fetch("https://photon.komoot.io/api/?limit=" + (area ? 15 : 6) + "&bbox=" + bbox +
                   "&lat=" + here[0] + "&lon=" + here[1] + "&q=" + encodeURIComponent(q))
        .then(function (r) { return r.ok ? r.json() : { features: [] }; })
        .then(function (d) { return { area: area, features: d.features }; });
    })
      .then(function (d) {
        return d.features.filter(function (f) {
          var c = f.geometry.coordinates;
          return f.properties.name && (!d.area || d.area.contains(c[1], c[0]));
        }).map(function (f) {
          var p = f.properties, c = f.geometry.coordinates;
          var km = BRRIMap.distanceKm(here[0], here[1], c[1], c[0]);
          return { kind: "place", tag: "Map", name: p.name, lat: c[1], lng: c[0], d: km,
                   sub: [p.city || p.county || p.district || "", p.state || ""].filter(Boolean).join(", ") +
                        " - " + (km < 10 ? km.toFixed(1) : Math.round(km)) + " km away" };
        }).sort(function (a, b) { return a.d - b.d; }).slice(0, 4);
      }).catch(function () { return []; });
    Promise.all([pinned, online]).then(function (r) {
      if (mine !== seq) return;
      var all = r[0].concat(items, r[1]);
      var where = rid && regionNames[rid] ? " in " + regionNames[rid] + " region" : "";
      show(all, all.length
        ? (where ? "Only places" + where + " are shown. " : "") + "Not the right place? Move the map yourself and click the spot."
        : "Nothing found for \"" + q + "\"" + where + ". Move the map yourself and click the spot - it will be offered here next time.");
    });
  }

  // "Describe the place" is the search box: its first line is looked up as it is typed.
  function query() { return typed.value.split(/\r?\n/)[0].trim().slice(0, 80); }
  function resultItems() { return Array.prototype.slice.call(results.querySelectorAll("li[tabindex]")); }
  typed.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(function () { run(query()); }, 400);
  });
  typed.addEventListener("focus", function () { if (results.children.length && query().length >= 3) results.hidden = false; });
  typed.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) {        // search now; never a new line, never saves the report
      e.preventDefault(); clearTimeout(timer); run(query());
    } else if (e.key === "ArrowDown" && !results.hidden && resultItems().length) {
      e.preventDefault(); resultItems()[0].focus();
    } else if (e.key === "Escape") {
      results.hidden = true;
    }
  });
  // Up/Down move through the matches, Escape goes back to typing.
  results.addEventListener("keydown", function (e) {
    var items = resultItems(), i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown" && i < items.length - 1) { e.preventDefault(); items[i + 1].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); (i > 0 ? items[i - 1] : typed).focus(); }
    else if (e.key === "Escape") { results.hidden = true; typed.focus(); }
  });
  document.addEventListener("click", function (e) {
    if (!e.target.closest(".loc-search")) results.hidden = true;
  });
})();
