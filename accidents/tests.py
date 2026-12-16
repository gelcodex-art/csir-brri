import os
import uuid

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings

from .models import Accident, District, PoliceStation, Region, Town


def full_account(username, rights=None, **kwargs):
    """An account with the given rights (default: submit, approve and analysis)."""
    from . import access
    user = User.objects.create_user(username, **kwargs)
    access.set_rights(user, list(access.LABELS) if rights is None else rights)
    return user


def mgmt(prefix, total=0, initial=0):
    return {f"{prefix}-TOTAL_FORMS": str(total), f"{prefix}-INITIAL_FORMS": str(initial),
            f"{prefix}-MIN_NUM_FORMS": "0", f"{prefix}-MAX_NUM_FORMS": "1000"}


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class AccidentFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_locations", stdout=open("nul" if __import__("os").name == "nt" else "/dev/null", "w"))
        cls.user = full_account("analyst", password="pw-12345-test")
        cls.region = Region.objects.get(name="Ashanti")
        cls.district = District.objects.get(region=cls.region)
        cls.town = Town.objects.get(district=cls.district)

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.client.login(username="analyst", password="pw-12345-test")

    def payload(self, **extra):
        data = {
            "client_uuid": str(uuid.uuid4()),
            "report_number": "123", "report_year": "2026",
            "region": self.region.pk, "district": self.district.pk, "town": self.town.pk,
            "road_name": "Kumasi-Accra Rd", "accident_time": "18:30",
            "accident_date": "2026-11-02",
            # 1 killed (passenger, 49=1) and 1 injured (driver of vehicle 1, 40=2) -> severity 1.
            "killed": "1", "injured": "1", "severity": "1", "weather": "3", "collision_type": "1",
            "light_conditions": "1",
            "confirm_warnings": "1",   # most tests are not about the reminders (see check tests)
            "latitude": "6.690000", "longitude": "-1.620000",
            **mgmt("vehicles", 2), **mgmt("passengers", 1), **mgmt("pedestrians", 0),
            "vehicles-0-vehicle_no": "1", "vehicles-0-vehicle_type": "5", "vehicles-0-driver_error": "4",
            "vehicles-0-driver_injury": "2",
            "vehicles-1-vehicle_no": "2", "vehicles-1-vehicle_type": "1",
            "passengers-0-vehicle_no": "1", "passengers-0-severity": "1", "passengers-0-position": "4",
        }
        data.update(extra)
        return data

    def edit_payload(self, a, **extra):
        """POST data for editing saved report `a`, as the edit page would send it."""
        data = {k: v for k, v in self.payload().items() if not k.startswith(("vehicles-", "passengers-"))}
        vehicles = list(a.vehicles.order_by("vehicle_no"))
        passengers = list(a.passengers.all())
        data.update(mgmt("vehicles", len(vehicles), len(vehicles)))
        data.update(mgmt("passengers", len(passengers), len(passengers)))
        for i, v in enumerate(vehicles):
            data.update({f"vehicles-{i}-id": v.pk, f"vehicles-{i}-vehicle_no": v.vehicle_no,
                         f"vehicles-{i}-vehicle_type": v.vehicle_type or "",
                         f"vehicles-{i}-driver_injury": v.driver_injury or ""})
        for i, p in enumerate(passengers):
            data.update({f"passengers-{i}-id": p.pk, f"passengers-{i}-vehicle_no": p.vehicle_no or "",
                         f"passengers-{i}-severity": p.severity or "",
                         f"passengers-{i}-position": p.position or ""})
        data["num_vehicles"] = len(vehicles)
        data.update(extra)
        return data

    def test_login_required(self):
        self.client.logout()
        self.assertEqual(self.client.get("/").status_code, 302)
        r = self.client.post("/accidents/new/", self.payload())
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Accident.objects.count(), 0)

    def test_form_renders(self):
        r = self.client.get("/accidents/new/")
        self.assertContains(r, "13 Weather")
        # District and town are not asked: the district comes from the map pin.
        for gone in ('id="id_district"', 'id="id_town"', 'id="town-search"'):
            self.assertNotContains(r, gone)
        for there in ('id="pick-map"', 'id="id_latitude"', 'id="id_site_location_text"', "picker.js"):
            self.assertContains(r, there)

    # ---- Codes from the BRRI coding manual -------------------------------------------
    def test_manual_codes_on_the_form(self):
        page = self.client.get("/accidents/new/").content.decode()
        self.assertIn('<optgroup label="5 - Same direction (rear end)">', page)
        self.assertIn("51 - Vehicle moves into vehicle ahead", page)
        self.assertIn("AS1 - Kumasi", page)                      # 43 Place of issue
        self.assertIn("1 - AS - Ashanti", page)                  # 30 Registration code
        self.assertIn("4 - Europe/North America", page)          # 39 Nationality
        self.assertIn('"0126", "0126 - Asokore Mampong"', page)  # 60 list for the page script
        self.client.post("/accidents/new/", self.payload(**{
            "collision_code": "51", "town_code": "0101", "vehicles-0-licence_place_of_issue": "AS1",
            "vehicles-0-registration_code": "1", "vehicles-0-driver_nationality": "1"}))
        a = Accident.objects.get()
        v = a.vehicles.get(vehicle_no=1)
        self.assertEqual((a.collision_code, a.town_code), ("51", "0101"))
        self.assertEqual((v.licence_place_of_issue, v.registration_code, v.driver_nationality), ("AS1", 1, 1))
        detail = self.client.get(f"/accidents/{a.pk}/")
        self.assertContains(detail, "51 - Vehicle moves into vehicle ahead")
        self.assertContains(detail, "0101 - Kumasi")
        edit = self.client.get(f"/accidents/{a.pk}/edit/")
        self.assertContains(edit, '<option value="0101" selected>0101 - Kumasi</option>')

    def test_town_code_must_belong_to_the_region(self):
        r = self.client.post("/accidents/new/", self.payload(town_code="0501"))   # Accra, not Ashanti
        self.assertIn("town_code", r.context["form"].errors)
        self.assertEqual(Accident.objects.count(), 0)

    def test_old_values_not_in_the_manual_are_kept(self):
        self.client.post("/accidents/new/", self.payload())
        a = Accident.objects.get()
        Accident.objects.filter(pk=a.pk).update(town_code="0199")
        a.vehicles.filter(vehicle_no=1).update(licence_place_of_issue="Hamburg")
        page = self.client.get(f"/accidents/{a.pk}/edit/").content.decode()
        self.assertIn("0199 (not in the code list)", page)
        self.assertIn("Hamburg (not in the code list)", page)
        data = self.edit_payload(a)
        data.update({"town_code": "0199", "vehicles-0-licence_place_of_issue": "Hamburg"})
        r = self.client.post(f"/accidents/{a.pk}/edit/", data)
        self.assertEqual(r.status_code, 302, r.context and r.context["problems"])
        a.refresh_from_db()
        self.assertEqual(a.town_code, "0199")
        self.assertEqual(a.vehicles.get(vehicle_no=1).licence_place_of_issue, "Hamburg")

    def test_pedestrian_code_needs_hit_pedestrian(self):
        data = self.payload(collision_code="11", collision_type="1")
        del data["confirm_warnings"]
        r = self.client.post("/accidents/new/", data)
        self.assertContains(r, "28 Collision code 11 is a pedestrian accident")

    def test_new_report_starts_at_the_last_station(self):
        st = PoliceStation.objects.create(region=self.region, name="Alpha Police Station")
        r = self.client.get("/accidents/new/")
        self.assertEqual(r.context["form"]["region"].value(), None)
        self.client.post("/accidents/new/", self.payload(police_station=st.pk, report_year="2024",
                                                         accident_date="2024-05-01"))
        form = self.client.get("/accidents/new/").context["form"]
        self.assertEqual((form["region"].value(), form["police_station"].value(), form["report_year"].value()),
                         (self.region.pk, st.pk, 2024))

    def test_numbers_must_be_believable(self):
        def problems(**extra):
            return [p["msg"] for p in self.client.post("/accidents/check/", self.payload(**extra)).json()["problems"]]
        self.assertIn("Vehicle 1: 38 Age: Must be between 10 and 100.",
                      problems(**{"vehicles-0-driver_age": "7"}))
        self.assertTrue(any("38 Age: Must be between 10 and 100" in m for m in problems(**{"vehicles-0-driver_age": "130"})))
        self.assertFalse(any("Age" in m for m in problems(**{"vehicles-0-driver_age": "45"})))
        self.assertTrue(any("48 Age: Must be between 0 and 110" in m
                            for m in problems(**{"passengers-0-age": "140"})))
        self.assertTrue(any("20 Road width (m): Must be between 1 and 100" in m for m in problems(road_width_m="250")))
        self.assertTrue(any("62 100m: Must be between 0 and 9" in m for m in problems(hundred_m="12")))
        self.assertTrue(any("1 Report year: Must be between 1990" in m for m in problems(report_year="1975")))
        self.assertFalse(any("Report year" in m for m in problems(report_year="26")))       # 26 -> 2026
        page = self.client.get("/accidents/new/").content.decode()
        self.assertIn('min="10"', page)                     # number boxes refuse it too

    def test_answers_that_do_not_fit_together(self):
        def warnings(**extra):
            return " | ".join(w["msg"] for w in
                              self.client.post("/accidents/check/", self.payload(**extra)).json()["warnings"])
        one_vehicle = {**mgmt("vehicles", 1), "num_vehicles": "1"}
        self.assertIn("needs two vehicles", warnings(collision_type="1", **one_vehicle))
        self.assertNotIn("needs two vehicles", warnings(collision_type="1"))
        self.assertIn("driver aged 12 driving a minibus", warnings(**{"vehicles-0-driver_age": "12"}))
        self.assertIn("Unlicensed but 41 Licence no.", warnings(**{"vehicles-0-licence_status": "4",
                                                                   "vehicles-0-licence_no": "DL-1"}))
        # Passenger 1 is in vehicle 1, a minibus: a "motorcycle passenger" does not fit.
        self.assertIn("Motorcycle Passenger but vehicle 1 is a minibus", warnings(**{"passengers-0-position": "3"}))
        self.assertNotIn("Bus Passenger but", warnings())
        from datetime import date as _d
        r = self.client.post("/accidents/check/", self.payload(accident_date=_d.today().isoformat(),
                                                               accident_time="23:59")).json()
        from django.utils import timezone
        if timezone.localtime().strftime("%H:%M") < "23:59":
            self.assertTrue(any("is later than now" in p["msg"] for p in r["problems"]))

    def test_mistakes_are_checked_while_typing(self):
        # Fatal passenger but 10 says no one killed: pointed out without saving anything.
        data = self.payload(killed="0", injured="1", severity="2")
        r = self.client.post("/accidents/check/", data).json()
        msgs = [p["msg"] for p in r["problems"]]
        self.assertTrue(any("a person entered below is Fatal" in m for m in msgs), msgs)
        self.assertIn("id_severity", [p["anchor"] for p in r["problems"]])
        self.assertTrue(any("10 No. killed is 0" in m for m in msgs), msgs)
        self.assertEqual(Accident.objects.count(), 0)
        # A half-typed form gives field problems, not an error page.
        r = self.client.post("/accidents/check/", {"report_number": "5"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("problems", r.json())
        # A correct report has nothing to point out.
        self.assertEqual(self.client.post("/accidents/check/", self.payload()).json()["problems"], [])

    def test_report_number_checked_while_typing(self):
        st = PoliceStation.objects.create(region=self.region, name="Alpha Police Station")
        self.client.post("/accidents/new/", self.payload(police_station=st.pk))     # report 123/2026
        a = Accident.objects.get()
        check = lambda q: self.client.get("/api/report-check.json?" + q).json()["reports"]
        found = check(f"number=123&year=2026&station={st.pk}&region={self.region.pk}")
        self.assertEqual([x["ref"] for x in found], ["123/2026"])
        self.assertEqual(found[0]["url"], f"/accidents/{a.pk}/")
        self.assertEqual(check(f"number=124&year=2026&station={st.pk}"), [])
        self.assertEqual(check(f"number=123&year=2025&station={st.pk}"), [])
        self.assertEqual(check(f"number=123&year=2026&station={st.pk}&exclude={a.pk}"), [])  # editing it

    def test_new_report_asks_vehicles_and_casualties_first(self):
        r = self.client.get("/accidents/new/")
        self.assertContains(r, 'id="first-questions"')
        self.assertContains(r, "How many people were killed or injured?")

    def test_casualty_count_must_match_the_people_entered(self):
        # The payload says 1 killed and 1 injured.
        data = self.payload(num_casualties="3")
        del data["confirm_warnings"]
        r = self.client.post("/accidents/new/", data)
        self.assertContains(r, "No. of casualties says 3, but 10 killed (1) and 11 injured (1) add up to 2.")
        self.assertFalse(Accident.objects.exists())
        data["num_casualties"] = "2"
        r = self.client.post("/accidents/new/", data)
        self.assertNotContains(r, "No. of casualties says")

    # ---- Site location: the pin on the map -------------------------------------------
    def test_pin_is_saved_and_shown(self):
        self.client.post("/accidents/new/", self.payload(site_location_text="Tech Roundabout",
                                                         latitude="6.674512", longitude="-1.571634"))
        a = Accident.objects.get()
        self.assertEqual((str(a.latitude), str(a.longitude)), ("6.674512", "-1.571634"))
        page = self.client.get(f"/accidents/{a.pk}/")
        self.assertContains(page, 'id="report-map"')
        self.assertContains(page, 'data-lat="6.674512"')
        self.assertEqual(len(self.client.get("/").context["map_points"]), 1)
        # The same place is offered in the map search on the next report.
        pins = self.client.get("/api/pins.json?q=tech round").json()["pins"]
        self.assertEqual(pins, [{"name": "Tech Roundabout", "lat": 6.674512, "lng": -1.571634,
                                 "report": "123/2026"}])
        self.assertEqual(self.client.get("/api/pins.json?q=te").json()["pins"], [])
        # With a region chosen on the form, pins from other regions are not offered.
        other = Region.objects.exclude(pk=a.region_id).first() or Region.objects.create(name="Volta")
        self.assertEqual(len(self.client.get(f"/api/pins.json?q=tech&region={a.region_id}").json()["pins"]), 1)
        self.assertEqual(self.client.get(f"/api/pins.json?q=tech&region={other.pk}").json()["pins"], [])

    def test_pin_must_be_complete_and_in_ghana(self):
        # 64-65 X/Y (Ghana National Grid, feet): both or neither, numbers, inside Ghana.
        r = self.client.post("/accidents/new/", self.payload(x_coordinate="673456", y_coordinate=""))
        self.assertIn("both X and Y", str(r.context["form"].errors["y_coordinate"]))
        r = self.client.post("/accidents/new/", self.payload(x_coordinate="67A456", y_coordinate="732488"))
        self.assertIn("number of feet", str(r.context["form"].errors["x_coordinate"]))
        r = self.client.post("/accidents/new/", self.payload(x_coordinate="9000000", y_coordinate="732488"))
        self.assertIn("outside Ghana", str(r.context["form"].errors["x_coordinate"]))
        r = self.client.post("/accidents/new/", self.payload(latitude="51.500000", longitude="-0.120000"))
        self.assertIn("outside Ghana", str(r.context["form"].errors["x_coordinate"]))
        self.assertEqual(Accident.objects.count(), 0)

    def test_x_y_on_the_ghana_grid_place_the_pin(self):
        from . import ghana_grid
        # Central Kumasi: the same numbers GIS software (EPSG:2136) gives, to a foot.
        x, y = ghana_grid.to_grid(6.6885, -1.6244)
        self.assertAlmostEqual(x, 673450.0, delta=1)
        self.assertAlmostEqual(y, 732485.7, delta=1)
        lat, lng = ghana_grid.from_grid(x, y)
        self.assertAlmostEqual(lat, 6.6885, places=6)
        self.assertAlmostEqual(lng, -1.6244, places=6)
        # Typed X/Y (as written, with a comma) set the pin; the pin is not shown as lat/long.
        self.client.post("/accidents/new/", self.payload(latitude="", longitude="",
                                                         x_coordinate="673,450", y_coordinate="732486"))
        a = Accident.objects.get()
        self.assertEqual((a.x_coordinate, a.y_coordinate), ("673450", "732486"))
        self.assertAlmostEqual(float(a.latitude), 6.6885, places=4)
        self.assertAlmostEqual(float(a.longitude), -1.6244, places=4)
        # A report pinned before X/Y were asked shows its X/Y when edited.
        Accident.objects.filter(pk=a.pk).update(x_coordinate="", y_coordinate="")
        f = self.client.get(f"/accidents/{a.pk}/edit/").context["form"]
        self.assertEqual(f["x_coordinate"].value(), f"{x:.0f}")
        self.assertIn('type="hidden" name="latitude"', str(f["latitude"]))

    def test_no_pin_is_a_reminder_not_a_block(self):
        data = self.payload(latitude="", longitude="")
        del data["confirm_warnings"]
        r = self.client.post("/accidents/new/", data)
        self.assertContains(r, "no pin is placed on the map")
        self.assertContains(r, "Save anyway")
        self.assertEqual(Accident.objects.count(), 0)
        self.client.post("/accidents/new/", {**data, "confirm_warnings": "1"})
        a = Accident.objects.get()
        self.assertIsNone(a.latitude)
        self.assertContains(self.client.get(f"/accidents/{a.pk}/"), "No pin on the map for this report")

    def test_locations_api_etag_and_invalidation(self):
        r = self.client.get("/api/locations.json")
        data = r.json()
        self.assertEqual(len(data["regions"]), 16)
        self.assertTrue(any(t[2] == self.town.name for t in data["towns"]))
        etag = r["ETag"]
        self.assertEqual(self.client.get("/api/locations.json", HTTP_IF_NONE_MATCH=etag).status_code, 304)
        Town.objects.create(district=self.district, name="Brand New Village")
        r2 = self.client.get("/api/locations.json", HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(r2.status_code, 200)
        self.assertIn("Brand New Village", r2.content.decode())

    def test_form_renders_only_selected_town(self):
        for i in range(30):
            Town.objects.create(district=self.district, name=f"Village {i}")
        r = self.client.get("/accidents/new/")
        self.assertNotContains(r, "Village 7")

    def test_create_with_children(self):
        r = self.client.post("/accidents/new/", self.payload())
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        a = Accident.objects.get()
        self.assertEqual(a.vehicles.count(), 2)
        self.assertEqual(a.passengers.count(), 1)
        self.assertEqual(a.day_of_week, 1)  # 2 Nov 2026 is a Monday
        self.assertEqual(a.created_by, self.user)
        self.assertEqual(a.audit.count(), 1)

    def test_validation_errors(self):
        other = PoliceStation.objects.create(
            region=Region.objects.exclude(pk=self.region.pk).first(), name="Far Police Station")
        r = self.client.post("/accidents/new/", self.payload(police_station=other.pk))
        self.assertEqual(r.status_code, 200)  # form re-shown with errors
        self.assertIn("police_station", r.context["form"].errors)
        self.assertEqual(Accident.objects.count(), 0)

    def test_dashboard_list_detail_exports(self):
        self.client.post("/accidents/new/", self.payload())
        self.client.post("/accidents/new/", self.payload(report_number="124"))
        a = Accident.objects.first()
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["totals"]["n"], 2)
        self.assertEqual(len(r.context["blackspots"]), 1)
        self.assertContains(self.client.get("/accidents/?region=%d" % self.region.pk), "Kumasi-Accra Rd")
        self.assertContains(self.client.get(f"/accidents/{a.pk}/"), "Possible duplicates")
        x = self.client.get("/export/xlsx/")
        self.assertEqual(x.status_code, 200)
        self.assertTrue(x.content[:2] == b"PK")
        c = self.client.get("/export/csv/")
        self.assertIn("1 Report number", c.content.decode("utf-8-sig"))

    def test_dashboard_has_only_four_charts(self):
        self.client.post("/accidents/new/", self.payload())
        r = self.client.get("/")
        self.assertEqual(set(r.context["charts"]), {"month", "region", "severity", "road_users"})
        html = r.content.decode()
        for title in ("Accidents per month", "Accidents by region", "Accidents by severity",
                      "Casualties by road user"):
            self.assertIn(title, html)
        for gone in ("Time of day", "Day of week", "Collision type", "Vehicles involved, by type",
                     "Driver error", "Region summary"):
            self.assertNotIn(gone, html)

    # ---- Analysis page -----------------------------------------------------------------
    def analysis_rows(self, query):
        """{row label: [cell text, ...]} of the analysis table for a query string."""
        r = self.client.get("/analysis/?" + query)
        self.assertEqual(r.status_code, 200)
        return {row["label"]: [c["t"] for c in row["cells"]] for row in r.context["result"]["rows"]}

    def test_analysis_counts_by_one_field(self):
        self.client.post("/accidents/new/", self.payload())
        self.client.post("/accidents/new/", self.payload(report_number="124"))
        r = self.client.get("/analysis/")                       # default: accidents by region
        self.assertContains(r, "Accidents by region")
        self.assertEqual(self.analysis_rows(""), {"Ashanti": ["2", "100.0%"]})
        self.assertEqual(self.analysis_rows("count=killed&rows=weather"), {"Rain": ["2", "100.0%"]})
        self.assertEqual(self.analysis_rows("count=vehicles&rows=vehicle_type"),
                         {"Car": ["2", "50.0%"], "Minibus": ["2", "50.0%"]})
        # Fields with an order (time, age) also get a running %.
        self.assertEqual(self.analysis_rows("rows=year"), {"2026": ["2", "100.0%", "100.0%"]})
        self.assertEqual(self.analysis_rows("rows=hour"), {"18:00-18:59": ["2", "100.0%", "100.0%"]})
        # Some reports have the field empty: "% of recorded" leaves them out.
        Accident.objects.filter(report_number="124").update(weather=None)
        r = self.client.get("/analysis/?rows=weather")
        self.assertEqual(r.context["result"]["columns"], ["Accidents", "% of total", "% of recorded"])
        self.assertEqual(self.analysis_rows("rows=weather"),
                         {"Rain": ["1", "50.0%", "100.0%"], "Not recorded": ["1", "50.0%", ""]})
        # The page filters apply; dates are typed day/month/year.
        self.assertEqual(self.analysis_rows("date_to=2026-01-01"), {})
        self.assertEqual(self.analysis_rows("date_to=01/11/2026"), {})
        self.assertIn("Ashanti", self.analysis_rows("date_from=02/11/2026&date_to=02/11/2026"))
        # A vehicle field cannot group accidents: the page falls back to region.
        self.assertIn("Ashanti", self.analysis_rows("count=accidents&rows=vehicle_type"))

    def test_analysis_questions_and_plain_findings(self):
        self.client.post("/accidents/new/", self.payload())
        self.client.post("/accidents/new/", self.payload(report_number="124"))
        r = self.client.get("/analysis/?region=%d" % self.region.pk)
        self.assertContains(r, "Start with a question")
        self.assertContains(r, "What this shows")
        self.assertIn("2 accidents in this selection.", r.context["result"]["findings"])
        # A question sets the analysis choices and keeps the filters.
        links = [q for _, items in r.context["questions"] for q in items]
        dark = next(q for q in links if "in the dark" in q["text"])
        self.assertIn("region=%d" % self.region.pk, dark["url"])
        r = self.client.get("/analysis/" + dark["url"])
        self.assertEqual(r.context["ch"]["row"].key, "light_conditions")
        self.assertEqual(r.context["ch"]["show"], "row")
        self.assertTrue(next(q for _, items in r.context["questions"] for q in items
                             if "in the dark" in q["text"])["active"])
        # Every ready-made question opens.
        for q in links:
            self.assertEqual(self.client.get("/analysis/" + q["url"]).status_code, 200, q["text"])

    def test_analysis_trend_over_time(self):
        from collections import Counter
        from datetime import date
        from . import analysis
        ch = {"row": analysis.BY_KEY["year"], "by_size": False, "compare": "",
              "a_from": None, "a_to": None}
        keys = [2020, 2021, 2022, 2023, 2024]
        totals = Counter({2020: 10, 2021: 21, 2022: 29, 2023: 41, 2024: 50})
        test, fitted, found, guide, _ = analysis._trend(ch, keys, totals, "accidents",
                                                        today=date(2026, 6, 1))
        self.assertIn("going up: about 10.0 more each year", test["headline"])
        self.assertIn("Busiest year: 2024 with 50. Quietest: 2020 with 10.", found)
        self.assertAlmostEqual(fitted[0], 10.2)
        # A year that is not over yet is left out of the trend line.
        totals[2025] = 3
        test, fitted, found, _, partial = analysis._trend(ch, keys + [2025], totals, "accidents",
                                                          today=date(2025, 6, 1))
        self.assertIsNone(fitted[-1])
        self.assertEqual(partial, [5])
        # Years with no reports at all are pointed out.
        gap = Counter({2018: 30, 2019: 0, 2020: 0, 2021: 0, 2022: 40, 2023: 45})
        test, *_ = analysis._trend(ch, list(gap), gap, "accidents", today=date(2026, 6, 1))
        self.assertIn("no reports at all from 2019 to 2021", test["warning"])
        self.assertTrue(any("2025 is left out" in line for line in found))
        # Missing months show as 0 on the line.
        month = analysis.BY_KEY["month"]
        self.assertEqual(len(analysis._timeline(month, [date(2025, 11, 1), date(2026, 2, 1), None])), 5)
        # Split by month draws a line.
        self.client.post("/accidents/new/", self.payload())
        r = self.client.get("/analysis/?rows=month")
        self.assertTrue(r.context["result"]["chart"]["line"])
        self.assertFalse(self.client.get("/analysis/?rows=region").context["result"]["chart"]["line"])

    def test_analysis_compares_two_fields(self):
        self.client.post("/accidents/new/", self.payload())
        self.client.post("/accidents/new/", self.payload(report_number="124"))
        # Each report: driver of vehicle 1 hospitalised, one passenger killed.
        rows = self.analysis_rows("count=casualties&rows=road_user&compare=injury")
        self.assertEqual(rows, {"Drivers and riders": ["0", "2", "2"], "Passengers": ["2", "0", "2"]})
        r = self.client.get("/analysis/?count=casualties&rows=road_user&compare=injury")
        self.assertEqual(r.context["result"]["columns"], ["Fatal", "Hospitalised", "Total"])
        self.assertEqual([c["t"] for c in r.context["result"]["total"]], ["2", "2", "4"])
        rows = self.analysis_rows("count=casualties&rows=road_user&compare=injury&show=row")
        self.assertEqual(rows["Passengers"], ["100.0%", "0.0%", "2"])
        rows = self.analysis_rows("count=vehicles&rows=vehicle_type&compare=driver_error")
        self.assertEqual(rows["Minibus"], ["2", "0", "2"])         # Too Fast, Not recorded, Total
        self.assertEqual(rows["Car"], ["0", "2", "2"])

    def test_analysis_compares_two_periods_and_downloads(self):
        self.client.post("/accidents/new/", self.payload())                    # 2 Nov 2026
        self.client.post("/accidents/new/", self.payload(report_number="124", accident_date="2026-10-05"))
        self.client.post("/accidents/new/", self.payload(report_number="125", accident_date="2026-10-06"))
        q = "compare=period&date_from=2026-10-01&date_to=2026-10-31&b_from=2026-11-01&b_to=2026-11-30"
        self.assertEqual(self.analysis_rows(q), {"Ashanti": ["2", "1", "-1", "-50.0%", "Too few to tell"]})
        r = self.client.get("/analysis/?compare=period&date_from=2026-10-01")   # dates missing
        self.assertIsNone(r.context["result"])
        self.assertContains(r, "enter all four dates")
        lines = self.client.get(f"/analysis/?{q}&download=csv").content.decode("utf-8-sig").splitlines()
        self.assertEqual(lines[1], "Region,01/10/2026 to 31/10/2026,01/11/2026 to 30/11/2026,"
                                   "Change,% change,More than chance?")
        self.assertEqual(lines[2], "Ashanti,2,1,-1,-50.0,Too few to tell")

    def test_analysis_averages_by_group(self):
        self.client.post("/accidents/new/", self.payload())
        self.client.post("/accidents/new/", self.payload(report_number="124"))
        Vehicle = Accident.vehicles.rel.related_model
        for v, age in zip(Vehicle.objects.order_by("pk"), (20, 30, 40, 60)):
            Vehicle.objects.filter(pk=v.pk).update(driver_age=age)
        r = self.client.get("/analysis/?mode=summary&num=driver_age&rows=vehicle_type")
        res = r.context["result"]
        self.assertEqual(res["columns"],
                         ["Number recorded", "Mean", "Median", "Std. deviation", "Lowest", "Highest"])
        rows = {row["label"]: [c["t"] for c in row["cells"]] for row in res["rows"]}
        self.assertEqual(rows["Minibus"], ["2", "30.00", "30.0", "14.14", "20.0", "40.0"])   # 20 and 40
        self.assertEqual(rows["Car"], ["2", "45.00", "45.0", "21.21", "30.0", "60.0"])       # 30 and 60
        self.assertEqual([c["t"] for c in res["total"]][:3], ["4", "37.50", "35.0"])
        self.assertEqual(res["tests"][0]["name"], "Analysis of variance (one-way)")
        self.assertIn("F(1, 2) = 0.69", res["tests"][0]["detail"])
        self.assertContains(r, "An average (mean, median)")
        # People killed per accident, by region: one group, so no test.
        r = self.client.get("/analysis/?mode=summary&num=killed")
        self.assertEqual([c["t"] for c in r.context["result"]["rows"][0]["cells"]][:2], ["2", "1.00"])
        self.assertEqual(r.context["result"]["tests"], [])

    def test_analysis_statistics_match_published_values(self):
        from . import analysis, stats
        # 5% points from standard tables.
        for value, expected in ((stats.chi2_p(3.841, 1), 0.05), (stats.chi2_p(18.307, 10), 0.05),
                                (stats.f_p(4.001, 1, 60), 0.05), (stats.f_p(3.098, 3, 20), 0.05),
                                (stats.normal_p(1.96), 0.05), (stats.chi2_p(6.635, 1), 0.01)):
            self.assertAlmostEqual(value, expected, places=3)
        # 2 x 2 table 10 20 / 30 40: chi-square 0.794 on 1 degree of freedom.
        table = {("a", "x"): 10, ("a", "y"): 20, ("b", "x"): 30, ("b", "y"): 40}
        row, col = analysis.BY_KEY["weather"], analysis.BY_KEY["severity"]
        test, marks, found = analysis._association(row, col, ["a", "b", None], ["x", "y"],
                                                   lambda r, c: table.get((r, c), 0), "accidents", str)
        self.assertIn("Chi-square = 0.79, degrees of freedom = 1, p = 0.373", test["detail"])
        self.assertIn("No clear link", test["headline"])
        self.assertEqual(marks, {})
        # A strong pattern is reported and its cells are marked.
        table = {("a", "x"): 50, ("a", "y"): 5, ("b", "x"): 5, ("b", "y"): 50}
        test, marks, found = analysis._association(row, col, ["a", "b"], ["x", "y"],
                                                   lambda r, c: table[(r, c)], "accidents", str)
        self.assertIn("Code a: 90.9% are x, higher than the 50.0% across all groups.", found)
        self.assertIn("are related", test["headline"])
        self.assertIn("p < 0.001", test["detail"])
        self.assertEqual(marks[("a", "x")], "hi")
        self.assertEqual(marks[("a", "y")], "lo")

    def test_dates_are_day_month_year(self):
        from .analysis import parse_date
        from datetime import date
        self.assertEqual(parse_date("31/12/2025"), date(2025, 12, 31))
        self.assertEqual(parse_date("1/2/26"), date(2026, 2, 1))
        self.assertEqual(parse_date("2025-12-31"), date(2025, 12, 31))
        self.assertIsNone(parse_date("31/02/2025"))
        self.assertIsNone(parse_date("soon"))
        self.client.post("/accidents/new/", self.payload())                    # 2 Nov 2026
        refs = lambda q: [a.report_number for a in self.client.get("/accidents/?" + q).context["page"]]
        self.assertEqual(refs("date_from=02/11/2026&date_to=02/11/2026"), ["123"])
        self.assertEqual(refs("date_from=03/11/2026"), [])
        self.assertEqual(refs("date_from=nonsense"), ["123"])                  # unreadable: ignored
        page = self.client.get("/?date_from=2026-11-02")                       # old links still work
        self.assertContains(page, 'name="date_from" value="02/11/2026" placeholder="dd/mm/yyyy"')
        self.assertNotContains(page, 'type="date" name=')

    def test_accident_date_typed_as_digits(self):
        from .analysis import parse_date
        from datetime import date
        self.assertEqual(parse_date("181225"), date(2025, 12, 18))
        self.assertEqual(parse_date("18122025"), date(2025, 12, 18))
        self.assertEqual(parse_date("18 12 2025"), date(2025, 12, 18))
        self.assertEqual(parse_date("010195"), date(1995, 1, 1))              # two digits: 1900s if not near now
        self.assertIsNone(parse_date("321225"))
        page = self.client.get("/accidents/new/")
        self.assertContains(page, 'placeholder="dd/mm/yyyy"')
        self.assertNotContains(page, 'type="date" name="accident_date"')
        self.client.post("/accidents/new/", self.payload(accident_date="02112026"))
        a = Accident.objects.get()
        self.assertEqual(a.accident_date, date(2026, 11, 2))
        page = self.client.get(f"/accidents/{a.pk}/edit/")
        self.assertContains(page, 'name="accident_date" value="02/11/2026"')
        r = self.client.post("/accidents/new/", self.payload(accident_date="31/02/2026"))
        self.assertContains(r, "Type the date as day/month/year")

    def test_analysis_many_columns_are_folded(self):
        from . import analysis
        keys, folded = analysis._fold(list(range(20)), {k: k for k in range(20)}, 12)
        self.assertEqual(keys, list(range(9, 20)) + [analysis.OTHERS])
        self.assertEqual(folded, list(range(9)))

    def test_review(self):
        self.client.post("/accidents/new/", self.payload())
        a = Accident.objects.get()
        self.client.post(f"/accidents/{a.pk}/review/", {"status": "reviewed", "analyst_notes": "ok"})
        a.refresh_from_db()
        self.assertEqual(a.status, "reviewed")
        self.assertEqual(a.reviewed_by, self.user)

    def test_sample_data_consistent_and_removable(self):
        import os
        self.client.post("/accidents/new/", self.payload(report_number="REAL-1"))
        call_command("load_sample_data", count=60, stdout=open(os.devnull, "w"))
        samples = Accident.objects.filter(is_sample=True)
        self.assertEqual(samples.count(), 60)
        for a in samples.prefetch_related("vehicles", "passengers", "pedestrians"):
            sevs = [v.driver_injury for v in a.vehicles.all() if v.driver_injury in (1, 2, 3)]
            sevs += [p.severity for p in a.passengers.all()] + [p.severity for p in a.pedestrians.all()]
            self.assertEqual((a.killed, a.injured), (sevs.count(1), len(sevs) - sevs.count(1)))
            self.assertEqual(a.severity, min(sevs) if sevs else 4)
            self.assertEqual(a.num_vehicles, a.vehicles.count())
            self.assertEqual(a.district.region_id, a.region_id)
            self.assertTrue(a.report_number.startswith("SAMPLE-"))
        self.assertContains(self.client.get("/"), "Sample data:")
        call_command("load_sample_data", delete=True, stdout=open(os.devnull, "w"))
        self.assertEqual(list(Accident.objects.values_list("report_number", flat=True)), ["REAL-1"])
        self.assertNotContains(self.client.get("/"), "Sample data:")

    def test_approved_report_stays_editable_and_edit_is_logged(self):
        self.client.post("/accidents/new/", self.payload())
        a = Accident.objects.get()
        self.client.post(f"/accidents/{a.pk}/review/", {"status": "reviewed", "analyst_notes": ""})
        detail = self.client.get(f"/accidents/{a.pk}/")
        self.assertContains(detail, "Approved by analyst")
        self.assertContains(detail, f'href="/accidents/{a.pk}/edit/"')
        self.assertContains(self.client.get("/accidents/"), f'href="/accidents/{a.pk}/edit/"')
        page = self.client.get(f"/accidents/{a.pk}/edit/")
        self.assertContains(page, "This report was approved")
        # Re-post the saved values with one change.
        r = self.client.post(f"/accidents/{a.pk}/edit/", self.edit_payload(a, road_name="Corrected Road"))
        self.assertEqual(r.status_code, 302, r.context and r.context["problems"])
        a.refresh_from_db()
        self.assertEqual(a.road_name, "Corrected Road")
        self.assertEqual(a.status, "reviewed")          # still approved
        self.assertEqual(a.audit.first().action, "edited after approval")

    def test_edit_keeps_children(self):
        self.client.post("/accidents/new/", self.payload())
        a = Accident.objects.get()
        r = self.client.get(f"/accidents/{a.pk}/edit/")
        self.assertEqual(r.status_code, 200)

    # ---- Consistency checks when saving (checks.py) ------------------------------------
    def _problems(self, r):
        return " | ".join(p["msg"] for p in r.context["problems"])

    def test_fatal_casualty_but_severity_hospitalised_is_blocked(self):
        r = self.client.post("/accidents/new/", self.payload(severity="2"))
        self.assertEqual(Accident.objects.count(), 0)
        self.assertIn("12 Accident severity is 2 - Hospitalised, but it should be 1 - Fatal", self._problems(r))
        self.assertContains(r, 'data-goto="id_severity"')

    def test_severity_fatal_but_no_one_killed_is_blocked(self):
        p = self.payload(killed="0", injured="2", **{"passengers-0-severity": "2"})
        r = self.client.post("/accidents/new/", p)               # severity still 1 - Fatal
        self.assertIn("should be 2 - Hospitalised", self._problems(r))

    def test_killed_and_injured_are_typed_people_can_be_fewer(self):
        # 10-12 typed from the report; only 2 of the 5 people entered in detail: saved.
        self.client.post("/accidents/new/", self.payload(killed="2", injured="3"))
        self.assertEqual((Accident.objects.get().killed, Accident.objects.get().injured), (2, 3))

    def test_more_people_entered_than_10_and_11_say(self):
        data = self.payload(killed="0", injured="1", severity="2")
        del data["confirm_warnings"]
        r = self.client.post("/accidents/new/", data)
        self.assertIn("10 No. killed is 0, but 1 person(s) are marked Fatal", self._problems(r))
        self.assertIn("a person entered below is Fatal", self._problems(r))
        self.assertEqual(Accident.objects.count(), 0)

    def test_damage_only_with_casualties_is_blocked(self):
        r = self.client.post("/accidents/new/", self.payload(severity="4"))
        self.assertIn("should be 1 - Fatal", self._problems(r))

    def test_vehicle_section_without_type_is_blocked(self):
        p = self.payload()
        p["vehicles-1-vehicle_type"] = ""          # 2 sections, only one filled in
        r = self.client.post("/accidents/new/", p)
        self.assertIn("Vehicle 2: 29 Vehicle type is missing", self._problems(r))
        self.assertEqual(Accident.objects.count(), 0)

    def test_casualty_on_missing_vehicle_is_blocked(self):
        r = self.client.post("/accidents/new/", self.payload(**{"passengers-0-vehicle_no": "5"}))
        self.assertIn("46 Veh no. is 5, but there are only 2 vehicle(s)", self._problems(r))

    def test_reminders_shown_then_save_anyway(self):
        p = self.payload(accident_time="", collision_type="9", light_conditions="1")
        del p["confirm_warnings"]
        r = self.client.post("/accidents/new/", p)
        self.assertEqual(Accident.objects.count(), 0)            # held back for the reminders
        warns = " | ".join(w["msg"] for w in r.context["warnings"])
        self.assertIn("9 Time is not filled in", warns)
        self.assertIn("Hit Pedestrian\" but no pedestrian casualty", warns)
        self.assertIn("3 Police station is not filled in", warns)
        self.assertContains(r, "Save anyway")
        self.assertEqual(r.context["problems"], [])
        r = self.client.post("/accidents/new/", {**p, "confirm_warnings": "1"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Accident.objects.count(), 1)

    def test_day_light_at_night_and_young_full_licence_warn(self):
        p = self.payload(accident_time="22:30", light_conditions="1",
                         **{"vehicles-0-driver_age": "16", "vehicles-0-licence_status": "1"})
        del p["confirm_warnings"]
        warns = " | ".join(w["msg"] for w in self.client.post("/accidents/new/", p).context["warnings"])
        self.assertIn("\"Day\" but 9 Time is 22:30", warns)
        self.assertIn("driver aged 16 with a Full licence", warns)

    def test_clean_report_saves_without_prompts(self):
        st = PoliceStation.objects.create(region=self.region, name="Ejisu Police Station")
        p = self.payload(police_station=st.pk, **{"vehicles-1-driver_injury": "4"})
        del p["confirm_warnings"]
        r = self.client.post("/accidents/new/", p)
        self.assertEqual(r.status_code, 302, r.context and (r.context["problems"], r.context["warnings"]))

    # ---- Records search by district and police station ---------------------------------
    def test_records_filter_by_location_and_station(self):
        # The filter bar has Location (the place typed on the report) and Police station;
        # the district is still found by the search box.
        st_a = PoliceStation.objects.create(region=self.region, district=self.district, name="Alpha Police Station")
        st_b = PoliceStation.objects.create(region=self.region, name="Bravo Police Station")
        other_d = District.objects.exclude(pk=self.district.pk).filter(region=self.region).first() \
            or District.objects.create(region=self.region, name="Other District")
        self.client.post("/accidents/new/", self.payload(report_number="A1", police_station=st_a.pk,
                                                         site_location_text="Tech Roundabout"))
        self.client.post("/accidents/new/", self.payload(report_number="B2", police_station=st_b.pk,
                                                         site_location_text="Ejisu Junction"))
        # District is no longer entered on the form; older records have it.
        Accident.objects.filter(report_number="A1").update(district=self.district)
        Accident.objects.filter(report_number="B2").update(district=other_d)
        refs = lambda url: sorted(a.report_number for a in self.client.get(url).context["page"])
        self.assertEqual(refs("/accidents/"), ["A1", "B2"])
        self.assertEqual(refs("/accidents/?location=tech roundabout"), ["A1"])   # case does not matter
        self.assertEqual(refs("/accidents/?location=Ejisu Junction"), ["B2"])
        self.assertEqual(refs(f"/accidents/?police_station={st_b.pk}"), ["B2"])
        self.assertEqual(refs("/accidents/?q=alpha"), ["A1"])                # search box matches station
        self.assertEqual(refs(f"/accidents/?q={other_d.name[:6]}"), ["B2"])   # ...and district
        page = self.client.get(f"/accidents/?police_station={st_a.pk}")
        self.assertContains(page, f'value="{st_a.pk}" data-r="{self.region.pk}"')
        self.assertContains(page, f'value="Tech Roundabout" data-r="{self.region.pk}"')
        # Exports and dashboard use the same filters.
        self.assertEqual(self.client.get(f"/?police_station={st_a.pk}").context["totals"]["n"], 1)
        csv_rows = self.client.get("/export/csv/?location=Ejisu Junction").content.decode("utf-8-sig").splitlines()
        self.assertEqual(len(csv_rows), 2)  # header + B2

    # ---- Form follows the paper: every number 1-69, in order -------------------------
    def test_form_shows_every_field_number_in_paper_order(self):
        import re as _re
        html = self.client.get("/accidents/new/").content.decode()
        # Field numbers in labels / headings, in page order (first occurrence each).
        nums = []
        for m in _re.finditer(r"(?:<label[^>]*>|<th>|<h2>)\s*(\d{1,2})(?:[-\s])", html):
            # "5-7 Date" counts as 5, 6 and 7.
            hi = _re.match(r"\d+-(\d+)", html[m.start(1):])
            for n in range(int(m.group(1)), int(hi.group(1)) + 1 if hi else int(m.group(1)) + 1):
                if n not in nums:
                    nums.append(n)
        hidden = {36}                     # 36 Driver name is not asked when entering
        self.assertEqual(sorted(nums), [n for n in range(1, 70) if n not in hidden], "a field number is missing")
        self.assertEqual(nums, sorted(nums), f"field numbers out of paper order: {nums}")

    def test_day_month_year_combine_and_day_of_week(self):
        self.client.post("/accidents/new/", self.payload(accident_date="2026-11-07"))
        a = Accident.objects.get()
        self.assertEqual(str(a.accident_date), "2026-11-07")
        self.assertEqual(a.get_day_of_week_display(), "6 - Saturday")
        page = self.client.get(f"/accidents/{a.pk}/edit/")
        f = page.context["form"]
        self.assertIn('value="07/11/2026"', str(f["accident_date"]))
        self.assertEqual(f["day_of_week_display"].value(), "6 - Saturday")
        self.assertContains(self.client.get(f"/accidents/{a.pk}/"), "6 - Saturday")

    def test_impossible_or_future_date_rejected(self):
        r = self.client.post("/accidents/new/", self.payload(accident_date="2026-04-31"))
        self.assertIn("accident_date", r.context["form"].errors)
        r = self.client.post("/accidents/new/", self.payload(accident_date="2099-01-01"))
        self.assertIn("future", str(r.context["form"].errors["accident_date"]))
        self.assertEqual(Accident.objects.count(), 0)

    # ---- Number of vehicles must match the vehicle sections ---------------------------
    def test_num_vehicles_matches_sections(self):
        r = self.client.post("/accidents/new/", self.payload(num_vehicles="2"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(list(Accident.objects.get().vehicles.values_list("vehicle_no", flat=True)), [1, 2])

    def test_num_vehicles_mismatch_rejected(self):
        r = self.client.post("/accidents/new/", self.payload(num_vehicles="3"))  # only 2 sections
        self.assertEqual(r.status_code, 200)
        self.assertIn("2 vehicle section(s)", self._problems(r))
        self.assertEqual(Accident.objects.count(), 0)

    def test_empty_vehicle_section_is_blocked_unknown_type_allowed(self):
        # "3 vehicles" but the 3rd section is empty -> not saved, the person is told.
        p = self.payload(num_vehicles="3", **{"vehicles-TOTAL_FORMS": "3", "vehicles-2-vehicle_no": "3"})
        r = self.client.post("/accidents/new/", p)
        self.assertIn("Vehicle 3: 29 Vehicle type is missing", self._problems(r))
        # An unknown (hit-and-run) vehicle is recorded as type 10 - Unknown.
        p["vehicles-2-vehicle_type"] = "10"
        self.assertEqual(self.client.post("/accidents/new/", p).status_code, 302)
        self.assertEqual(Accident.objects.get().vehicles.count(), 3)

    def test_edit_deleting_vehicle_must_update_count(self):
        self.client.post("/accidents/new/", self.payload(num_vehicles="2"))
        a = Accident.objects.get()
        base = self.edit_payload(a, **{"vehicles-1-DELETE": "on"})
        r = self.client.post(f"/accidents/{a.pk}/edit/", {**base, "num_vehicles": "2"})
        self.assertIn("4 No. of vehicles says 2, but 1 vehicle section(s)", self._problems(r))
        r = self.client.post(f"/accidents/{a.pk}/edit/", {**base, "num_vehicles": "1"})
        self.assertEqual(r.status_code, 302, r.context and r.context["problems"])
        self.assertEqual(a.vehicles.count(), 1)

    # ---- Police stations ----------------------------------------------------------
    def test_choose_existing_station(self):
        st = PoliceStation.objects.create(region=self.region, district=self.district,
                                          name="Ejisu Police Station")
        self.client.post("/accidents/new/", self.payload(police_station=st.pk))
        self.assertEqual(Accident.objects.get().police_station, st)

    def test_new_station_typed_on_form_is_created_unverified(self):
        r = self.client.post("/accidents/new/", self.payload(new_police_station="  Fumesua  "))
        self.assertEqual(r.status_code, 302)
        st = Accident.objects.get().police_station
        self.assertEqual(st.name, "Fumesua Police Station")   # suffix added
        self.assertEqual((st.region, st.district, st.source, st.verified, st.added_by),
                         (self.region, None, "user", False, self.user))
        # Typing the same name again re-uses it instead of duplicating.
        self.client.post("/accidents/new/", self.payload(report_number="200",
                                                         new_police_station="fumesua police station"))
        self.assertEqual(PoliceStation.objects.filter(name__iexact="Fumesua Police Station").count(), 1)
        self.assertContains(self.client.get(f"/accidents/{st.accident_set.first().pk}/"), "not yet checked")

    def test_station_choice_and_new_name_conflict(self):
        st = PoliceStation.objects.create(region=self.region, name="Ejisu Police Station")
        r = self.client.post("/accidents/new/", self.payload(police_station=st.pk,
                                                             new_police_station="Another"))
        self.assertIn("new_police_station", r.context["form"].errors)

    def test_station_must_be_in_region(self):
        other = Region.objects.exclude(pk=self.region.pk).first()
        st = PoliceStation.objects.create(region=other, name="Far Away Police Station")
        r = self.client.post("/accidents/new/", self.payload(police_station=st.pk))
        self.assertIn("police_station", r.context["form"].errors)

    def test_locations_api_station_format_and_dashboard_layer(self):
        PoliceStation.objects.create(region=self.region, district=self.district, name="X Police Station",
                                     kind="mttd", latitude=6.7, longitude=-1.6)
        s = self.client.get("/api/locations.json").json()["stations"][0]
        self.assertEqual(s, [s[0], self.region.pk, self.district.pk, "X Police Station", "mttd", 6.7, -1.6, ""])
        self.assertEqual(len(self.client.get("/").context["stations"]), 1)

    def test_import_stations_csv(self):
        import os
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as fh:
            fh.write("region,district,station,kind,latitude,longitude\n")
            fh.write(f"Ashanti,{self.district.name},Official Station,district_hq,6.70,-1.60\n")
            fh.write("Ashanti,,Second Station,,,\n")
        try:
            call_command("import_locations", fh.name, stations=True, stdout=open(os.devnull, "w"))
        finally:
            os.unlink(fh.name)
        st = PoliceStation.objects.get(name="Official Station")
        self.assertEqual((st.kind, st.district, st.verified, st.source), ("district_hq", self.district, True, "csv"))
        self.assertTrue(PoliceStation.objects.filter(name="Second Station", region=self.region).exists())

    def test_osm_name_cleaning(self):
        from accidents.management.commands.load_police_stations import EXCLUDE, classify, clean_name
        self.assertEqual(clean_name("Ghana Police Service-Enchi"), ("Enchi Police Station", False))
        self.assertEqual(clean_name("Sefwi Bekwai Police Sation"), ("Sefwi Bekwai Police Station", False))
        self.assertEqual(clean_name("Offinso police"), ("Offinso Police Station", False))
        self.assertEqual(clean_name("Kotobabi M.T.T.U"), ("Kotobabi MTTU", False))
        self.assertEqual(clean_name("Dixcove"), ("Dixcove Police Station", False))
        self.assertTrue(clean_name("District Police Headquarters")[1])      # generic
        self.assertTrue(EXCLUDE.search("Inchaban Police Barrier"))
        self.assertFalse(EXCLUDE.search("Walewale District Police Headquarters"))
        self.assertEqual(classify("Navrongo Divisional Police Headquarters"), "divisional_hq")
        self.assertEqual(classify("Volta Regional Police Headquarters"), "regional_hq")
        self.assertEqual(classify("Agbogba Police Post"), "post")

    def test_online_only(self):
        # Old offline installs get a worker that removes itself and its caches.
        r = self.client.get("/sw.js")
        self.assertEqual(r["Content-Type"], "application/javascript")
        self.assertContains(r, "unregister")
        self.assertNotContains(r, "addEventListener(\"fetch\"")
        self.assertEqual(self.client.get("/manifest.json").status_code, 404)
        page = self.client.get("/accidents/new/").content.decode()
        self.assertNotIn("offline.js", page)
        self.assertIn("csir-emblem.png", page)


class AdminAreaTests(TestCase):
    """The administrator area: accounts, read-only reports and history."""

    @classmethod
    def setUpTestData(cls):
        cls.boss = User.objects.create_superuser("boss", password="pw-12345-test")
        cls.analyst = full_account("kofi", password="pw-12345-test")
        cls.region = Region.objects.create(name="Ashanti")
        cls.acc = Accident.objects.create(report_number="9", report_year=2026, region=cls.region,
                                          accident_date=__import__("datetime").date(2026, 1, 5),
                                          created_by=cls.analyst)
        cls.acc.audit.create(user=cls.analyst, action="created")

    def setUp(self):
        self.client.login(username="boss", password="pw-12345-test")

    def test_only_administrators_get_in_and_one_login_page(self):
        self.assertContains(self.client.get("/admin/"), "Manage accounts")
        self.client.logout()
        self.assertRedirects(self.client.get("/admin/login/"), "/login/?next=/admin/")
        self.client.login(username="kofi", password="pw-12345-test")
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        self.assertNotContains(self.client.get("/"), "/admin/")

    def test_add_analyst_and_administrator(self):
        new = {"username": "ama", "password1": "Zx9-kumasi-road", "password2": "Zx9-kumasi-road",
               "first_name": "Ama", "last_name": "Owusu", "email": ""}
        r = self.client.post("/admin/auth/user/add/", new)
        self.assertEqual(r.status_code, 302, r.context and r.context["adminform"].form.errors)
        ama = User.objects.get(username="ama")
        self.assertEqual((ama.is_staff, ama.is_superuser, ama.get_full_name()), (False, False, "Ama Owusu"))
        self.assertTrue(self.client.login(username="ama", password="Zx9-kumasi-road"))
        self.client.login(username="boss", password="pw-12345-test")
        self.client.post("/admin/auth/user/add/", {**new, "username": "yaw", "is_superuser": "on"})
        yaw = User.objects.get(username="yaw")
        self.assertEqual((yaw.is_staff, yaw.is_superuser), (True, True))

    def test_rights_ticked_on_the_account_page(self):
        from . import access
        page = self.client.get("/admin/auth/user/add/")
        for label in ("Can submit reports", "Can approve reports", "Can do analysis"):
            self.assertContains(page, label)
        new = {"username": "esi", "password1": "Zx9-kumasi-road", "password2": "Zx9-kumasi-road",
               "first_name": "Esi", "last_name": "", "email": "", "can_approve": "on"}
        r = self.client.post("/admin/auth/user/add/", new)
        self.assertEqual(r.status_code, 302, r.context and r.context["adminform"].form.errors)
        esi = User.objects.get(username="esi")
        self.assertEqual(access.rights_of(esi), [access.APPROVE])
        data = {"username": "esi", "first_name": "Esi", "last_name": "", "email": "",
                "is_active": "on", "can_submit": "on", "can_analyse": "on"}
        r = self.client.post(f"/admin/auth/user/{esi.pk}/change/", data)
        self.assertEqual(r.status_code, 302)
        esi = User.objects.get(pk=esi.pk)
        self.assertEqual(access.rights_of(esi), [access.SUBMIT, access.ANALYSE])
        page = self.client.get(f"/admin/auth/user/{esi.pk}/change/").content.decode()
        import re
        box = lambda name: re.search(rf'<input[^>]*name="{name}"[^>]*>', page).group(0)
        self.assertIn("checked", box("can_submit"))
        self.assertNotIn("checked", box("can_approve"))

    def test_each_right_opens_only_its_pages(self):
        from . import access
        acc = self.acc.pk
        for name, rights in (("sub", [access.SUBMIT]), ("app", [access.APPROVE]),
                             ("ana", [access.ANALYSE])):
            full_account(name, rights, password="pw-12345-test")
        c = self.client
        c.login(username="sub", password="pw-12345-test")
        self.assertEqual(c.get("/accidents/new/").status_code, 200)
        self.assertEqual(c.get(f"/accidents/{acc}/edit/").status_code, 200)
        self.assertEqual(c.post(f"/accidents/{acc}/review/", {"status": "reviewed"}).status_code, 403)
        self.assertEqual(c.get("/analysis/").status_code, 403)
        self.assertEqual(c.get("/export/csv/").status_code, 403)
        self.assertRedirects(c.get("/"), "/accidents/")
        self.assertNotContains(c.get(f"/accidents/{acc}/"), f"/accidents/{acc}/review/")

        c.login(username="app", password="pw-12345-test")
        self.assertEqual(c.get("/accidents/new/").status_code, 403)
        self.assertContains(c.get(f"/accidents/{acc}/"), f"/accidents/{acc}/review/")
        c.post(f"/accidents/{acc}/review/", {"status": "reviewed", "analyst_notes": ""})
        self.acc.refresh_from_db()
        self.assertEqual(self.acc.status, "reviewed")
        self.assertEqual(c.get("/analysis/").status_code, 403)

        c.login(username="ana", password="pw-12345-test")
        self.assertEqual(c.get("/").status_code, 200)
        self.assertEqual(c.get("/analysis/").status_code, 200)
        self.assertEqual(c.get("/export/csv/").status_code, 200)
        self.assertEqual(c.get("/accidents/new/").status_code, 403)
        self.assertNotContains(c.get("/accidents/"), "/accidents/new/")

    def test_cannot_lock_yourself_out(self):
        page = self.client.get(f"/admin/auth/user/{self.boss.pk}/change/")
        data = {"username": "boss", "first_name": "", "last_name": "", "email": ""}   # both boxes unticked
        r = self.client.post(f"/admin/auth/user/{self.boss.pk}/change/", data)
        self.assertEqual(r.status_code, 302, page.status_code)
        self.boss.refresh_from_db()
        self.assertTrue(self.boss.is_superuser and self.boss.is_staff and self.boss.is_active)
        self.assertEqual(self.client.get(f"/admin/auth/user/{self.boss.pk}/delete/").status_code, 403)

    def test_reports_are_view_and_delete_only(self):
        url = f"/admin/accidents/accident/{self.acc.pk}/"
        self.assertContains(self.client.get(url + "change/"), "Open report")
        self.assertEqual(self.client.post(url + "change/", {"report_number": "X"}).status_code, 403)
        self.assertEqual(self.client.get("/admin/accidents/accident/add/").status_code, 403)
        # History cannot be added, edited or deleted on its own ...
        log = self.acc.audit.get()
        self.assertEqual(self.client.get("/admin/accidents/auditlog/add/").status_code, 403)
        self.assertEqual(self.client.post(f"/admin/accidents/auditlog/{log.pk}/delete/", {"post": "yes"}).status_code, 403)
        # ... but goes with its report when the report is deleted.
        self.assertNotContains(self.client.get(url + "delete/"), "your account doesn't have permission")
        self.client.post(url + "delete/", {"post": "yes"})
        self.assertEqual(Accident.objects.count(), 0)


class FirstAdminTests(TestCase):
    good = {"first_name": "Ama", "last_name": "Mensah", "email": "a@example.com", "username": "ama",
            "password1": "Road-safety-2026", "password2": "Road-safety-2026"}

    def test_login_sends_to_setup_when_no_accounts(self):
        self.assertRedirects(self.client.get("/login/"), "/setup/")

    def test_creates_administrator_and_opens_add_user(self):
        r = self.client.post("/setup/", self.good)
        self.assertRedirects(r, "/admin/auth/user/add/")
        u = User.objects.get(username="ama")
        self.assertTrue(u.is_superuser and u.is_staff and u.is_active)

    def test_closed_once_an_account_exists(self):
        full_account("analyst", password="pw-12345-test")
        self.assertRedirects(self.client.get("/setup/"), "/login/")
        self.client.post("/setup/", self.good)
        self.assertFalse(User.objects.filter(username="ama").exists())
        self.assertEqual(self.client.get("/login/").status_code, 200)

    def test_weak_password_rejected(self):
        r = self.client.post("/setup/", {**self.good, "password1": "123", "password2": "123"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.exists())

    @override_settings(FIRST_ADMIN_CODE="open-sesame")
    def test_setup_code_required_when_set(self):
        self.client.post("/setup/", {**self.good, "setup_code": "wrong"})
        self.assertFalse(User.objects.exists())
        self.client.post("/setup/", {**self.good, "setup_code": "open-sesame"})
        self.assertTrue(User.objects.filter(username="ama", is_superuser=True).exists())

    def test_database_problem_page_instead_of_login(self):
        from unittest import mock
        from django.db import DatabaseError
        with mock.patch("accidents.views.User.objects.exists",
                        side_effect=DatabaseError('relation "auth_user" does not exist')):
            for url in ("/login/", "/setup/"):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 503)
                self.assertContains(r, "setup-online.bat", status_code=503)


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class FormCodeTests(TestCase):
    """The report form accepts the codes of the paper form (237/15, region number)."""

    def form(self, **extra):
        from .forms import AccidentForm
        region = Region.objects.get_or_create(name="Ashanti")[0]
        data = {"report_number": "237", "report_year": "2015", "region": region.pk,
                "accident_date": "2015-06-07", "num_vehicles": 1, "killed": 0, "injured": 0}
        data.update(extra)
        return AccidentForm(data)

    def test_number_with_year_and_short_year(self):
        f = self.form(report_number="237/15", report_year="")
        f.is_valid()
        self.assertNotIn("report_year", f.errors)
        self.assertEqual((f.cleaned_data["report_number"], f.cleaned_data["report_year"]), ("237", 2015))
        f = self.form(report_year="15")
        f.is_valid()
        self.assertEqual(f.cleaned_data["report_year"], 2015)

    def test_region_listed_with_its_number(self):
        Region.objects.get_or_create(name="Ahafo")
        labels = [label for _, label in self.form().fields["region"].choices]
        self.assertEqual(labels[1:], ["1 - Ashanti", "11 - Ahafo"])


class ExcelImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_locations", stdout=open(os.devnull, "w"))
        cls.admin = User.objects.create_superuser("boss", password="pw-12345-test")
        cls.region = Region.objects.get(name="Ashanti")

    def setUp(self):
        self.client.login(username="boss", password="pw-12345-test")

    def workbook(self, accidents, vehicles=(), passengers=()):
        import io
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Accidents"
        ws.append(["1 Report number", "1 Report year", "2 Region", "3 Police station",
                   "5-7 Date of accident (day/month/year)", "9 Time (24hrs)",
                   "10 No. casualties killed", "12 Accident severity", "60 Town/village code", "status"])
        for row in accidents:
            ws.append(row)
        ws = wb.create_sheet("Vehicles")
        ws.append(["accident", "Veh no.", "29 Vehicle type", "36 Driver name"])
        for row in vehicles:
            ws.append(row)
        ws = wb.create_sheet("Passengers")
        ws.append(["accident", "46 Veh no.", "49 Severity", "Helmet/belt Y/N"])
        for row in passengers:
            ws.append(row)
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "reports.xlsx"
        return buf

    def upload(self, buf):
        r = self.client.post("/import/", {"file": buf, "approval": "approved"})
        self.assertEqual(r.status_code, 200)
        return r

    def test_preview_saves_nothing_then_confirm_imports(self):
        from datetime import datetime, time
        r = self.upload(self.workbook(
            [["790", 2021, "Ashanti", "Brand New Station", datetime(2021, 10, 19), time(14, 30), 1, 1, 101, "reviewed"],
             ["791", 2021, "Atlantis", None, datetime(2021, 10, 20), None, 0, 4, None, None],
             ["792", 2021, "Ashanti", None, "not a date", None, 0, 4, None, None]],
            vehicles=[["790/2021", 1, 5, "Kofi"], ["790/2021", 2, 1, None], ["999/2021", 1, 1, None]],
            passengers=[["790/2021", 1, 1, True]]))
        self.assertEqual(Accident.objects.count(), 0)
        plan = r.context["plan"]
        self.assertEqual((plan["n_new"], plan["n_error"], plan["orphans"]), (1, 2, 1))
        self.assertContains(r, "Atlantis")

        r = self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        self.assertRedirects(r, "/accidents/")
        a = Accident.objects.get()
        self.assertEqual((str(a), a.status, a.killed, a.day_of_week, a.town_code),
                         ("790/2021", "reviewed", 1, 2, "0101"))
        self.assertEqual(a.accident_time.hour, 14)
        self.assertEqual(a.created_by, self.admin)
        self.assertEqual(a.vehicles.count(), 2)
        self.assertTrue(a.passengers.get().helmet_belt)
        self.assertFalse(a.police_station.verified)
        self.assertEqual(a.audit.get().action, "imported")

    def test_asks_if_the_file_is_approved_or_submitted(self):
        from datetime import datetime
        rows = [["31", 2023, "Ashanti", None, datetime(2023, 2, 1), None, 0, 4, None, "reviewed"]]
        page = self.client.get("/import/")
        self.assertContains(page, "Have the reports in this file been approved already?")
        self.assertContains(page, "Submitted for approval")
        # No answer: nothing is checked or saved.
        r = self.client.post("/import/", {"file": self.workbook(rows)})
        self.assertContains(r, "already approved or submitted for approval")
        self.assertNotIn("plan", r.context)
        # Submitted for approval: saved as Submitted even though the file says reviewed.
        r = self.client.post("/import/", {"file": self.workbook(rows), "approval": "submitted"})
        self.assertContains(r, 'value="submitted" required checked')
        self.client.post("/import/", {"token": r.context["token"], "approval": "submitted"})
        a = Accident.objects.get()
        self.assertEqual((a.status, a.reviewed_by), ("submitted", None))
        self.assertIn("submitted for approval", a.audit.get().note)
        # Already approved: saved as Approved, by the importer.
        rows[0][0] = "32"
        r = self.client.post("/import/", {"file": self.workbook(rows), "approval": "approved"})
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        b = Accident.objects.get(report_number="32")
        self.assertEqual((b.status, b.reviewed_by), ("reviewed", self.admin))

    def test_same_file_twice_adds_nothing(self):
        from datetime import datetime
        rows = [["5", 2022, "Ashanti", None, datetime(2022, 1, 5), None, 0, 4, None, None]]
        r = self.upload(self.workbook(rows))
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        r = self.upload(self.workbook(rows))
        self.assertEqual((r.context["plan"]["n_new"], r.context["plan"]["n_duplicate"]), (0, 1), r.context["rows"])
        self.assertEqual(Accident.objects.count(), 1)

    def test_export_file_can_be_imported_back(self):
        import io
        from datetime import date
        a = Accident.objects.create(report_number="77", report_year=2023, region=self.region,
                                    accident_date=date(2023, 3, 4), severity=4, road_name="N6")
        a.vehicles.create(vehicle_no=1, vehicle_type=1, driver_name="Ama")
        exported = self.client.get("/export/xlsx/").content
        Accident.objects.all().delete()
        buf = io.BytesIO(exported)
        buf.name = "accidents.xlsx"
        r = self.upload(buf)
        self.assertEqual(r.context["plan"]["n_new"], 1, r.context["rows"])
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        b = Accident.objects.get()
        self.assertEqual((b.road_name, b.severity, b.vehicles.get().driver_name), ("N6", 4, "Ama"))

    def test_any_file_and_sheet_names_recognised_by_columns(self):
        import io
        from datetime import datetime
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.title = "Notes"
        wb.active.append(["anything", "at all"])
        ws = wb.create_sheet("Sheet7")          # reports, headings without form numbers
        ws.append(["Report Number", "report year", "Region", "Date of accident (day/month/year)",
                   "Accident severity"])
        ws.append(["31", 2024, "Ashanti", datetime(2024, 2, 3), 4])
        ws = wb.create_sheet("cars")
        ws.append(["accident", "Veh no.", "Vehicle type", "Sex"])
        ws.append(["31/2024", 1, 1, 1])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "kumasi data final (2).xlsx"
        r = self.upload(buf)
        self.assertEqual(r.context["plan"]["n_new"], 1, r.context.get("rows"))
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        a = Accident.objects.get()
        self.assertEqual((str(a), a.severity, a.vehicles.get().driver_sex), ("31/2024", 4, 1))

    def test_older_records_number_with_year_region_number_town_code(self):
        import io
        from datetime import datetime
        from openpyxl import Workbook
        kumasi = Town.objects.filter(district__region=self.region).first()
        Town.objects.filter(pk=kumasi.pk).update(name="Kumasi")
        wb = Workbook()
        ws = wb.active
        ws.append(["Report number", "Region", "Town/village code", "Date of accident (day/month/year)"])
        ws.append(["237/15", 1, 101, datetime(2015, 6, 7)])           # number/year, region number
        ws.append(["12/98", None, "0101", datetime(1998, 1, 2)])       # region from the code
        ws.append(["40", "Ashanti Region (1)", None, datetime(2016, 3, 4)])   # year from the date
        ws.append(["41/16", 99, None, datetime(2016, 3, 5)])           # no such region
        ws = wb.create_sheet("v")
        ws.append(["accident", "Veh no.", "Vehicle type"])
        ws.append(["237/15", 1, 1])
        ws.append(["237/2015", 2, 1])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "old.xlsx"
        r = self.upload(buf)
        plan = r.context["plan"]
        self.assertEqual((plan["n_new"], plan["n_error"], plan["orphans"]), (3, 1, 0), r.context["rows"])
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        a = Accident.objects.get(report_number="237")
        self.assertEqual((a.report_year, a.region, a.town_code, a.town.name, a.vehicles.count()),
                         (2015, self.region, "0101", "Kumasi", 2))
        b = Accident.objects.get(report_number="12")
        self.assertEqual((b.report_year, b.region), (1998, self.region))
        self.assertEqual(Accident.objects.get(report_number="40").report_year, 2016)

    def test_old_accident_database_file(self):
        import io
        from datetime import datetime
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Attendant_Circumstances"
        ws.append(["ACCIDENT KEY", "REPORT NUMBER", "REGION", "POLICE STATION", "NO VEHICLES INVOLVED",
                   "DATE", "TIME", "NO CASUALTIES KILLED", "NO CASUALTIES INJURED", "ACCIDENT SEVERITY",
                   "COLLISION TYPE", "HIT & RUN", "TOWN/VILLAGE CODE", "KILOMETRE POST", "100M",
                   "X CO-ORDINATE", "ACCIDENT DESCRIPTION"])
        ws.append([156742, "101/10", "01", "01086", 1, datetime(2010, 5, 18), "13:35", 0, 2, 2,
                   "09", 1, "0000", 32, 5, 0, "V1 KNOCKED DOWN A PED."])
        ws = wb.create_sheet("Vehicle_Details")
        ws.append(["ACCIDENT KEY", "VEHICLE REFERENCE NUMBER", "VEHICLE TYPE", "REGISTRATION NO",
                   "DRIVER SEX", "DRIVER/RIDER AGE", "DRIVER/RIDER INJURY", "PLACE OF ISSUE", "DRIVERS ERROR"])
        ws.append([156742, 1, "05", "05", "1", 45, "?", "08", "01"])
        ws = wb.create_sheet("Casualty_Details")
        ws.append(["ACCIDENT KEY", "CASUALTY CLASS", "VEHICLE REFERENCE NO", "CASUALTY SEX", "CASUALTY AGE",
                   "CASUALTY INJURY", "PASSENGER POSITION IN VEH", "PASSENGER ACTION", "PEDESTRIAN ACTION",
                   "PEDESTRIAN LOCATION", "DRINK/DRUGS"])
        ws.append([156742, 1, 1, 1, 45, 3, None, None, None, None, None])      # the driver
        ws.append([156742, 2, 1, 2, 30, 2, 4, 4, None, None, None])            # a passenger
        ws.append([156742, 3, 1, 1, 12, 2, None, None, 2, 4, 1])               # a pedestrian
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "NsawamPass.xlsx"
        r = self.upload(buf)
        plan = r.context["plan"]
        self.assertEqual((plan["n_new"], plan["drivers"], plan["station_codes"], plan["orphans"]),
                         (1, 1, 1, 0), r.context["rows"])
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        a = Accident.objects.get()
        self.assertEqual((a.report_number, a.report_year, a.region, a.collision_type, a.km, a.hundred_m),
                         ("101", 2010, self.region, 9, 32, 5))
        self.assertEqual((a.town_code, a.x_coordinate, a.accident_time.hour, a.police_station),
                         ("", "", 13, None))
        self.assertIn("01086", a.analyst_notes)
        v = a.vehicles.get()
        self.assertEqual((v.vehicle_type, v.registration_code, v.registration_no, v.driver_injury,
                          v.licence_place_of_issue, v.driver_age), (5, 5, "", None, "ER1", 45))
        ps, pd = a.passengers.get(), a.pedestrians.get()
        self.assertEqual((ps.position, ps.action, ps.severity), (4, 4, 2))
        self.assertEqual((pd.action, pd.location, pd.drink_drugs, pd.age), (2, 4, 1, 12))

    def flat_workbook(self):
        """The old database's one-sheet export: one row per accident x vehicle x casualty."""
        import io
        from datetime import datetime, time
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws.append(["No.", "ACCIDENT KEY", "REPORT NUMBER", "REGION", "POLICE STATION", "DATE", "TIME",
                   "ACCIDENT SEVERITY", "X CO-ORDINATE", "Casualtykey", "CASUALTY CLASS",
                   "VEHICLE REFERENCE NO", "CASUALTY AGE", "CASUALTY INJURY",
                   "VEHICLE REFERENCE NUMBER", "Vehiclekey", "VEHICLE TYPE", "DRIVER/RIDER AGE",
                   "Vehicle Registration"])
        acc = [7695, datetime(2026, 11, 20), "01", "01999", datetime(2020, 11, 8), time(8, 40), 2, "NA"]
        n = 0
        for cas in (["7695c1", 1, 1, 36, 2], ["7695c2", 2, 1, 26, 3]):   # driver, passenger
            for veh in ([1, "7695v1", "01", 36, "0"], [2, "7695v2", "05", 19, 1]):
                n += 1
                ws.append([n] + acc + cas + veh)
        ws.append([n + 1] + acc + ["7695c2", 2, 1, 26, 3] + [2, "7695v2", "06", 19, 1])   # differs
        # The same report number at another station, an accident without casualties.
        ws.append([n + 2, 8000, "11/20", "01", "01001", datetime(2020, 3, 1), None, 4, None,
                   "NA", "NA", "NA", "NA", "NA", 1, "8000v1", "01", 40, "NA"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "Testx.xlsx"
        return buf

    def test_one_sheet_database_file(self):
        r = self.upload(self.flat_workbook())
        plan = r.context["plan"]
        self.assertEqual((plan["n_new"], plan["n_error"], plan["drivers"]), (2, 0, 1), r.context["rows"])
        # The code list is not loaded in these tests, so both codes are unknown.
        self.assertEqual([(c["code"], c["reports"], c["region"], c["regions"])
                          for c in plan["unknown_codes"]],
                         [("01001", 1, "Ashanti", [("Ashanti", 1)]),
                          ("01999", 1, "Ashanti", [("Ashanti", 1)])])
        self.assertContains(r, "Police station codes not in the code list")
        notes = " ".join(n for row in r.context["rows"] for n in row["notes"])
        self.assertIn('Excel had changed "11/20" into a date', notes)
        self.assertIn("7695v2) is on several rows with different details", notes)
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        a = Accident.objects.get(analyst_notes__contains="01999")
        self.assertEqual((a.report_number, a.report_year, a.x_coordinate, a.police_station),
                         ("11", 2020, "", None))
        # The code and the region are shown where the station would be.
        self.assertContains(self.client.get("/accidents/"), "Code 01999 (not in the list), Ashanti")
        self.assertContains(self.client.get(f"/accidents/{a.pk}/"),
                            "Code 01999 - not in the code list (Ashanti Region)")
        self.assertEqual(sorted(a.vehicles.values_list("vehicle_type", flat=True)), [1, 5])
        self.assertEqual(sorted(a.vehicles.values_list("vehicle_no", "registered_in")),
                         [(1, 1), (2, 2)])                    # 0 = Ghana, 1 = foreign
        self.assertEqual(list(a.passengers.values_list("age", "severity")), [(26, 3)])
        b = Accident.objects.exclude(pk=a.pk).get()
        self.assertEqual((str(b), b.passengers.count(), b.vehicles.count()), ("11/2020", 0, 1))
        r = self.upload(self.flat_workbook())                      # again: nothing new
        self.assertEqual((r.context["plan"]["n_new"], r.context["plan"]["n_duplicate"]), (0, 2))

    def test_same_report_number_at_other_stations_is_a_different_report(self):
        from datetime import date
        from .models import PoliceStation
        nsawam = PoliceStation.objects.create(region=self.region, name="Nsawam")
        suhum = PoliceStation.objects.create(region=self.region, name="Suhum")
        make = lambda st, **kw: Accident.objects.create(                      # noqa: E731
            report_number="2", report_year=2024, region=self.region, police_station=st,
            accident_date=date(2024, 1, 2), **kw)
        a, b = make(nsawam), make(suhum, accident_time="10:00")
        self.assertEqual(list(a.possible_duplicates()), [])
        c = make(nsawam, accident_time="11:00")
        self.assertEqual(list(a.possible_duplicates()), [c])
        # No station: told apart by the station code kept in the notes.
        x = make(None, analyst_notes="Police station code: 01999", accident_time="12:00")
        y = make(None, analyst_notes="Police station code: 01001", accident_time="13:00")
        self.assertEqual(list(x.possible_duplicates()), [])
        # The importer: reports already saved at another station do not block the import.
        r = self.upload(self.flat_workbook())
        self.assertEqual(r.context["plan"]["n_new"], 2)
        self.assertNotIn(y, b.possible_duplicates())

    def test_numbers_with_leading_zeros_are_the_same(self):
        import io
        from datetime import date, datetime
        from openpyxl import Workbook
        forms = ["01", "1", 1, 1.0, "1.0", "001", "Region 01", "Ashanti Region (01)"]
        wb = Workbook()
        wb.active.append(["Report number", "Region", "Date of accident (day/month/year)"])
        for i, f in enumerate(forms, start=1):
            wb.active.append([f"{100 + i}/20", f, datetime(2020, 1, i)])
        wb.active.append(["06/20", "01", datetime(2020, 2, 1)])
        wb.active.append(["6/20", "1", datetime(2020, 2, 2)])        # the same report
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "zeros.xlsx"
        r = self.upload(buf)
        self.assertEqual({row["region"].name for row in r.context["rows"] if row["region"]},
                         {"Ashanti"})
        plan = r.context["plan"]
        self.assertEqual((plan["n_new"], plan["n_error"]), (len(forms) + 1, 1), r.context["rows"])
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        self.assertTrue(Accident.objects.filter(report_number="6", report_year=2020).exists())
        # A report saved earlier as "06" is still found as a possible duplicate of "6".
        old = Accident.objects.create(report_number="06", report_year=2021, region=self.region,
                                      accident_date=date(2021, 1, 1))
        new = Accident.objects.create(report_number="6", report_year=2021, region=self.region,
                                      accident_date=date(2021, 1, 2))
        self.assertEqual(list(new.possible_duplicates()), [old])

    def test_old_database_quirks_do_not_block_reports(self):
        import io
        from datetime import datetime
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(["ACCIDENT KEY", "REPORT NUMBER", "REGION", "DATE", "KILOMETRE POST", "100M",
                   "Casualtykey", "CASUALTY CLASS", "CASUALTY INJURY", "VEHICLE REFERENCE NUMBER",
                   "Vehiclekey", "VEHICLE TYPE"])
        ws.append([1, "07/24/2026", "01", datetime(2024, 1, 29), 73.5, None, "1c1", 2, 0, 1, "1v1", 1])
        ws.append([2, "07/24/2026", "01", datetime(2024, 5, 1), 7, 2, "2c1", "NA", 0, 1, "2v1", 1])
        ws.append([3, "24/09/2026", "01", datetime(2024, 3, 3), 0.25, 4, "NA", "NA", "NA", 1, "3v1", 1])
        ws.append([4, "512", "01", datetime(2024, 9, 5), None, None, "NA", "NA", "NA", 1, "4v1", 1])
        ws.append([5, "512/24", "01", datetime(2024, 12, 6), None, None, "NA", "NA", "NA", 1, "5v1", 1])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "2024.xlsx"
        r = self.upload(buf)
        plan = r.context["plan"]
        self.assertEqual((plan["n_new"], plan["n_error"]), (5, 0), r.context["rows"])
        by_row = {row["row"]: row for row in r.context["rows"]}
        self.assertEqual([by_row[n]["ref"] for n in (2, 3, 4, 5, 6)],
                         ["7/2024", "7/2024", "9/2024", "512/2024", "512/2024"])
        self.assertTrue(any("also on row 3 (accident key 2)" in n for n in by_row[2]["notes"]))
        self.assertTrue(any("casualty 2c1 is left out" in n for n in by_row[3]["notes"]))
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        a = Accident.objects.get(report_number="7", accident_date__month=1)
        self.assertEqual((a.km, a.hundred_m, a.pedestrians.count() + a.passengers.count()), (73, 5, 1))
        self.assertEqual(a.passengers.get().severity, 9)              # 0 = injured
        b = Accident.objects.get(report_number="9")
        self.assertEqual((b.km, b.hundred_m), (0, 4))                 # 100m kept as written
        self.assertEqual(Accident.objects.filter(report_number="512").count(), 2)
        self.assertEqual(len(a.possible_duplicates()), 1)             # shown, to be checked
        r = self.upload(io.BytesIO(buf.getvalue()))                   # again: nothing new
        self.assertEqual((r.context["plan"]["n_new"], r.context["plan"]["n_duplicate"]), (0, 5))

    def test_unknown_station_codes_page_links_reports(self):
        from .models import PoliceStation, StationCode
        r = self.upload(self.flat_workbook())
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        r = self.client.get("/station-codes/unknown/")
        self.assertContains(r, "01999")
        self.assertEqual([(c["code"], c["reports"], c["station"]) for c in r.context["rows"]],
                         [("01001", 1, None), ("01999", 1, None)])
        st = PoliceStation.objects.create(region=self.region, name="Test Station")
        StationCode.objects.create(code="01999", station=st)
        self.assertContains(self.client.get("/station-codes/unknown/"), "Link reports")
        self.client.post("/station-codes/unknown/", {"code": "01999"})
        a = Accident.objects.get(police_station=st)
        self.assertNotIn("Police station code", a.analyst_notes)
        self.assertEqual([c["code"] for c in self.client.get("/station-codes/unknown/").context["rows"]],
                         ["01001"])

    def test_large_file_sent_in_pieces(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        data = self.flat_workbook().getvalue()
        size = 1000
        total = -(-len(data) // size)
        for i in range(total):
            r = self.client.post("/import/chunk/", {
                "upload_id": "abc123", "index": i, "total": total,
                "chunk": SimpleUploadedFile("part", data[i * size:(i + 1) * size])})
            self.assertEqual(r.status_code, 200)
        r = self.client.post("/import/", {"upload_id": "abc123", "total": total, "name": "big.xlsx", "approval": "approved"})
        self.assertEqual(r.context["plan"]["n_new"], 2)
        self.assertContains(r, "big.xlsx")
        r = self.client.post("/import/", {"upload_id": "abc123", "total": total, "name": "big.xlsx", "approval": "approved"})
        self.assertContains(r, "did not arrive")                     # pieces are used once
        r = self.client.post("/import/chunk/", {"upload_id": "../x", "index": 0, "total": 1,
                                                "chunk": SimpleUploadedFile("part", b"1")})
        self.assertEqual(r.status_code, 400)

    def test_file_that_is_not_accident_data_is_refused(self):
        import io
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.append(["Staff name", "Salary", "Region"])
        wb.active.append(["Ama", 1000, "Ashanti"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "accidents.xlsx"
        self.assertContains(self.upload(buf), "does not look like accident data")
        self.assertEqual(Accident.objects.count(), 0)

    def test_not_excel_and_analyst_blocked(self):
        import io
        buf = io.BytesIO(b"hello")
        buf.name = "notes.xlsx"
        self.assertContains(self.upload(buf), "not an Excel")
        full_account("analyst", password="pw-12345-test")
        self.client.login(username="analyst", password="pw-12345-test")
        self.assertRedirects(self.client.get("/import/"), "/accidents/")


class FatalityIndexTests(TestCase):
    """The Fatality Index study (foreign- against Ghanaian-registered vehicles)."""

    def test_figures_match_the_analysis_workbook(self):
        # Obj4_Analysis of the 2020-2024 file: a=271, b=1131, c=11538, d=66963.
        from . import fatality as fx
        r = fx.compare(271, 1131, 11538, 66963, 0.05)
        for key, want in (("z", 4.843572059855647), ("p_z", 1.2752544127359045e-06),
                          ("chi2", 23.460190299014283), ("yates", 23.093893960325236),
                          ("p_yates", 1.542798633013562e-06), ("p_fisher", 2.8899303656537057e-06),
                          ("phi", 0.017135004490722822), ("excess", 64.9354148354798),
                          ("min_expected", 207.20395980125903)):
            self.assertAlmostEqual(r[key] / want, 1, places=6, msg=key)
        for key, want in (("diff", (4.631627306382299, 2.5498318380867953, 6.713422774677802)),
                          ("rr", (1.3151216633544087, 1.1801885141237778, 1.465481970656319)),
                          ("or", (1.3906282688089133, 1.2162026826285022, 1.590069656671842))):
            for got, w in zip(r[key], want):
                self.assertAlmostEqual(got, w, places=9, msg=key)
        self.assertAlmostEqual(r["rows"][0]["low"], 17.34745427411072, places=9)   # Wilson
        self.assertAlmostEqual(r["rows"][1]["high"], 14.94732477826311, places=9)
        self.assertTrue(r["significant"])
        y = fx.by_year({2020: (71, 267, 2420, 14974), 2021: (60, 190, 2685, 13301),
                        2022: (48, 245, 2135, 13651), 2023: (50, 215, 1996, 10643),
                        2024: (42, 214, 2302, 14394)})
        self.assertAlmostEqual(y["mh_or"], 1.3936839040588431, places=9)
        self.assertAlmostEqual(y["cmh"], 23.71065822955131, places=9)
        self.assertEqual((y["higher"], y["compared"]), (5, 5))
        self.assertAlmostEqual(fx.fisher_p(3, 1, 1, 3), 0.48571428571428565, places=12)   # 4x4 table

    def test_page_groups_crashes_by_their_vehicles(self):
        from datetime import date
        from .models import PassengerCasualty, PedestrianCasualty
        region = Region.objects.create(name="Ashanti")
        user = full_account("an", password="pw-12345-test")

        def crash(n, regs, killed, injured, year=2021):
            a = Accident.objects.create(report_number=str(n), report_year=year, region=region,
                                        accident_date=date(year, 5, 1))
            for i, (reg_in, reg_code) in enumerate(regs, start=1):
                a.vehicles.create(vehicle_no=i, registered_in=reg_in, registration_code=reg_code,
                                  driver_injury=4)
            for _ in range(killed):
                PassengerCasualty.objects.create(accident=a, severity=1)
            for _ in range(injured):
                PedestrianCasualty.objects.create(accident=a, severity=9)
            return a

        crash(1, [(1, None), (2, None)], 2, 3)          # a foreign vehicle: foreign group
        crash(2, [(None, 12)], 1, 1)                    # registration code 12: foreign
        crash(3, [(1, None), (None, 5)], 1, 9)          # all Ghanaian
        crash(4, [(1, None)], 0, 10, year=2022)         # Ghanaian
        crash(5, [(1, None), (None, None)], 5, 0)       # one not known: left out
        g = Accident.objects.get(report_number="3").vehicles.get(vehicle_no=1)
        g.driver_injury = 1                             # a killed driver is a casualty too
        g.save()
        self.client.login(username="an", password="pw-12345-test")
        r = self.client.get("/analysis/foreign-vehicles/").context["r"]
        self.assertEqual([(x["label"], x["killed"], x["total"]) for x in r["rows"]],
                         [("Foreign", 3, 7), ("Ghanaian", 2, 21), ("Total", 5, 28)])
        self.assertEqual((r["left_out"], r["crashes"]["left_out"]), (5, 1))
        self.assertEqual([(y["year"], y["n1"], y["n2"]) for y in r["years"]["rows"]],
                         [(2021, 7, 11), (2022, 0, 10)])
        page = self.client.get("/analysis/foreign-vehicles/?alpha=0.01")
        self.assertContains(page, "Result statement")
        self.assertContains(page, "99% CI")
        csv_text = self.client.get("/analysis/foreign-vehicles/?download=csv").content.decode()
        self.assertIn("Foreign,3,4,7", csv_text)
        self.assertContains(self.client.get("/analysis/"), "/analysis/foreign-vehicles/")


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class StationCodeTests(TestCase):
    """Police station codes (04086 = Eastern, Nsawam): loader, import, form, page data."""

    @classmethod
    def setUpTestData(cls):
        from django.core.management import call_command
        from .models import PoliceStation
        cls.boss = full_account("boss", password="pw-12345-test", is_staff=True,
                                            is_superuser=True)
        cls.eastern = Region.objects.create(name="Eastern")
        cls.bono_east = Region.objects.create(name="Bono East")
        Region.objects.create(name="Bono")
        cls.suhum = PoliceStation.objects.create(region=cls.eastern, name="Suhum Police Station",
                                                 source="osm:node/1")
        call_command("load_station_codes", verbosity=0)
        call_command("load_station_codes", verbosity=0)          # twice changes nothing

    def station(self, code):
        from .models import StationCode
        return StationCode.objects.get(code=code).station

    def test_loader_matches_adds_and_joins_old_and_new_codes(self):
        self.assertEqual(self.station("04091"), self.suhum)                 # found by name
        nsawam = self.station("04086")
        self.assertEqual((nsawam.name, nsawam.region, nsawam.verified),
                         ("Nsawam Police Station", self.eastern, True))    # added
        self.assertEqual(self.station("02041"), self.station("12001"))      # Techiman, old and new
        self.assertEqual(self.station("12001").region, self.bono_east)

    def test_loader_corrects_codes_when_the_list_changes(self):
        """A code saved under an earlier, wrong name moves to the right station."""
        from django.core.management import call_command
        from .models import PoliceStation, StationCode
        nsawam, suhum = self.station("04086"), self.station("04091")
        StationCode.objects.filter(code="04086").update(station=suhum)     # wrong station
        misread = PoliceStation.objects.create(region=self.eastern, name="Kurankam Police Station",
                                               source="codes", verified=True)
        StationCode.objects.filter(code="04003").update(station=misread)   # misread name
        call_command("load_station_codes", verbosity=0)
        self.assertEqual(self.station("04086"), nsawam)
        self.assertEqual(self.station("04003").name, "Nkurakan Police Station")
        self.assertEqual(self.station("04091"), suhum)

    def test_admin_home_offers_the_update_and_runs_it(self):
        from .models import StationCode
        StationCode.objects.filter(code="04086").delete()                  # as on an old database
        self.client.login(username="boss", password="pw-12345-test")
        self.assertContains(self.client.get("/admin/"), "Update the database")
        r = self.client.post("/update-database/", follow=True)
        self.assertContains(r, "The database is up to date")
        self.assertTrue(StationCode.objects.filter(code="04086").exists())
        self.assertNotContains(self.client.get("/admin/"), "Update the database")
        self.client.logout()
        full_account("kofi", password="pw-12345-test")
        self.client.login(username="kofi", password="pw-12345-test")
        self.client.post("/update-database/")
        self.assertFalse(self.client.get("/admin/").status_code == 200)

    def test_import_and_form_use_the_code(self):
        import io
        from datetime import datetime
        from openpyxl import Workbook
        from .forms import AccidentForm
        wb = Workbook()
        wb.active.append(["Report number", "Region", "Police station", "Date of accident (day/month/year)"])
        wb.active.append(["5/22", 4, 4086, datetime(2022, 3, 4)])
        wb.active.append(["6/22", 4, "04999", datetime(2022, 3, 5)])       # not on the list
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = "codes.xlsx"
        self.client.login(username="boss", password="pw-12345-test")
        r = self.client.post("/import/", {"file": buf, "approval": "approved"})
        self.assertEqual((r.context["plan"]["n_new"], r.context["plan"]["station_codes"]), (2, 1))
        self.client.post("/import/", {"token": r.context["token"], "approval": "approved"})
        self.assertEqual(Accident.objects.get(report_number="5").police_station, self.station("04086"))
        other = Accident.objects.get(report_number="6")
        self.assertIsNone(other.police_station)
        self.assertIn("04999", other.analyst_notes)

        data = {"report_number": "7", "report_year": "2022", "region": self.eastern.pk,
                "accident_date": "2022-06-07", "num_vehicles": 1, "killed": 0, "injured": 0}
        f = AccidentForm({**data, "station_code": "4086"})
        f.is_valid()
        self.assertEqual(f.cleaned_data["police_station"], self.station("04086"))
        f = AccidentForm({**data, "station_code": "04999"})
        f.is_valid()
        self.assertIn("station_code", f.errors)

        row = [s for s in self.client.get("/api/locations.json").json()["stations"]
               if s[0] == self.station("12001").pk][0]
        self.assertEqual(row[7], "02041 12001")


class GeoFileTests(TestCase):
    def test_boundary_ids_follow_this_database(self):
        from django.core.cache import cache
        cache.clear()
        # Regions numbered differently from the PC that built the files.
        Region.objects.create(name="Placeholder")
        call_command("seed_locations", stdout=open(os.devnull, "w"))
        Region.objects.filter(name="Placeholder").delete()
        full_account("analyst", password="pw-12345-test")
        self.client.login(username="analyst", password="pw-12345-test")
        ashanti = Region.objects.get(name="Ashanti")
        d = District.objects.create(region=ashanti, name="Kumasi Metropolitan")
        regions = self.client.get("/api/geo/regions.json").json()
        ids = {f["properties"]["name"]: f["properties"]["id"] for f in regions["features"]}
        self.assertEqual(ids["Ashanti"], ashanti.pk)
        districts = self.client.get("/api/geo/districts.json").json()
        kma = [f["properties"] for f in districts["features"] if f["properties"]["name"] == d.name]
        if kma:
            self.assertEqual((kma[0]["id"], kma[0]["region_id"]), (d.pk, ashanti.pk))
        self.assertEqual(self.client.get("/api/geo/ghana.json").status_code, 200)
        self.assertEqual(self.client.get("/api/geo/secrets.json").status_code, 404)
