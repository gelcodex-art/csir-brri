import re
import secrets
from datetime import date
from decimal import Decimal

from django import forms
from django.conf import settings
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.forms import inlineformset_factory
from django.utils.safestring import mark_safe

from . import codebook as cb
from .analysis import parse_date
from . import ghana_grid
from . import station_codes as sc
from .importer import _full_year, _split_ref, plain_number
from .models import (Accident, PassengerCasualty, PedestrianCasualty, PoliceStation, Region,
                     Vehicle)

YES_NO = [("", "---------"), ("true", "Y"), ("false", "N")]
BLANK = "Select..."      # shown in a dropdown until an option is chosen


def _code_list(choices, current):
    """Dropdown choices; a saved value that is not in the manual's list stays selectable."""
    known = {c for c, _ in choices}
    extra = [(current, f"{current} (not in the code list)")] if current and current not in known else []
    return [("", BLANK)] + choices + extra


def _limit(form, ranges):
    """Numbers outside believable limits are refused, with the limits in the message.
    ranges: {field name: (lowest, highest)}. The page's number boxes get min/max too."""
    for name, (lo, hi) in ranges.items():
        field = form.fields.get(name)
        if field is None:
            continue
        def check(value, lo=lo, hi=hi):
            if value is not None and not lo <= value <= hi:
                raise forms.ValidationError(f"Must be between {lo} and {hi}.", code="range")
        field.validators.append(check)
        field.widget.attrs.update({"min": lo, "max": hi})


# Believable limits for numbers typed on the form (see _limit).
ACCIDENT_RANGES = {"num_vehicles": (1, 30), "killed": (0, 200), "injured": (0, 500),
                   "road_width_m": (1, 100), "km": (0, 999), "hundred_m": (0, 9)}
DRIVER_AGE = (10, 100)
PERSON_AGE = (0, 110)


def _style(form):
    for name, field in form.fields.items():
        w = field.widget
        if isinstance(w, forms.Select):
            w.attrs.setdefault("class", "inp")
            if getattr(field, "empty_label", None) is not None:      # region, station
                field.empty_label = BLANK
            elif not isinstance(w, forms.NullBooleanSelect):
                choices = list(field.choices)
                if choices and choices[0][0] == "":
                    field.choices = [("", BLANK)] + choices[1:]
        elif isinstance(w, forms.Textarea):
            w.attrs.update({"class": "inp", "rows": 3})
        elif not isinstance(w, (forms.CheckboxInput, forms.ClearableFileInput)):
            w.attrs.setdefault("class", "inp")


class FirstAdminForm(UserCreationForm):
    """Creates the very first account, which is always an administrator."""
    setup_code = forms.CharField(label="Setup code", widget=forms.PasswordInput,
                                 help_text="The DJANGO_SETUP_CODE value set for this site.")

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["first_name", "last_name", "email", "username"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not settings.FIRST_ADMIN_CODE:
            del self.fields["setup_code"]
        for name in ("first_name", "last_name"):
            self.fields[name].required = True
        self.fields["username"].help_text = "The name you will log in with."
        self.fields["password1"].help_text = "At least 8 characters, and not only numbers."
        self.fields["password2"].help_text = ""
        _style(self)

    def clean_setup_code(self):
        code = self.cleaned_data["setup_code"]
        if not secrets.compare_digest(code.encode(), settings.FIRST_ADMIN_CODE.encode()):
            raise forms.ValidationError("That setup code is not correct.")
        return code

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = user.is_superuser = True
        if commit:
            user.save()
        return user


class DateBoxInput(forms.TextInput):
    """A date typed as dd/mm/yyyy, with a calendar button (same box as the filters; datebox.js)."""

    def __init__(self, attrs=None):
        super().__init__({"placeholder": "dd/mm/yyyy", "inputmode": "numeric", "autocomplete": "off",
                          "maxlength": "10", **(attrs or {})})

    def format_value(self, value):
        return value.strftime("%d/%m/%Y") if isinstance(value, date) else value

    def render(self, name, value, attrs=None, renderer=None):
        box = super().render(name, value, attrs, renderer)
        label = "Choose the date from a calendar"
        return mark_safe(
            f'<span class="datebox">{box}<button type="button" class="cal" aria-label="{label}" '
            'tabindex="-1"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" '
            'width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/></svg></button>'
            '<input type="date" class="cal-native" tabindex="-1" aria-hidden="true"></span>')


class DayMonthYearField(forms.DateField):
    """Day/month/year in any of the ways people type it: 18/12/2025, 18-12-25, 181225, 18122025."""
    widget = DateBoxInput

    def to_python(self, value):
        if value in self.empty_values:
            return None
        if isinstance(value, date):
            return value
        day = parse_date(str(value))
        if day is None:
            raise forms.ValidationError("Type the date as day/month/year, for example 18/12/2025 "
                                        "or 181225.", code="invalid")
        return day


# Not asked when entering a report (to make entry faster). Values already saved,
# e.g. from an import, are kept and still shown on the report page.
HIDDEN_ON_FORM = ["speed_limit"]


class AccidentForm(forms.ModelForm):
    new_police_station = forms.CharField(
        label="Station not in the list? Type its name", max_length=120, required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. Dzodze Police Station"}),
        help_text="It is added to the station list (marked unverified) for this region.")

    # 3 The station as its code (04086): the page then chooses the region and station.
    station_code = forms.CharField(
        label="3 Police station code", max_length=5, required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. 04086", "inputmode": "numeric",
                                      "autocomplete": "off"}),
        help_text="If the report gives the station as a code, type it here: the region and "
                  "the station are chosen for you. Otherwise choose the station below.")

    # 5-7 Day/Month/Year are one date picker. 8 Day of week is worked out from it.
    day_of_week_display = forms.CharField(
        label="8 Day of week", required=False, disabled=True,
        help_text="Filled in automatically from the date.")

    # Asked first (pop-up on a new report, with 4 No. of vehicles): everyone killed or
    # injured - drivers, passengers and pedestrians. Not stored: once the people are
    # entered it equals 10 + 11. checks.py reminds if the people entered do not add up.
    num_casualties = forms.IntegerField(
        label="No. of casualties (killed or injured)", min_value=0, max_value=500, required=False,
        help_text="Drivers, passengers and pedestrians killed or injured. 0 if no one was hurt.")

    HIDDEN_ON_FORM = HIDDEN_ON_FORM

    # Sections follow the paper form. The vehicle, passenger and pedestrian
    # tables (29-58) are shown between SECTIONS[:6] and SECTIONS[6:].
    LOCATION_SECTION = "Site location"
    SECTIONS = [
        ("Report (1)", ["report_number", "report_year"]),
        ("Where (2-3)", ["region", "road_name", "station_code", "police_station",
                         "new_police_station"]),
        ("Vehicles, date & time (4-9)", ["num_vehicles", "accident_date", "day_of_week_display", "accident_time"]),
        ("Casualties & severity (10-12)", ["num_casualties", "killed", "injured", "severity"]),
        ("Road & conditions (13-22)", ["weather", "light_conditions", "road_description",
                                       "bridge_river_name", "road_surface_type", "shoulder_type",
                                       "shoulder_condition", "road_separation", "road_width_m",
                                       "road_type", "surface_condition", "surface_repair"]),
        ("Junction & collision (23-28)", ["location_type", "traffic_control", "collision_type",
                                          "hit_and_run", "roadworks", "collision_code",
                                          "speed_limit"]),
        ("Location coding (59-68)", ["loc_type", "town_code", "km", "hundred_m",
                                     "route_number", "x_coordinate", "y_coordinate",
                                     "node_1", "node_2", "direction", "landmark"]),
        ("Description & sketches (69)", ["police_description", "scene_sketch", "site_sketch"]),
        # Last on the form. Drawn by _location.html: the typed description plus the map pin.
        (LOCATION_SECTION, ["site_location_text", "latitude", "longitude"]),
    ]
    SECTIONS_BEFORE_PEOPLE = 6
    # Form-only fields -> what the record detail page shows instead.
    DETAIL_FIELDS = {"day_of_week_display": "day_of_week", "new_police_station": None,
                     "station_code": None, "num_casualties": None}

    class Meta:
        model = Accident
        # District and town are not entered: the district is worked out from the map pin.
        exclude = ["client_uuid", "status", "analyst_notes", "created_by", "reviewed_by",
                   "district", "town", *HIDDEN_ON_FORM]
        field_classes = {"accident_date": DayMonthYearField}
        labels = {"accident_date": "5-7 Date of accident", "site_location_text": "Describe the place"}
        help_texts = {"site_location_text": "The landmark or junction as the police wrote it, "
                                            "e.g. Tech Roundabout, or 200 m past Ejisu junction "
                                            "towards Kumasi."}
        widgets = {
            # The pin is kept as GPS latitude/longitude for the maps, but people see and
            # type 64 X / 65 Y on the Ghana National Grid; the page keeps them in step.
            "latitude": forms.HiddenInput(),
            "longitude": forms.HiddenInput(),
            "accident_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)
        if self.instance.accident_date:
            self.initial["day_of_week_display"] = self.instance.get_day_of_week_display() or ""
        _limit(self, ACCIDENT_RANGES)
        self.fields["accident_date"].widget.attrs.update(
            {"data-min": "1990-01-01", "data-max": date.today().isoformat()})
        self.fields["accident_date"].help_text = "Day, month, year. You can type 181225 or 18122025."
        self.fields["day_of_week_display"].widget.attrs.update(
            {"readonly": True, "tabindex": "-1", "placeholder": "Set from the date"})
        # 10-12 are typed from the report; the page fills in what follows from the
        # number of casualties (app.js). checks.py verifies them on save.
        if self.instance.pk and not self.is_bound:
            self.initial["num_casualties"] = (self.instance.killed or 0) + (self.instance.injured or 0)
        self.fields["killed"].help_text = "How many of the casualties died."
        self.fields["injured"].help_text = "Filled in from the number of casualties; change it if needed."
        self.fields["severity"].help_text = ("Chosen for you when someone was killed (1) or no one was "
                                             "hurt (4). Otherwise choose 2 or 3.")
        self.fields["bridge_river_name"].label = "15 Bridge - name of the river"
        self.fields["collision_code"].help_text = ("From the coding manual. The first digit is the kind "
                                                   "of collision (1 pedestrian, 4 head on, 5 rear end...).")
        if self.instance.police_station_id and not self.is_bound:
            mine = sc.codes_by_station().get(self.instance.police_station_id)
            if mine:
                self.initial["station_code"] = mine[0]
        # 64-65 X/Y on the Ghana National Grid (feet): the map pin fills them in.
        for name, example in (("x_coordinate", "673456"), ("y_coordinate", "732488")):
            self.fields[name].widget.attrs.update({"inputmode": "decimal", "autocomplete": "off",
                                                   "placeholder": f"e.g. {example}"})
        self.fields["x_coordinate"].help_text = ("Ghana National Grid, in feet. Filled in when you put "
                                                 "the pin on the map; or type X and Y and the pin moves.")
        if not self.is_bound and self.instance.latitude is not None and not (
                self.instance.x_coordinate or self.instance.y_coordinate):
            x, y = ghana_grid.to_grid(float(self.instance.latitude), float(self.instance.longitude))
            self.initial["x_coordinate"], self.initial["y_coordinate"] = f"{x:.0f}", f"{y:.0f}"
        # 1 Report number: reports are often written with the year attached (237/15).
        self.fields["report_number"].help_text = ("You can type it with the year, e.g. 237/15. "
                                                  "The year box is then filled in for you.")
        self.fields["report_number"].widget.attrs["placeholder"] = "e.g. 237 or 237/15"
        self.fields["report_year"].help_text = "Two digits are enough: 15 becomes 2015."
        # 2 Region: listed with its number from the coding manual (1 = Ashanti), in
        # number order, so the number can be typed on the keyboard to choose it.
        numbers = {name: number for name, (number, _) in cb.TOWN_CODES.items()}
        regions = sorted(Region.objects.all(), key=lambda r: (numbers.get(r.name, 99), r.name))
        self.fields["region"].choices = [("", BLANK)] + [
            (r.pk, f"{numbers[r.name]} - {r.name}" if r.name in numbers else r.name) for r in regions]
        self.fields["region"].help_text = "Choose the name, or type the region number (1 = Ashanti)."
        # 60 Town/village code: the manual's towns for the region chosen in 2.
        # The page swaps the list when the region changes (app.js, "town-codes").
        saved = self.instance.town_code or ""
        self.fields["town_code"] = forms.ChoiceField(
            label=Accident._meta.get_field("town_code").verbose_name, required=False,
            choices=_code_list(cb.town_code_choices(self._region_name()), saved),
            help_text="Towns from the coding manual for the region chosen in 2. "
                      "You can type the code, e.g. 0101.",
            widget=forms.Select(attrs={"class": "inp"}))

    def _region_name(self):
        rid = self.data.get(self.add_prefix("region")) if self.is_bound else (
            self.instance.region_id or self.initial.get("region"))
        try:
            return Region.objects.get(pk=int(rid)).name if rid else ""
        except (ValueError, TypeError, Region.DoesNotExist):
            return ""

    def town_codes(self):
        """{region id: [[code, label], ...]} for the page script."""
        names = dict(Region.objects.values_list("name", "id"))
        return {names[n]: cb.town_code_choices(n) for n in cb.TOWN_CODES if n in names}

    def _section_list(self, specs):
        return [(title, [self[n] for n in names if n in self.fields]) for title, names in specs]

    def location_section(self):
        return self.LOCATION_SECTION

    def sections(self):
        return self._section_list(self.SECTIONS)

    def sections_before_people(self):
        return self._section_list(self.SECTIONS[:self.SECTIONS_BEFORE_PEOPLE])

    def sections_after_people(self):
        return self._section_list(self.SECTIONS[self.SECTIONS_BEFORE_PEOPLE:])

    def clean_report_year(self):
        year = self.cleaned_data["report_year"]
        year = _full_year(year) if year is not None else year      # 15 -> 2015
        if year is not None and not 1990 <= year <= date.today().year + 1:
            raise forms.ValidationError(f"Must be between 1990 and {date.today().year + 1}.")
        return year

    def clean(self):
        data = super().clean()
        # "237/15" typed in the report number: number 237, year 2015.
        number, year = _split_ref(data.get("report_number") or "")
        if year:
            data["report_number"], data["report_year"] = number, year
            if "report_year" in self.errors:        # the year box was left empty
                del self.errors["report_year"]
        if data.get("report_number"):
            data["report_number"] = plain_number(data["report_number"])     # 06 -> 6
        acc_date = data.get("accident_date")
        if acc_date and acc_date > date.today():
            self.add_error("accident_date", "The accident date is in the future.")
        elif acc_date and acc_date.year < 1990:
            self.add_error("accident_date", "The accident date is before 1990 - check.")
        region = data.get("region")
        # 3 A station code is used when no station was chosen from the list.
        typed = (data.get("station_code") or "").strip()
        if typed and not data.get("police_station"):
            found = sc.stations_by_code().get(sc.clean_code(typed))
            if found is None:
                self.add_error("station_code", f"Station code {typed} is not in the code list. "
                                               "Choose the station from the list below.")
            else:
                data["police_station"] = found
                data["new_police_station"] = ""
        station = data.get("police_station")
        new_station = re.sub(r"\s+", " ", data.get("new_police_station") or "").strip()
        data["new_police_station"] = new_station
        if station and new_station:
            self.add_error("new_police_station",
                           "Choose a station from the list or type a new one, not both.")
        if station and region and station.region_id != region.id:
            self.add_error("police_station", "This police station is not in the selected region.")
        self._clean_location(data)
        acc_date = data.get("accident_date")
        report_year = data.get("report_year")
        if acc_date and report_year and abs(acc_date.year - report_year) > 1:
            self.add_error("report_year", "Report year is far from the accident date - check.")
        return data

    def _clean_location(self, data):
        """64-65 X/Y (Ghana National Grid, feet) and the map pin (latitude/longitude) agree.

        Typed X/Y are what the report says, so they set the pin; a pin without X/Y
        (placed with the page script off) fills them in.
        """
        texts = {n: (data.get(n) or "").strip() for n in ("x_coordinate", "y_coordinate")}
        nums = {n: ghana_grid.parse(t) for n, t in texts.items()}
        for n, t in texts.items():
            if t and nums[n] is None:
                self.add_error(n, "Type a number of feet, e.g. 673456.")
        if any(t and nums[n] is None for n, t in texts.items()):
            return
        x, y = nums["x_coordinate"], nums["y_coordinate"]
        if (x is None) != (y is None):
            self.add_error("y_coordinate" if y is None else "x_coordinate",
                           "Fill in both X and Y, or neither.")
            return
        if x is not None:
            lat, lng = ghana_grid.from_grid(x, y)
            for n in texts:
                data[n] = f"{nums[n]:.10g}"[:10]          # "673,456" -> "673456"
        else:
            lat, lng = data.get("latitude"), data.get("longitude")
            if (lat is None) != (lng is None):
                data["latitude"] = data["longitude"] = None
                return
            if lat is None:
                return
            x, y = ghana_grid.to_grid(float(lat), float(lng))
            data["x_coordinate"], data["y_coordinate"] = f"{x:.0f}", f"{y:.0f}"
        if not (4.5 <= lat <= 11.3 and -3.4 <= lng <= 1.3):
            self.add_error("x_coordinate", "This X/Y is outside Ghana - check the numbers "
                                           "(Ghana National Grid, in feet) or place the pin again.")
            return
        data["latitude"], data["longitude"] = Decimal(f"{lat:.6f}"), Decimal(f"{lng:.6f}")

    def resolve_new_station(self, user):
        """Return the station typed in 'new_police_station', creating it if needed."""
        name = self.cleaned_data.get("new_police_station")
        if not name:
            return None
        region = self.cleaned_data["region"]
        if not re.search(r"police|mttu|mttd|headquarters", name, re.I):
            name += " Police Station"
        existing = PoliceStation.objects.filter(region=region, name__iexact=name).first()
        if existing:
            return existing
        return PoliceStation.objects.create(
            region=region, name=name,
            source="user", verified=False, added_by=user)


class _RowForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)


class VehicleForm(_RowForm):
    class Meta:
        model = Vehicle
        # Not asked when entering (saved values are kept and shown on the report page).
        exclude = ["accident", "driver_name", "licence_issue_date", "licence_expiry_date"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # No default number: the page numbers each vehicle section (1, 2, 3...),
        # so every section shown counts as a vehicle, even with few details.
        # It is not shown either: the section title says "Vehicle 1", "Vehicle 2"...
        self.fields["vehicle_no"].initial = None
        self.fields["vehicle_no"].widget = forms.HiddenInput()
        # 43 Place of issue: the licence offices in the coding manual, stored as "AS1".
        self.fields["licence_place_of_issue"] = forms.ChoiceField(
            label="43 Place of issue", required=False,
            choices=_code_list([(k, f"{k} - {v}") for k, v in cb.LICENCE_PLACE.items()],
                               self.instance.licence_place_of_issue or ""),
            widget=forms.Select(attrs={"class": "inp"}))
        self.fields["registration_code"].help_text = "Filled in from the number plate. Change it if wrong."
        _limit(self, {"driver_age": DRIVER_AGE})


class _PersonForm(_RowForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _limit(self, {"age": PERSON_AGE, "vehicle_no": (1, 30)})


class PassengerForm(_PersonForm):
    class Meta:
        model = PassengerCasualty
        exclude = ["accident", "helmet_belt"]       # not asked when entering


class PedestrianForm(_PersonForm):
    class Meta:
        model = PedestrianCasualty
        exclude = ["accident", "nationality"]       # not asked when entering
        widgets = {"std": forms.NullBooleanSelect()}


VehicleFormSet = inlineformset_factory(Accident, Vehicle, form=VehicleForm, extra=0, can_delete=True)
PassengerFormSet = inlineformset_factory(Accident, PassengerCasualty, form=PassengerForm,
                                         extra=0, can_delete=True)
PedestrianFormSet = inlineformset_factory(Accident, PedestrianCasualty, form=PedestrianForm,
                                          extra=0, can_delete=True)


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Accident
        fields = ["status", "analyst_notes"]
        widgets = {"analyst_notes": forms.Textarea(attrs={"rows": 3, "class": "inp"}),
                   "status": forms.Select(attrs={"class": "inp"})}
