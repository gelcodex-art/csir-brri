/*
 * Date boxes (.datebox): typed as day/month/year. Accepted: 18/12/2025, 18-12-25,
 * 18 12 2025, and the digits alone, 181225 or 18122025. On leaving the box the date is
 * written as 18/12/2025. The calendar button opens the browser's date picker and writes
 * the chosen day back in that format. Same rules as analysis.parse_date on the server.
 */
(function () {
  "use strict";
  function two(n) { return (n < 10 ? "0" : "") + n; }
  function fullYear(y, digits) {
    if (digits === 4) return y;
    return y <= new Date().getFullYear() % 100 + 1 ? 2000 + y : 1900 + y;
  }
  /** -> [year, month, day] or null */
  function read(text) {
    text = (text || "").trim();
    var m = /^(\d{1,2})[\/.\- ](\d{1,2})[\/.\- ](\d{4}|\d{2})$/.exec(text) ||
            /^(\d{2})(\d{2})(\d{4}|\d{2})$/.exec(text) ||
            /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
    if (!m) return null;
    var d, mo, y;
    if (m[1].length === 4) { y = +m[1]; mo = +m[2]; d = +m[3]; }
    else { d = +m[1]; mo = +m[2]; y = fullYear(+m[3], m[3].length); }
    var real = new Date(y, mo - 1, d);
    return real.getFullYear() === y && real.getMonth() === mo - 1 && real.getDate() === d ? [y, mo, d] : null;
  }
  window.readDayMonthYear = read;

  function setUp() {
    document.querySelectorAll(".datebox").forEach(function (box) {
      var text = box.querySelector("input.inp, input[type=text]"), native = box.querySelector(".cal-native");
      if (!text || box.dataset.ready) return;
      box.dataset.ready = "1";
      if (text.dataset.min) native.min = text.dataset.min;
      if (text.dataset.max) native.max = text.dataset.max;
      function tidy() {
        var v = read(text.value);
        if (v) text.value = two(v[2]) + "/" + two(v[1]) + "/" + v[0];
        text.setCustomValidity(v || !text.value.trim() ? "" :
          "Type the date as day/month/year, for example 18/12/2025 or 181225.");
      }
      text.addEventListener("change", tidy);
      text.addEventListener("input", function () { text.setCustomValidity(""); });
      box.querySelector(".cal").addEventListener("click", function () {
        var v = read(text.value);
        native.value = v ? v[0] + "-" + two(v[1]) + "-" + two(v[2]) : "";
        if (native.showPicker) native.showPicker(); else native.focus();
      });
      native.addEventListener("change", function () {
        var p = native.value.split("-");
        if (p.length === 3) {
          text.value = p[2] + "/" + p[1] + "/" + p[0];
          text.dispatchEvent(new Event("change", { bubbles: true }));
        }
      });
      tidy();
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", setUp);
  else setUp();
})();
