/*
 * Data-entry form behaviour:
 *  - Region -> police station dropdown (stations of the chosen region), using
 *    /api/locations.json.
 *  - Repeating rows for vehicles, passengers and pedestrians.
 */
(function () {
  "use strict";
  var form = document.getElementById("accident-form");
  if (!form) return;

  var $ = function (name) { return form.querySelector('[name="' + name + '"]'); };
  // Boxes filled in by the answer just typed (Enter then skips them, see "Fast entry").
  var filledNow = new Set();

  // ---- 2-3 Region -> police station dropdown, from /api/locations.json ------------
  // Stations: [id, region_id, district_id, name, kind, lat, lng, codes ("02041 12001")]
  var region = $("region"), station = $("police_station"), newStation = $("new_police_station");
  var stations = [];

  function refreshStations(keep) {
    var current = keep != null ? String(keep) : station.value;
    var rid = Number(region.value);
    var inRegion = stations.filter(function (s) { return s[1] === rid; });
    station.innerHTML = "";
    var blank = document.createElement("option");
    blank.value = "";
    blank.textContent = !rid ? "Choose a region first" : "Select...";
    station.appendChild(blank);
    inRegion.forEach(function (s) {
      var o = document.createElement("option");
      o.value = s[0];
      o.textContent = s[3] + (s[7] ? "  (" + s[7].split(" ").join(", ") + ")" : "");
      station.appendChild(o);
    });
    // Last choice: opens the box for typing a station that is not listed.
    if (rid) {
      var other = document.createElement("option");
      other.value = "";
      other.dataset.other = "1";
      other.textContent = "My station is not in the list...";
      station.appendChild(other);
    }
    station.value = inRegion.some(function (s) { return String(s[0]) === current; }) ? current : "";
    if (!station.value && rid && (typingStation || newStation.value.trim())) {
      station.selectedIndex = station.options.length - 1;
    }
    showNewStation(false);
  }

  // "Station not in the list? Type its name" appears only when that choice is made.
  var typingStation = !!newStation.value.trim();
  function showNewStation(focus) {
    var opt = station.options[station.selectedIndex];
    typingStation = !!(opt && opt.dataset.other);
    var box = newStation.closest(".field");
    var wasHidden = box.hidden;
    box.hidden = !typingStation && !newStation.value.trim();
    if (wasHidden && !box.hidden && focus) { box.classList.add("follow-up"); newStation.focus(); }
  }

  region.addEventListener("change", function () { refreshStations(); });
  station.addEventListener("change", function () {
    var opt = station.options[station.selectedIndex];
    if (!(opt && opt.dataset.other)) newStation.value = "";
    showNewStation(true);
    showStationCode();
  });

  // ---- 3 Police station code (04086): chooses the region and the station ------------
  var stationCode = $("station_code");
  var codeNote = null;
  function sayCode(text, bad) {
    if (!stationCode) return;
    if (!codeNote) {
      codeNote = document.createElement("p");
      stationCode.closest(".field").appendChild(codeNote);
    }
    codeNote.className = bad ? "err" : "muted";
    codeNote.textContent = text;
    codeNote.hidden = !text;
  }
  function stationByCode(code) {
    return stations.filter(function (s) { return s[7] && s[7].split(" ").indexOf(code) >= 0; })[0];
  }
  /** The code box follows the station chosen from the list. */
  function showStationCode() {
    if (!stationCode) return;
    var s = stations.filter(function (x) { return String(x[0]) === station.value; })[0];
    var codes = s && s[7] ? s[7].split(" ") : [];
    if (codes.indexOf(stationCode.value) < 0) stationCode.value = codes[0] || "";
    sayCode("");
  }
  function useStationCode() {
    var typed = stationCode.value.trim();
    if (!typed) { sayCode(""); return; }
    if (!/^\d{3,5}$/.test(typed)) { sayCode("A station code is five digits, for example 04086.", true); return; }
    var code = ("00000" + typed).slice(-5);
    var s = stationByCode(code);
    stationCode.value = code;
    if (!s) { sayCode("Code " + code + " is not in the code list. Choose the station from the list below.", true); return; }
    if (region.value !== String(s[1])) {
      region.value = String(s[1]);
      region.dispatchEvent(new Event("change", { bubbles: true }));
    }
    station.value = String(s[0]);
    newStation.value = "";
    filledNow.add(region); filledNow.add(station);
    station.dispatchEvent(new Event("change", { bubbles: true }));
    stationCode.value = code;
    sayCode(s[3]);
  }
  if (stationCode) stationCode.addEventListener("change", useStationCode);
  showNewStation(false);

  var initialStation = station.value;
  station.disabled = true;
  fetch("/api/locations.json", { credentials: "same-origin" }).then(function (r) {
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }).then(function (payload) {
    stations = payload.stations;
    station.disabled = false;
    refreshStations(initialStation);
    if (stationCode && stationCode.value && !station.value) useStationCode();
  }).catch(function (e) {
    console.error(e);
    station.disabled = false;
  });

  // ---- Repeating rows (vehicles, passengers, pedestrians) ----------------------------
  // "4 No. of vehicles involved" and the vehicle sections are kept in step:
  // changing the number adds/removes sections; adding/removing sections updates it.
  var numVehicles = $("num_vehicles");
  var MAX_VEHICLES = 30;

  function isDeleted(card) {
    var del = card.querySelector('input[name$="-DELETE"]');
    return !!(del && del.checked);
  }
  function vehicleCards() {
    return Array.prototype.slice.call(document.querySelectorAll("#vehicles-rows .vehicle"));
  }
  function activeVehicles() {
    return vehicleCards().filter(function (c) { return !isDeleted(c); });
  }
  function hasDetails(card) {
    return Array.prototype.some.call(card.querySelectorAll("input, select, textarea"), function (el) {
      if (el.type === "hidden" || el.type === "checkbox" || /-vehicle_no$/.test(el.name)) return false;
      return el.value !== "";
    });
  }

  function renumberVehicles() {
    var n = 0;
    vehicleCards().forEach(function (card) {
      var title = card.querySelector("h3 span");
      var vno = card.querySelector('[name$="-vehicle_no"]');
      if (isDeleted(card)) {
        title.textContent = "Vehicle (will be deleted when saved)";
        card.style.opacity = 0.55;
        return;
      }
      n += 1;
      title.textContent = "Vehicle " + n;
      card.style.opacity = "";
      if (vno) vno.value = n;
    });
    if (numVehicles) numVehicles.value = n || "";
  }

  function addRow(prefix) {
    var total = form.querySelector('[name="' + prefix + '-TOTAL_FORMS"]');
    var idx = Number(total.value);
    var html = document.getElementById(prefix + "-empty").innerHTML.replace(/__prefix__/g, idx);
    var holder = document.createElement(prefix === "vehicles" ? "div" : "tbody");
    holder.innerHTML = html.trim();
    var row = holder.firstElementChild;
    document.getElementById(prefix + "-rows").appendChild(row);
    total.value = idx + 1;
    // Passenger / pedestrian of a one-vehicle accident: 46/52 Veh no. is 1.
    if (prefix === "vehicles" && typeof numCasualties !== "undefined" && numCasualties && numCasualties.value === "0") {
      var inj = row.querySelector('[name$="-driver_injury"]');
      if (inj) inj.value = "4";
    }
    var vno = prefix !== "vehicles" && row.querySelector('[name$="-vehicle_no"]');
    if (vno && !vno.value && activeVehicles().length === 1) vno.value = 1;
    return row;
  }

  /** Make the number of vehicle sections equal to `wanted`. */
  function syncVehicles(wanted) {
    var active = activeVehicles();
    if (wanted > MAX_VEHICLES) {
      alert("A report can have at most " + MAX_VEHICLES + " vehicles.");
      wanted = MAX_VEHICLES;
    }
    // Add sections (re-using any section that was marked for deletion first).
    vehicleCards().filter(isDeleted).forEach(function (card) {
      if (activeVehicles().length < wanted) card.querySelector('input[name$="-DELETE"]').checked = false;
    });
    while (activeVehicles().length < wanted) addRow("vehicles");
    // Remove sections from the end.
    active = activeVehicles();
    var extra = active.slice(wanted);
    if (extra.length) {
      var withData = extra.filter(hasDetails);
      if (withData.length && !confirm("Remove " + extra.map(function (c) {
        return c.querySelector("h3 span").textContent; }).join(", ") +
        "? Details already entered for " + (withData.length === 1 ? "it" : "them") + " will be lost.")) {
        renumberVehicles();               // cancelled: put the number back
        return;
      }
      extra.forEach(function (card) {
        var del = card.querySelector('input[name$="-DELETE"]');
        if (del) del.checked = true;      // saved vehicle: delete on save
        else card.remove();               // new section: just drop it
      });
      reindex("vehicles");
    }
    renumberVehicles();
  }

  if (numVehicles) {
    numVehicles.min = 1;
    numVehicles.max = MAX_VEHICLES;
    numVehicles.addEventListener("change", function () {
      var n = parseInt(numVehicles.value, 10);
      if (!n || n < 1) { renumberVehicles(); return; }   // blank/0: keep sections
      syncVehicles(n);
    });
  }

  document.querySelectorAll("[data-add]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var prefix = btn.dataset.add;
      if (prefix === "vehicles") {
        syncVehicles(activeVehicles().length + 1);
      } else {
        addRow(prefix);
      }
    });
  });
  form.addEventListener("change", function (ev) {
    if (/^vehicles-\d+-DELETE$/.test(ev.target.name || "")) renumberVehicles();
  });

  // After removing an unsaved row, re-index the remaining unsaved rows so the
  // formset indices stay contiguous (saved rows keep theirs; they use Delete).
  function reindex(prefix) {
    var initial = Number(form.querySelector('[name="' + prefix + '-INITIAL_FORMS"]').value);
    var re = new RegExp("^(id_)?" + prefix + "-\\d+-");
    var rows = Array.prototype.filter.call(
      document.getElementById(prefix + "-rows").children,
      function (r) { return r.querySelector("[data-remove]"); });
    rows.forEach(function (row, i) {
      var idx = initial + i;
      row.querySelectorAll("[name], [id], label[for]").forEach(function (el) {
        ["name", "id", "for"].forEach(function (attr) {
          var v = el.getAttribute(attr);
          if (v && re.test(v)) el.setAttribute(attr, v.replace(re, "$1" + prefix + "-" + idx + "-"));
        });
      });
    });
    form.querySelector('[name="' + prefix + '-TOTAL_FORMS"]').value = initial + rows.length;
  }

  form.addEventListener("click", function (ev) {
    if (ev.target.hasAttribute("data-remove")) {
      var row = ev.target.closest(".formrow");
      var prefix = row.parentElement.id.replace(/-rows$/, "");
      row.remove();
      reindex(prefix);
      renumberVehicles();
    }
  });
  // Prevent double-clicks on "Save report" / "Save anyway" creating the report twice.
  form.addEventListener("submit", function (ev) {
    var clicked = ev.submitter;
    setTimeout(function () {       // after the browser has captured the clicked button's value
      form.querySelectorAll('button[type="submit"]').forEach(function (b) { b.disabled = true; });
      if (clicked) clicked.textContent = "Saving...";
    }, 0);
  });

  // ---- Problem list after "Save report" (see checks.py) ------------------------------
  var summary = document.getElementById("check-summary");
  if (summary) {
    summary.scrollIntoView({ block: "start" });
    summary.focus({ preventScroll: true });
  }
  document.addEventListener("click", function (ev) {
    var link = ev.target.closest && ev.target.closest("[data-goto]");
    if (!link) return;
    ev.preventDefault();
    var target = document.getElementById(link.dataset.goto);
    if (!target) return;
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    var box = target.closest(".field, td, section") || target;
    box.classList.remove("flash");
    void box.offsetWidth;                       // restart the highlight animation
    box.classList.add("flash");
    if (target.focus) setTimeout(function () { target.focus({ preventScroll: true }); }, 350);
  });

  // ---- 5-7 Date -> 8 Day of week (codes as on the paper form) -----------------------
  var DOW = ["7 - Sunday", "1 - Monday", "2 - Tuesday", "3 - Wednesday", "4 - Thursday",
             "5 - Friday", "6 - Saturday"];
  var accDate = $("accident_date"), dow = $("day_of_week_display");
  function updateDayOfWeek() {
    var p = window.readDayMonthYear ? window.readDayMonthYear(accDate.value) : null;   // [y, m, d]
    dow.value = p ? DOW[new Date(p[0], p[1] - 1, p[2]).getDay()] : "";
  }
  if (accDate && dow) {
    accDate.addEventListener("change", updateDayOfWeek);
    accDate.addEventListener("input", updateDayOfWeek);
    updateDayOfWeek();
  }

  // On load: show at least the number of vehicles already entered (never fewer
  // sections than exist), and one section for a new report.
  var startCount = Math.max(parseInt(numVehicles && numVehicles.value, 10) || 0,
                            activeVehicles().length, 1);
  while (activeVehicles().length < Math.min(startCount, MAX_VEHICLES)) addRow("vehicles");
  renumberVehicles();

  // ---- Follow-up questions: shown only when the answer before them needs them --------
  // Each rule: the follow-up field(s), the question they depend on, and when to hide.
  // `fill` is the answer written into a hidden field (e.g. no shoulder -> 18 "No Shoulder").
  // A hidden field is emptied, so nothing is saved that the person cannot see - except
  // when the page opens with something already in it: then it stays visible.
  var REPORT_RULES = [
    { fields: ["bridge_river_name"], on: "road_description", hideUnless: ["5"] },          // 15 Bridge
    { fields: ["shoulder_condition"], on: "shoulder_type", hideIf: ["3"], fill: "4" },     // 17 No Shoulder
  ];
  var LICENCE = ["licence_no", "licence_place_of_issue", "licence_issue_date", "licence_expiry_date"];
  var DRIVER = ["registration_no", "registration_code", "driver_name", "driver_sex", "driver_age", "driver_nationality",
                "driver_injury", "driver_education", "licence_status", "drink_drugs"].concat(LICENCE);
  var VEHICLE_RULES = [
    { fields: DRIVER, on: "vehicle_type", hideIf: ["10"] },                                 // 29 Unknown
    { fields: ["registration_no", "registration_code", "licence_status"].concat(LICENCE), on: "vehicle_type", hideIf: ["8"] },  // Bicycle
    { fields: LICENCE, on: "licence_status", hideIf: ["4"] },                               // 42 Unlicensed
  ];

  function applyRules(rules, find, firstRun) {
    var hide = {}, all = {};                         // hide: field name -> value to leave in it
    rules.forEach(function (r) {
      r.fields.forEach(function (n) { all[n] = 1; });
      var q = find(r.on);
      if (!q) return;
      var off = r.hideIf ? r.hideIf.indexOf(q.value) >= 0 : r.hideUnless.indexOf(q.value) < 0;
      if (off) r.fields.forEach(function (n) { hide[n] = r.fill || ""; });
    });
    Object.keys(all).forEach(function (n) {
      var el = find(n);
      if (!el) return;
      var box = el.closest(".field");
      if (n in hide) {
        if (firstRun && el.value !== "" && el.value !== hide[n]) box.dataset.kept = "1";
        if (box.dataset.kept) return;                 // saved earlier: stays in view until the question changes
        if (box.hidden && el.value === hide[n]) return;
        el.value = hide[n];
        if (hide[n]) el.dataset.filled = "1";
        box.hidden = true;
      } else if (box.hidden) {
        if (el.dataset.filled) { el.value = ""; delete el.dataset.filled; }
        box.hidden = false;
        if (!firstRun) box.classList.add("follow-up");
      }
    });
  }

  function applyAllRules(firstRun) {
    applyRules(REPORT_RULES, $, firstRun);
    vehicleCards().forEach(function (card) {
      var first = firstRun || !card.dataset.ruled;
      card.dataset.ruled = "1";
      applyRules(VEHICLE_RULES, function (n) { return card.querySelector('[name$="-' + n + '"]'); }, first);
      var type = card.querySelector('[name$="-vehicle_type"]');
      var note = card.querySelector("[data-driver-note]");
      if (note && type) note.hidden = type.value !== "10";
    });
  }

  // ---- Passenger / pedestrian tables: "Was any ... killed or injured?" first ---------
  // Yes opens the table with one row; No closes it. Rows already there answer Yes.
  // Saved rows removed by No are marked for deletion and hidden until "Save report".
  function askBox(prefix) { return document.getElementById("ask-" + prefix); }
  function shownRows(prefix) {
    return Array.prototype.filter.call(document.getElementById(prefix + "-rows").children,
                                       function (r) { return !r.hidden; });
  }
  function showTables(firstRun) {
    ["passengers", "pedestrians"].forEach(function (prefix) {
      var ask = askBox(prefix), shown = shownRows(prefix);
      if (firstRun && shown.length) ask.value = "1";        // rows on the page when it opens
      var open = ask.value === "1";
      document.getElementById(prefix + "-rows").closest(".table-wrap").hidden = !open || !shown.length;
      form.querySelector('[data-add="' + prefix + '"]').hidden = !open;
    });
  }
  function rowHasDetails(row) {
    return Array.prototype.some.call(row.querySelectorAll("input, select"), function (el) {
      return el.type !== "hidden" && el.type !== "checkbox" && el.value !== "";
    });
  }
  function answerPeople(prefix) {
    var ask = askBox(prefix);
    var all = Array.prototype.slice.call(document.getElementById(prefix + "-rows").children);
    if (ask.value === "1") {
      all.forEach(function (row) {                  // Yes again: bring back rows hidden by No
        var del = row.querySelector('input[name$="-DELETE"]');
        if (row.hidden && del) { del.checked = false; row.hidden = false; }
      });
      if (!shownRows(prefix).length) addRow(prefix);
    } else if (shownRows(prefix).length) {
      var shown = shownRows(prefix);
      if (shown.some(rowHasDetails) && !confirm("Remove the " + shown.length + " " +
          prefix.replace(/s$/, "") + " row(s)? Details already entered will be lost.")) {
        ask.value = "1";
      } else {
        shown.forEach(function (row) {
          var del = row.querySelector('input[name$="-DELETE"]');
          if (del) { del.checked = true; row.hidden = true; } else row.remove();
        });
        reindex(prefix);
      }
    }
    showTables();
  }
  ["passengers", "pedestrians"].forEach(function (prefix) {
    askBox(prefix).addEventListener("change", function () { answerPeople(prefix); });
  });

  // ---- 10 Killed, 11 Injured, 12 Severity: typed, the rest filled in ---------------
  // With the number of casualties known, 10 Killed gives 11 Injured (the rest).
  // 12 Severity follows when it can only be one thing: 1 if anyone died, 4 if no one
  // was hurt; with only injured people it is 2 or 3, which the person chooses.
  var killed = $("killed"), injured = $("injured"), severity = $("severity");
  var numCasualties = $("num_casualties");
  function int(el) { var n = parseInt(el && el.value, 10); return isNaN(n) ? null : n; }
  function fitSeverity() {
    if (!severity) return;
    var k = int(killed) || 0, i = int(injured) || 0;
    if (k > 0) severity.value = "1";
    else if (i > 0) { if (severity.value === "1" || severity.value === "4") severity.value = ""; }
    else if (int(killed) !== null || int(injured) !== null) severity.value = "4";
  }
  /** No one was hurt: every driver not yet answered is 40 "4 - Uninjured". */
  function uninjuredDrivers() {
    activeVehicles().forEach(function (card) {
      var inj = card.querySelector('[name$="-driver_injury"]');
      if (inj && !inj.value) inj.value = "4";
    });
  }
  function fromCasualties() {
    var n = int(numCasualties);
    if (n !== null && killed && injured) {
      if (n === 0) { killed.value = 0; injured.value = 0; uninjuredDrivers(); }
      else if (int(killed) !== null && int(killed) <= n) injured.value = n - int(killed);
    }
    fitSeverity();
  }
  if (killed && injured) {
    killed.addEventListener("change", fromCasualties);
    injured.addEventListener("change", fitSeverity);
    if (numCasualties) numCasualties.addEventListener("change", fromCasualties);
  }

  // 25 "Hit Pedestrian": open a pedestrian row straight away if there is none.
  var collision = $("collision_type");
  if (collision) {
    collision.addEventListener("change", function () {
      if (collision.value === "9" && askBox("pedestrians").value !== "1") {
        askBox("pedestrians").value = "1";
        answerPeople("pedestrians");
      }
    });
  }

  // ---- 1 Report number typed the old way: "237/15" -> number 237, year 2015 ----------
  var repNo = $("report_number"), repYear = $("report_year");
  function fullYear(y) {
    y = Number(y);
    if (y >= 100) return y;
    return y <= new Date().getFullYear() % 100 + 1 ? 2000 + y : 1900 + y;
  }
  if (repNo && repYear) {
    repNo.addEventListener("change", function () {
      var m = /^(.*\S)\s*\/\s*(\d{2}|\d{4})$/.exec(repNo.value.trim());
      if (!m) return;
      repNo.value = m[1].trim();
      repYear.value = fullYear(m[2]);
      filledNow.add(repYear);
    });
    repYear.addEventListener("change", function () {
      if (/^\d{1,2}$/.test(repYear.value.trim())) repYear.value = fullYear(repYear.value);
    });
  }

  // ---- 60 Town/village code: the coding manual's towns for the chosen region ---------
  var townCode = $("town_code");
  var townCodes = JSON.parse((document.getElementById("town-codes") || {}).textContent || "{}");
  function refreshTownCodes() {
    if (!townCode) return;
    var keep = townCode.value;
    var extra = Array.prototype.filter.call(townCode.options, function (o) {
      return / \(not in the code list\)$/.test(o.text);           // a saved old value: keep it
    });
    var list = townCodes[region.value] || [];
    townCode.length = 1;
    townCode.options[0].text = region.value ? "Select..." : "Choose the region (2) first";
    list.forEach(function (c) { townCode.add(new Option(c[1], c[0])); });
    extra.forEach(function (o) { townCode.add(new Option(o.text, o.value)); });
    townCode.value = Array.prototype.some.call(townCode.options, function (o) { return o.value === keep; }) ? keep : "";
  }
  region.addEventListener("change", refreshTownCodes);
  refreshTownCodes();

  // ---- 30 Registration code: worked out from the number plate's region letters ------
  // Letters from the coding manual; G-series plates (GT, GN, GW, GE, GC...) are Greater Accra.
  // Motorbike plates "M-20-AS 1234" use the letters after the year.
  var PLATE = { AS: "1", BA: "2", CR: "3", ER: "4", GR: "5", NR: "6", UE: "7", UW: "8", VR: "9",
                WR: "10", GA: "11", GP: "11" };
  function plateCode(text) {
    var t = (text || "").toUpperCase().replace(/^M-?\d{2}-?/, "").replace(/[^A-Z0-9]/g, " ").trim();
    var m = /^([A-Z]{2})\b|^([A-Z]{2})\d/.exec(t);
    var letters = m && (m[1] || m[2]);
    if (!letters) return "";
    if (PLATE[letters]) return PLATE[letters];
    if (/^G[TNWECSBXM]$/.test(letters)) return "5";
    return "";
  }
  form.addEventListener("input", function (ev) {
    if (!/-registration_no$/.test(ev.target.name || "")) return;
    var card = ev.target.closest(".vehicle");
    var code = card && card.querySelector('[name$="-registration_code"]');
    if (!code || (code.value && !code.dataset.auto)) return;      // never overwrite a choice
    var guess = plateCode(ev.target.value);
    code.value = guess;
    if (guess) code.dataset.auto = "1"; else delete code.dataset.auto;
  });
  form.addEventListener("change", function (ev) {
    if (/-registration_code$/.test(ev.target.name || "")) delete ev.target.dataset.auto;
  });

  // ---- Fast entry: type the code, press Enter for the next box -----------------------
  // On a coded dropdown ("3 - Rain", "51 - ...", "0101 - Kumasi", "AS1 - ...") typing the
  // code picks that option, also codes of more than one digit. Enter never saves the
  // report: it moves to the next box that is shown (after the last one, to "Save report").
  var CODE_WAIT = 1500;           // ms between key presses before a new code is started
  function codeOf(opt) {
    var m = /^\s*([0-9A-Za-z]+)\s+-\s/.exec(opt.text);
    return m ? m[1].toUpperCase() : "";
  }
  function codeNoteFor(sel, text) {
    var box = sel.closest(".field, td") || sel.parentElement;
    var note = box.querySelector(".typed-code");
    if (!note) {
      note = document.createElement("p");
      note.className = "err typed-code";
      box.appendChild(note);
    }
    note.textContent = text;
    note.hidden = !text;
  }
  function pickCode(sel, typed) {
    var opts = Array.prototype.filter.call(sel.options, function (o) { return o.value !== "" && codeOf(o); });
    var hit = opts.filter(function (o) { return codeOf(o) === typed; })[0] ||
              opts.filter(function (o) { return codeOf(o).indexOf(typed) === 0; })[0];
    if (!hit) { codeNoteFor(sel, "No code " + typed + " in this list."); return; }
    codeNoteFor(sel, "");
    if (sel.value !== hit.value) {
      sel.value = hit.value;
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }
  form.addEventListener("keydown", function (ev) {
    var sel = ev.target;
    if (sel.tagName !== "SELECT" || ev.ctrlKey || ev.altKey || ev.metaKey) return;
    if (!Array.prototype.some.call(sel.options, codeOf)) return;      // e.g. Yes/No: browser default
    var now = Date.now();
    if (now - (sel._codeAt || 0) > CODE_WAIT) sel._code = "";
    if (/^[0-9A-Za-z]$/.test(ev.key)) {
      ev.preventDefault();
      sel._code = (sel._code || "") + ev.key.toUpperCase();
    } else if (ev.key === "Backspace" && sel._code) {
      ev.preventDefault();
      sel._code = sel._code.slice(0, -1);
      if (!sel._code) { codeNoteFor(sel, ""); return; }
    } else {
      return;
    }
    sel._codeAt = now;
    pickCode(sel, sel._code);
  });
  form.addEventListener("focusin", function (ev) {
    if (ev.target.tagName === "SELECT") ev.target._code = "";
  });

  function isShown(el) {
    return !el.disabled && !el.readOnly && el.tabIndex >= 0 && el.getClientRects().length > 0;
  }
  function entryBoxes() {
    return Array.prototype.filter.call(form.querySelectorAll("input, select, textarea"), function (el) {
      return !/^(hidden|checkbox|radio|file|submit|button)$/.test(el.type) && isShown(el);
    });
  }
  form.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" || ev.defaultPrevented || ev.shiftKey || ev.ctrlKey || ev.altKey) return;
    var el = ev.target;
    if (el.tagName === "TEXTAREA" || el.tagName === "BUTTON" || /^(submit|button|file)$/.test(el.type)) return;
    if (!/^(INPUT|SELECT)$/.test(el.tagName)) return;
    ev.preventDefault();                                   // never save the report from Enter
    if (el._checking) return;                              // still checking the last Enter
    // Boxes the answer fills in for you are skipped: "245/25" fills 1 Report year,
    // a station code fills 2 Region and 3 Police station. So note every box first.
    var before = new Map();
    entryBoxes().forEach(function (b) { before.set(b, b.value); });
    filledNow.clear();
    if (el.tagName === "SELECT") el._code = "";
    // Typed boxes (station code, number of vehicles) act on "change": run it now,
    // so the next box is worked out after any boxes it opens or fills.
    else if (/^(text|number|tel|search)$/.test(el.type)) el.dispatchEvent(new Event("change", { bubbles: true }));
    // A mistake in this box: Enter stays here until it is corrected (Tab or a click still
    // move on). First what the browser knows at once (number limits, an unreadable date),
    // then the same checks as "Save report" for this box. Reminders (amber) never hold.
    if (el.willValidate && !el.checkValidity()) {
      el.reportValidity();
      if (el.select && el.tagName === "INPUT") el.select();
      return;
    }
    el._checking = true;
    holdOnMistake(el).then(function (ok) {
      el._checking = false;
      if (ok) setTimeout(goNext, 0);     // after the change: follow-up boxes may have appeared
    });
    function goNext() {
      var boxes = entryBoxes();
      var next = null;
      for (var i = boxes.indexOf(el) + 1; i < boxes.length; i++) {
        var b = boxes[i];
        var filledForYou = filledNow.has(b) ||
                           (before.has(b) && b.value !== "" && b.value !== before.get(b));
        if (!filledForYou) { next = b; break; }
      }
      if (!next) next = form.querySelector('.sticky-actions button[type="submit"]');
      if (!next) return;
      next.focus({ preventScroll: true });
      keepInView(next, true);
      if (next.select && next.tagName === "INPUT" && /^(text|number|search|tel)$/.test(next.type)) next.select();
    }
  });

  /** Resolves true to move on, false when this box has a mistake (shown under it).
   *  One press of Enter is always enough: the answer is normally ready because the form
   *  is checked while typing; if it is not back within half a second, Enter moves on
   *  (the mistake still shows in red when it arrives, and "Save report" refuses it). */
  function holdOnMistake(el) {
    if (!el.id) return Promise.resolve(true);
    var sig = formSig();
    if (lastCheck && lastCheck.sig === sig) return Promise.resolve(decide(lastCheck.d));
    var soon = new Promise(function (done) { setTimeout(function () { done(null); }, 500); });
    return Promise.race([checkNow(), soon]).then(decide);

    function decide(d) {
      if (!d) return true;                                   // no answer yet: never trap the person
      var mine = d.problems.filter(function (p) { return p.anchor === el.id; });
      if (!mine.length) return true;
      changedBoxes.add(el);
      showLive(d.problems, d.warnings);
      el.focus({ preventScroll: true });
      keepInView(el, false);
      if (el.select && el.tagName === "INPUT") el.select();
      var box = el.closest(".field, td");
      if (box) { box.classList.remove("flash"); void box.offsetWidth; box.classList.add("flash"); }
      return false;
    }
  }

  // ---- Keep the box being filled in the middle of the screen -------------------------
  // While entering (Enter, Tab or a click), the page scrolls so the box is never hidden
  // under the top bar or the "Save report" bar, nor stuck at the bottom edge.
  function keepInView(el, always) {
    if (!el.getBoundingClientRect || el.closest(".sticky-actions")) return;
    var r = el.getBoundingClientRect(), h = window.innerHeight;
    if (always ? (r.top < h * 0.25 || r.bottom > h * 0.6) : (r.top < 90 || r.bottom > h - 120)) {
      el.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }
  form.addEventListener("focusin", function (ev) {
    var el = ev.target;
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) && el.type !== "hidden") keepInView(el, false);
  });

  // ---- No. of casualties: how many of them are entered so far ------------------------
  var casualtyNote = null;
  /** The people entered below: [{who, sev}] with sev 1 Fatal, 2 Hospitalised, 3/9 injured. */
  function peopleEntered() {
    var out = [];
    activeVehicles().forEach(function (card, i) {
      var v = Number(card.querySelector('[name$="-driver_injury"]').value);
      if (v >= 1 && v <= 3) out.push({ who: "driver", sev: v });
    });
    ["passengers", "pedestrians"].forEach(function (prefix) {
      Array.prototype.forEach.call(document.getElementById(prefix + "-rows").children, function (row) {
        if (row.hidden || isDeleted(row)) return;
        var v = Number(row.querySelector('[name$="-severity"]').value);
        if (v) out.push({ who: prefix.replace(/s$/, ""), sev: v });
      });
    });
    return out;
  }
  var peopleNote = null;
  function showPeopleEntered() {
    if (!killed || !injured) return;
    if (!peopleNote) {
      peopleNote = document.createElement("p");
      peopleNote.className = "people-note";
      killed.closest(".fields").appendChild(peopleNote);
    }
    var k = int(killed) || 0, i = int(injured) || 0, people = peopleEntered();
    var dead = people.filter(function (x) { return x.sev === 1; }).length, hurt = people.length - dead;
    var count = function (who) { return people.filter(function (x) { return x.who === who; }).length; };
    if (!k && !i && !people.length) { peopleNote.hidden = true; return; }
    peopleNote.hidden = false;
    var text = "Entered below: " + dead + " killed, " + hurt + " injured (" + count("driver") + " driver" +
               (count("driver") === 1 ? "" : "s") + ", " + count("passenger") + " passenger" +
               (count("passenger") === 1 ? "" : "s") + ", " + count("pedestrian") + " pedestrian" +
               (count("pedestrian") === 1 ? "" : "s") + ").";
    var cls = "people-note muted";
    if (dead > k || hurt > i) {
      cls = "people-note err";
      text += " That is more than 10-11 say: check 10 and 11, or the severity of the people below.";
    } else if (dead < k || hurt < i) {
      text += " Still to enter: " + (k - dead) + " killed, " + (i - hurt) + " injured" +
              " (drivers in their vehicle section, 40 Driver injury).";
    } else {
      cls = "people-note ok-note";
      text += " Everyone in 10-11 is entered.";
    }
    peopleNote.className = cls;
    peopleNote.textContent = text;
  }

  function showCasualtyCount() {
    showPeopleEntered();
    if (!numCasualties || !killed || !injured) return;
    if (!casualtyNote) {
      casualtyNote = document.createElement("p");
      numCasualties.closest(".field").appendChild(casualtyNote);
    }
    var wanted = parseInt(numCasualties.value, 10);
    var k = int(killed), i = int(injured), sum = (k || 0) + (i || 0);
    casualtyNote.hidden = isNaN(wanted) || (k === null && i === null);
    casualtyNote.className = sum === wanted ? "ok-note" : "err";
    casualtyNote.textContent = sum === wanted ? "10 Killed and 11 Injured add up to " + wanted + "." :
      "10 Killed (" + (k || 0) + ") and 11 Injured (" + (i || 0) + ") add up to " + sum + ", not " + wanted + ".";
  }

  function refresh(firstRun) {
    applyAllRules(firstRun === true);
    showTables(firstRun === true);
    showCasualtyCount();
  }
  form.addEventListener("change", function (ev) {
    // The question a follow-up depends on was changed: saved follow-ups may now be hidden.
    if (/(road_description|shoulder_type|vehicle_type|licence_status)$/.test(ev.target.name || "")) {
      var card = ev.target.closest(".vehicle");
      (card || form).querySelectorAll(".field[data-kept]").forEach(function (box) {
        if (card || !box.closest(".vehicle")) box.removeAttribute("data-kept");
      });
    }
    refresh();
  });
  form.addEventListener("input", refresh);
  form.addEventListener("click", function () { setTimeout(refresh, 0); });   // add / remove rows
  refresh(true);

  // ---- Mistakes pointed out straight away ---------------------------------------------
  // After each change the form is sent to /accidents/check/ (the same checks as "Save
  // report", nothing is saved) and each problem is shown under its box: red = must be
  // fixed, amber = please check. Only boxes the person has reached are marked, so a new
  // report is not covered in "not filled in" notes before it is typed.
  var checkUrl = form.dataset.pk ? "/accidents/" + form.dataset.pk + "/check/" : "/accidents/check/";
  var reached = form.dataset.fresh ? null : "all";   // a report already filled in: everything
  var changedBoxes = new Set(), checkTimer = null, checkSeq = 0, firstLiveCheck = true;
  form.addEventListener("focusin", function (ev) {
    var el = ev.target;
    if (reached === "all" || !/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return;
    if (!reached || (reached.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) reached = el;
  });
  function isReached(el) {
    if (reached === "all" || changedBoxes.has(el)) return true;
    if (!reached) return false;
    if (el.tagName === "SECTION") return el.contains(reached) || !!(el.compareDocumentPosition(reached) & Node.DOCUMENT_POSITION_FOLLOWING);
    return !!(reached.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_PRECEDING);
  }
  function showLive(problems, warnings) {
    if (firstLiveCheck) {
      // The notes printed by the last "Save report" are replaced by the live ones.
      form.querySelectorAll(".server-err").forEach(function (p) { p.remove(); });
      form.querySelectorAll(".has-err").forEach(function (b) { b.classList.remove("has-err"); });
      firstLiveCheck = false;
    }
    form.querySelectorAll(".live-msg").forEach(function (p) { p.remove(); });
    form.querySelectorAll(".live-bad, .live-warn").forEach(function (b) { b.classList.remove("live-bad", "live-warn"); });
    [[problems, "err"], [warnings, "warn"]].forEach(function (pair) {
      pair[0].forEach(function (p) {
        var el = p.anchor && document.getElementById(p.anchor);
        if (!el || !isReached(el)) return;
        var box = el.tagName === "SECTION" ? el : (el.closest(".field, td") || el.parentElement);
        if (!box || box.hidden) return;
        var note = document.createElement("p");
        note.className = "live-msg " + pair[1];
        note.textContent = p.msg;
        if (el.tagName === "SECTION") {
          var head = el.querySelector(".card-head, h2");
          head.parentNode.insertBefore(note, head.nextSibling);
        } else {
          box.appendChild(note);
        }
        box.classList.add(pair[1] === "err" ? "live-bad" : "live-warn");
      });
    });
  }
  // The last answer and the form as it was when asked: an answer for the form exactly as
  // it is now is used at once; the same question is never sent twice at the same time.
  var lastCheck = null, inflight = null;
  function formSig() {
    var parts = [];
    new FormData(form).forEach(function (v, k) { if (typeof v === "string") parts.push(k + "=" + v); });
    return parts.join("&");
  }
  /** Check the form now; resolves to {problems, warnings}, or null if no answer in 4 s. */
  function checkNow() {
    clearTimeout(checkTimer);
    var sig = formSig();
    if (inflight && inflight.sig === sig) return inflight.promise;
    var mine = ++checkSeq;
    var data = new FormData(form);
    ["scene_sketch", "site_sketch"].forEach(function (n) { data.delete(n); });   // no uploads
    var asked = fetch(checkUrl, { method: "POST", body: data, credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (d) lastCheck = { sig: sig, d: d };
        if (d && mine === checkSeq) showLive(d.problems, d.warnings);
        if (inflight && inflight.sig === sig) inflight = null;
        return d;
      })
      .catch(function () { if (inflight && inflight.sig === sig) inflight = null; return null; });
    inflight = { sig: sig, promise: asked };
    var late = new Promise(function (done) { setTimeout(function () { done(null); }, 4000); });
    return Promise.race([asked, late]);
  }
  function runCheck() { checkNow(); }
  function scheduleCheck(ev) {
    if (ev && ev.target) changedBoxes.add(ev.target);
    clearTimeout(checkTimer);
    checkTimer = setTimeout(runCheck, 500);
  }
  form.addEventListener("change", scheduleCheck);
  // While typing too, so the answer is usually back before Enter is pressed.
  form.addEventListener("input", function (ev) {
    if (!/^(INPUT|TEXTAREA)$/.test(ev.target.tagName)) return;
    clearTimeout(checkTimer);
    checkTimer = setTimeout(runCheck, 300);
  });
  form.addEventListener("click", function (ev) {            // rows added or removed
    if (ev.target.closest("[data-add], [data-remove]")) scheduleCheck();
  });
  // Moving on from a box is enough to be told it was skipped (e.g. 9 Time left empty).
  form.addEventListener("focusout", function (ev) {
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(ev.target.tagName)) scheduleCheck();
  });

  // ---- Already entered? Report number + year + station are checked as soon as typed ---
  var dupNote = null, dupAsked = "";
  function checkDuplicate() {
    if (!repNo || !repYear) return;
    var q = "number=" + encodeURIComponent(repNo.value.trim()) + "&year=" + encodeURIComponent(repYear.value) +
            "&station=" + encodeURIComponent(station.value) + "&region=" + encodeURIComponent(region.value) +
            "&exclude=" + encodeURIComponent(form.dataset.pk || "");
    if (!repNo.value.trim() || !/^\d{4}$/.test(repYear.value) || q === dupAsked) return;
    dupAsked = q;
    fetch("/api/report-check.json?" + q, { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : { reports: [] }; })
      .then(function (d) {
        if (q !== dupAsked) return;
        if (!dupNote) {
          dupNote = document.createElement("div");
          dupNote.className = "msg warning dup-note";
          repNo.closest(".field").appendChild(dupNote);
        }
        dupNote.hidden = !d.reports.length;
        dupNote.innerHTML = "";
        if (!d.reports.length) return;
        dupNote.appendChild(document.createTextNode("Already entered? "));
        d.reports.forEach(function (a, i) {
          var link = document.createElement("a");
          link.href = a.url; link.target = "_blank";
          link.textContent = "Report " + a.ref + " (" + a.date + (a.station ? ", " + a.station : "") + ")";
          if (i) dupNote.appendChild(document.createTextNode(", "));
          dupNote.appendChild(link);
        });
        dupNote.appendChild(document.createTextNode(" has the same number. Check it before typing this one."));
      }).catch(function () {});
  }
  [repNo, repYear, station].forEach(function (el) { if (el) el.addEventListener("change", checkDuplicate); });
  // The station list is filled in after the page opens: check once it is there.
  setTimeout(checkDuplicate, 1500);

  // ---- A new report being typed is kept in this browser until it is saved -------------
  // If the page is closed, the computer restarts or the save fails, the person is offered
  // the report back. Only new reports; sketches (files) cannot be kept.
  var DRAFT_KEY = "brri-draft-new-report";
  var drafting = !form.dataset.pk;
  function readDraft() {
    try { return JSON.parse(localStorage.getItem(DRAFT_KEY) || "null"); } catch (e) { return null; }
  }
  function dropDraft() { try { localStorage.removeItem(DRAFT_KEY); } catch (e) {} }
  var draftTimer = null;
  function saveDraft() {
    if (!drafting) return;
    clearTimeout(draftTimer);
    draftTimer = setTimeout(function () {
      var values = {};
      Array.prototype.forEach.call(form.elements, function (el) {
        if (!el.name || el.type === "file" || el.name === "csrfmiddlewaretoken" || /_FORMS$/.test(el.name)) return;
        values[el.name] = el.type === "checkbox" ? el.checked : el.value;
      });
      var rows = {};
      ["vehicles", "passengers", "pedestrians"].forEach(function (p) {
        rows[p] = Number(form.querySelector('[name="' + p + '-TOTAL_FORMS"]').value);
      });
      var ref = (repNo && repNo.value.trim()) ? repNo.value.trim() + "/" + (repYear ? repYear.value : "") : "";
      try {
        localStorage.setItem(DRAFT_KEY, JSON.stringify({ at: Date.now(), ref: ref, rows: rows, values: values }));
      } catch (e) {}
    }, 600);
  }
  function restoreDraft(d) {
    if (d.rows.vehicles) syncVehicles(Math.min(d.rows.vehicles, MAX_VEHICLES));
    ["passengers", "pedestrians"].forEach(function (p) {
      var total = form.querySelector('[name="' + p + '-TOTAL_FORMS"]');
      while (Number(total.value) < (d.rows[p] || 0)) addRow(p);
    });
    var later = [];
    Object.keys(d.values).forEach(function (name) {
      var el = form.querySelector('[name="' + name + '"]');
      if (!el) return;
      if (el.type === "checkbox") el.checked = !!d.values[name];
      else if (name === "police_station") later.push([el, d.values[name]]);   // after the region's list
      else el.value = d.values[name];
    });
    region.dispatchEvent(new Event("change", { bubbles: true }));
    later.forEach(function (x) { x[0].value = x[1]; x[0].dispatchEvent(new Event("change", { bubbles: true })); });
    ["x_coordinate", "accident_date", "num_casualties"].forEach(function (n) {
      var el = $(n);
      if (el && el.value) el.dispatchEvent(new Event("change", { bubbles: true }));
    });
    renumberVehicles();
    refresh(true);
  }
  var offer = document.getElementById("draft-offer");
  var pendingDraft = form.dataset.fresh ? readDraft() : null;
  if (pendingDraft && !(pendingDraft.values && Object.keys(pendingDraft.values).length)) pendingDraft = null;
  if (drafting) {
    form.addEventListener("input", saveDraft);
    form.addEventListener("change", saveDraft);
    form.addEventListener("submit", function () {
      // Saved: forget the draft. If the save finds problems the page comes back filled in,
      // and the draft is kept again from the next change.
      clearTimeout(draftTimer);
      dropDraft();
    });
  }

  // ---- New report: ask the number of vehicles and casualties first ------------------
  var fq = document.getElementById("first-questions");
  if (fq && fq.showModal && pendingDraft && offer) {
    // An unsaved report: the pop-up offers it back first (above the two questions).
    var when = new Date(pendingDraft.at);
    document.getElementById("draft-text").textContent = "You have a report that was not saved" +
      (pendingDraft.ref ? " (report " + pendingDraft.ref + ")" : "") + ", last changed " +
      when.toLocaleDateString("en-GB") + " " + when.toTimeString().slice(0, 5) + ".";
    offer.hidden = false;
    document.getElementById("draft-continue").addEventListener("click", function () {
      offer.hidden = true;
      fq.close();                       // the report's own numbers come back with it
      restoreDraft(pendingDraft);
      if (repNo) repNo.focus();
    });
    document.getElementById("draft-discard").addEventListener("click", function () {
      offer.hidden = true;
      dropDraft();
      document.getElementById("fq-vehicles").focus();
    });
  }
  if (fq && fq.showModal) {
    var fqVeh = document.getElementById("fq-vehicles"), fqCas = document.getElementById("fq-casualties");
    var fqErr = document.getElementById("fq-err");
    var startAt = function () {
      var first = $("report_number");
      if (first) first.focus();
    };
    document.getElementById("fq-form").addEventListener("submit", function (ev) {
      var v = parseInt(fqVeh.value, 10), c = parseInt(fqCas.value, 10);
      var bad = !(v >= 1 && v <= MAX_VEHICLES) ? "Type the number of vehicles (1 to " + MAX_VEHICLES + ")." :
                !(c >= 0) ? "Type the number of people killed or injured (0 if none)." : "";
      if (bad) { ev.preventDefault(); fqErr.textContent = bad; fqErr.hidden = false; return; }
      if (numVehicles) { numVehicles.value = v; syncVehicles(v); }
      if (numCasualties) { numCasualties.value = c; fromCasualties(); }
      // Answered here: Enter and Tab go past 4 No. of vehicles and No. of casualties
      // (they can still be clicked and changed).
      [numVehicles, numCasualties].forEach(function (el) { if (el) el.tabIndex = -1; });
      if (c === 0) {
        ["passengers", "pedestrians"].forEach(function (p) { askBox(p).value = "2"; });
        uninjuredDrivers();
      }
      refresh();
    });
    // Enter in the first box moves to the second instead of starting.
    fqVeh.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); fqCas.focus(); fqCas.select(); }
    });
    document.getElementById("fq-skip").addEventListener("click", function () { fq.close(); });
    fq.addEventListener("close", startAt);
    fq.showModal();
    if (pendingDraft && offer) document.getElementById("draft-continue").focus(); else fqVeh.focus();
  }
})();
