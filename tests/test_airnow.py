import datetime
import json
import os
from types import SimpleNamespace

import pytest

import airnow_api as aa
import airnow_nodes

KEY = "TESTKEY-0000-1111"

# The three records AirNow's new current-observations service really returned for ZIP 08090
# (captured 2026-12-16), trimmed to the fields the plugin uses plus the descriptive ones.
REAL = [
    {"dateObserved": "2026-12-16", "hourObserved": "12:00", "localTimeZone": "EST", "reportingAreaName": "Riverline",
     "siteID": "340150002", "siteName": "Clarksboro", "parameterName": "PM2.5", "nowcastAQI": 6,
     "aqiCategoryName": "Good", "reportingAgency": "New Jersey Dept. of Environmental Protection"},
    {"dateObserved": "2026-12-16", "hourObserved": "12:00", "localTimeZone": "EST", "reportingAreaName": "Riverline",
     "siteID": "340070010", "siteName": "South Camden", "parameterName": "OZONE", "nowcastAQI": 22,
     "aqiCategoryName": "Good", "reportingAgency": "New Jersey Dept. of Environmental Protection"},
    {"dateObserved": "2026-12-16", "hourObserved": "12:00", "localTimeZone": "EST", "reportingAreaName": "Riverline",
     "siteID": "421010048", "siteName": "NEW", "parameterName": "PM10", "nowcastAQI": 12,
     "aqiCategoryName": "Good", "reportingAgency": "Philadelphia Air Management Services"},
]
EPOCH_REAL = int(datetime.datetime(2026, 12, 16, 17, 0, tzinfo=datetime.timezone.utc).timestamp())  # 12:00 EST

BAD_KEY = {"WebServiceError": [{"Message": "Invalid API key"}]}                      # real, HTTP 401
BAD_ZIP = {"WebServiceError": [{"Message": "Invalid zipCode provided"}]}            # real, HTTP 400
NO_INPUT = {"WebServiceError": [{"Message": "One of the following inputs must be provided: zipcode, latitude/longitude"}]}


def rec(name, aqi, **kw):
    """A record shaped like the real ones, but with NO aqiCategoryName unless the test gives one, so tests that
    do not care about the category exercise the fallback path."""
    d = dict(REAL[0])
    d.pop("aqiCategoryName", None)
    d.update({"parameterName": name, "nowcastAQI": aqi})
    d.update(kw)
    return d


class Resp:
    def __init__(self, data=None, status=200):
        self._d, self.status_code = data, status

    def json(self):
        if self._d is None:
            raise ValueError("no json")
        return self._d


class World:
    """A fake AirNow whose answer the tests can change between refreshes."""

    def __init__(self):
        self.answer, self.exc, self.calls = Resp(REAL), None, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        if self.exc:
            raise self.exc
        return self.answer


class Notices(dict):
    def delete(self, key):
        self.pop(key, None)


class FakePoly:
    def __init__(self):
        self.Notices = Notices()
        self.added = []

    def getValidAddress(self, a):
        return a[:14]

    def getValidName(self, n):
        return n

    def addNode(self, node):
        self.added.append(node)


class FakeNode:
    def __init__(self, poly, primary, address, name):
        self.primary, self.address, self.name = primary, address, name
        self.applied, self.nodata = [], []

    def apply(self, v, force=False):
        self.applied.append((v, force))

    def apply_no_data(self, force=False):
        self.nodata.append(force)


@pytest.fixture
def env(monkeypatch):
    w = World()
    monkeypatch.setattr(aa.requests, "get", w.get)
    monkeypatch.setattr(airnow_nodes, "AirQualityNode", FakeNode)
    ctrl = SimpleNamespace(poly=FakePoly(), address="ctl")
    aa.set_config(ctrl, {"api_key": KEY, "zip_code": "08090"})
    return w, ctrl


def node(ctrl):
    return ctrl.aq["node"]


def no_key_in_notices(ctrl):
    assert all(KEY not in str(v) for v in ctrl.poly.Notices.values())


# ------------------------------------------------------------------ pure helpers

@pytest.mark.parametrize("aqi,cat", [(0, 1), (50, 1), (51, 2), (100, 2), (101, 3), (150, 3), (151, 4),
                                      (200, 4), (201, 5), (300, 5), (301, 6), (500, 6)])
def test_category_boundaries(aqi, cat):
    assert aa.category_for(aqi) == cat


def test_normalize_zip():
    assert aa.normalize_zip("08090") == "08090"
    assert aa.normalize_zip(" 08090-1234 ") == "08090"
    for bad in ("8090", "080900", "abcde", "", None, "08090-12"):
        assert aa.normalize_zip(bad) is None


def test_parse_time_real_and_timezones():
    assert aa.parse_time(REAL[0]) == EPOCH_REAL
    assert aa.parse_time(rec("PM2.5", 1, localTimeZone="EDT", hourObserved="13:00")) == EPOCH_REAL
    assert aa.parse_time(rec("PM2.5", 1, localTimeZone="PST", hourObserved="09:00")) == EPOCH_REAL
    assert aa.parse_time(rec("PM2.5", 1, localTimeZone="MARS")) is None
    assert aa.parse_time(rec("PM2.5", 1, dateObserved="soon")) is None
    assert aa.parse_time({}) is None


def test_summarize_real_answer():
    s = aa.summarize(REAL)
    assert s["aqi"] == 22 and s["category"] == 1 and s["category_source"] == "airnow"
    assert s["pollutant"] == 2 and s["pollutant_name"] == "OZONE"
    assert (s["pm25"], s["ozone"], s["pm10"]) == (6, 22, 12)
    assert s["updated"] == EPOCH_REAL and s["time_text"] == "2026-12-16 12:00 EST"
    assert s["area"] == "Riverline"


def test_summarize_worst_pollutant_sets_overall_and_category():
    # no category text in these records -> the breakpoint fallback sets the category
    s = aa.summarize([rec("PM2.5", 155), rec("OZONE", 40), rec("PM10", 90)])
    assert s["aqi"] == 155 and s["category"] == 4 and s["pollutant"] == 1
    assert s["category_source"] == "calculated"


def test_summarize_missing_pollutants_are_none():
    s = aa.summarize([rec("OZONE", 30)])
    assert s["pm25"] is None and s["pm10"] is None and s["ozone"] == 30


def test_summarize_skips_unusable_values():
    s = aa.summarize([rec("PM2.5", None), rec("OZONE", -1), rec("PM10", "n/a"), rec("CO", True), "junk", None,
                      rec("NO2", float("nan"))])
    assert s is None
    s = aa.summarize([rec("PM2.5", "17"), rec("OZONE", None)])
    assert s["aqi"] == 17 and s["ozone"] is None


def test_summarize_empty_and_none():
    assert aa.summarize([]) is None and aa.summarize(None) is None


def test_summarize_other_pollutants_and_unknown_names():
    assert aa.summarize([rec("NO2", 60)])["pollutant"] == 5
    assert aa.summarize([rec("CO", 60)])["pollutant"] == 4
    assert aa.summarize([rec("SO2", 60)])["pollutant"] == 6
    s = aa.summarize([rec("Radon", 60), rec("OZONE", 10)])
    assert s["pollutant"] == aa.OTHER_POLLUTANT and s["aqi"] == 60 and s["ozone"] == 10


def test_summarize_duplicate_pollutant_keeps_highest():
    s = aa.summarize([rec("PM2.5", 10), rec("PM2.5", 33), rec("PM2.5", 20)])
    assert s["pm25"] == 33 and s["aqi"] == 33


def test_summarize_without_a_known_timezone_still_works():
    s = aa.summarize([rec("PM2.5", 5, localTimeZone="MARS")])
    assert s["aqi"] == 5 and s["updated"] is None


# ------------------------------------------------------------------ category: AirNow's own text first

@pytest.mark.parametrize("text,code", [
    ("Good", 1), ("Moderate", 2), ("Unhealthy for Sensitive Groups", 3),
    ("Unhealthy", 4), ("Very Unhealthy", 5), ("Hazardous", 6),
    ("GOOD", 1), ("  moderate ", 2), ("unhealthy  for   sensitive groups", 3), ("very unhealthy", 5),
])
def test_category_from_airnow_names(text, code):
    assert aa.category_from_airnow(text) == code


@pytest.mark.parametrize("bad", [None, "", "   ", "Banana", "Unavailable", "No Data", 3, 1.5, True, [], {}])
def test_category_from_airnow_unusable_text_is_none(bad):
    assert aa.category_from_airnow(bad) is None


@pytest.mark.parametrize("text,aqi,code", [
    ("Good", 20, 1), ("Moderate", 70, 2), ("Unhealthy for Sensitive Groups", 120, 3),
    ("Unhealthy", 170, 4), ("Very Unhealthy", 250, 5), ("Hazardous", 350, 6),
])
def test_summarize_passes_airnows_category_through(text, aqi, code):
    s = aa.summarize([rec("PM2.5", aqi, aqiCategoryName=text)])
    assert s["category"] == code and s["category_source"] == "airnow"


def test_airnows_category_wins_when_it_disagrees_with_the_number():
    # AQI 40 would calculate to Good (1), but AirNow said Moderate: show what AirNow said.
    s = aa.summarize([rec("OZONE", 40, aqiCategoryName="Moderate")])
    assert s["aqi"] == 40 and s["category"] == 2 and s["category_source"] == "airnow"
    assert aa.category_for(40) == 1
    # ... and the other way round: AQI 120 would calculate to USG (3), AirNow said Good
    s = aa.summarize([rec("OZONE", 120, aqiCategoryName="Good")])
    assert s["aqi"] == 120 and s["category"] == 1


def test_category_comes_from_the_record_that_sets_the_aqi():
    s = aa.summarize([rec("PM2.5", 155, aqiCategoryName="Unhealthy"),
                      rec("OZONE", 40, aqiCategoryName="Hazardous"),
                      rec("PM10", 90, aqiCategoryName="Moderate")])
    assert s["pollutant"] == 1 and s["category"] == 4


def test_duplicate_pollutant_uses_the_highest_records_category():
    s = aa.summarize([rec("PM2.5", 10, aqiCategoryName="Good"),
                      rec("PM2.5", 60, aqiCategoryName="Moderate"),
                      rec("PM2.5", 20, aqiCategoryName="Good")])
    assert s["aqi"] == 60 and s["category"] == 2


@pytest.mark.parametrize("kw", [{}, {"aqiCategoryName": None}, {"aqiCategoryName": ""},
                                {"aqiCategoryName": "Banana"}, {"aqiCategoryName": 3}])
def test_missing_or_unrecognized_category_falls_back_to_the_number(kw):
    s = aa.summarize([rec("PM2.5", 120, **kw)])
    assert s["category"] == 3 and s["category_source"] == "calculated"


def test_fallback_only_affects_the_record_that_sets_the_aqi():
    # the top record has no usable text (fallback), a lower record's text must not be used instead
    s = aa.summarize([rec("PM2.5", 155, aqiCategoryName="Banana"), rec("OZONE", 40, aqiCategoryName="Good")])
    assert s["category"] == 4 and s["category_source"] == "calculated"


# ------------------------------------------------------------------ fetch

def test_fetch_success_sends_expected_request(env):
    w, ctrl = env
    assert aa.fetch(KEY, "08090") == REAL
    url, params = w.calls[0]
    assert url == "https://www.airnowapi.org/aq/observation/current/ziplatlong/"
    assert params == {"format": "application/json", "zipCode": "08090", "API_KEY": KEY}


def test_fetch_empty_list_is_not_an_error(env):
    w, ctrl = env
    w.answer = Resp([])
    assert aa.fetch(KEY, "08090") == []


def test_fetch_bad_key_real_shape(env):
    w, ctrl = env
    w.answer = Resp(BAD_KEY, 401)
    with pytest.raises(aa.AirNowError) as e:
        aa.fetch(KEY, "08090")
    assert e.value.kind == "key" and "Invalid API key" in str(e.value)


def test_fetch_bad_zip_real_shape(env):
    w, ctrl = env
    w.answer = Resp(BAD_ZIP, 400)
    with pytest.raises(aa.AirNowError) as e:
        aa.fetch(KEY, "00000")
    assert e.value.kind == "zip"


def test_fetch_other_service_errors(env):
    w, ctrl = env
    w.answer = Resp(NO_INPUT, 400)
    with pytest.raises(aa.AirNowError) as e:
        aa.fetch(KEY, "08090")
    assert e.value.kind == "service"
    w.answer = Resp(None, 503)
    with pytest.raises(aa.AirNowError) as e:
        aa.fetch(KEY, "08090")
    assert e.value.kind == "service" and "503" in str(e.value)
    w.answer = Resp({"something": "else"}, 200)
    with pytest.raises(aa.AirNowError) as e:
        aa.fetch(KEY, "08090")
    assert e.value.kind == "format"
    w.answer = Resp(None, 200)
    with pytest.raises(aa.AirNowError) as e:
        aa.fetch(KEY, "08090")
    assert e.value.kind == "format"


def test_fetch_network_error_never_leaks_the_key(env):
    w, ctrl = env
    w.exc = aa.requests.ConnectionError("Max retries exceeded with url: /x?API_KEY=%s&zipCode=08090" % KEY)
    with pytest.raises(aa.AirNowError) as e:
        aa.fetch(KEY, "08090")
    assert e.value.kind == "network" and KEY not in str(e.value) and "ConnectionError" in str(e.value)


# ------------------------------------------------------------------ refresh flows

def test_good_lookup_creates_node_and_applies(env):
    w, ctrl = env
    aa.refresh(ctrl, True)
    assert ctrl.poly.added == [node(ctrl)]
    n = node(ctrl)
    assert (n.primary, n.address, n.name) == ("ctl", "aqi", "Air Quality")
    v, force = n.applied[-1]
    assert v["aqi"] == 22 and force is True and ctrl.poly.Notices == {}
    assert len(w.calls) == 1


def test_node_is_created_only_once(env):
    w, ctrl = env
    aa.refresh(ctrl)
    aa.refresh(ctrl)
    assert len(ctrl.poly.added) == 1 and len(node(ctrl).applied) == 2


def test_missing_key_asks_for_it_and_makes_no_request(env):
    w, ctrl = env
    aa.set_config(ctrl, {"api_key": "", "zip_code": "08090"})
    aa.refresh(ctrl, True)
    assert "API key" in ctrl.poly.Notices["key"] and w.calls == []
    assert node(ctrl).applied == []


def test_untouched_settings_do_nothing(env, monkeypatch):
    w, _ = env
    ctrl = SimpleNamespace(poly=FakePoly(), address="ctl")
    aa.ensure_state(ctrl)
    aa.refresh(ctrl, True)
    assert "key" in ctrl.poly.Notices and w.calls == []


@pytest.mark.parametrize("bad", ["", "8090", "abcde", "080901"])
def test_bad_zip_shows_notice_and_makes_no_request(env, bad):
    w, ctrl = env
    aa.set_config(ctrl, {"api_key": KEY, "zip_code": bad})
    aa.refresh(ctrl, True)
    assert "5-digit" in ctrl.poly.Notices["zip"] and w.calls == []
    aa.set_config(ctrl, {"api_key": KEY, "zip_code": "08090"})
    aa.refresh(ctrl, True)
    assert "zip" not in ctrl.poly.Notices and len(w.calls) == 1


def test_zip_plus_four_uses_first_five_digits(env):
    w, ctrl = env
    aa.set_config(ctrl, {"api_key": KEY, "zip_code": "08090-1234"})
    aa.refresh(ctrl, True)
    assert w.calls[0][1]["zipCode"] == "08090"


def test_changing_zip_changes_the_request(env):
    w, ctrl = env
    aa.refresh(ctrl, True)
    assert aa.set_config(ctrl, {"api_key": KEY, "zip_code": "90210"}) is True
    aa.refresh(ctrl, True)
    assert [c[1]["zipCode"] for c in w.calls] == ["08090", "90210"]
    assert aa.set_config(ctrl, {"api_key": KEY, "zip_code": "90210"}) is False


def test_rejected_key_shows_notice_and_no_data_then_recovers(env):
    w, ctrl = env
    aa.refresh(ctrl, True)
    w.answer = Resp(BAD_KEY, 401)
    aa.refresh(ctrl, True)
    assert "did not accept the API key" in ctrl.poly.Notices["key"]
    assert node(ctrl).nodata == [True] and ctrl.aq["last"] is None
    no_key_in_notices(ctrl)
    w.answer = Resp(REAL)
    aa.refresh(ctrl, True)
    assert "key" not in ctrl.poly.Notices and node(ctrl).applied[-1][0]["aqi"] == 22


def test_rejected_zip_shows_notice_and_no_data(env):
    w, ctrl = env
    w.answer = Resp(BAD_ZIP, 400)
    aa.set_config(ctrl, {"api_key": KEY, "zip_code": "00000"})
    aa.refresh(ctrl, False)
    assert "did not accept the ZIP" in ctrl.poly.Notices["zip"] and node(ctrl).nodata == [False]
    w.answer = Resp(REAL)
    aa.set_config(ctrl, {"api_key": KEY, "zip_code": "08090"})
    aa.refresh(ctrl, True)
    assert "zip" not in ctrl.poly.Notices


def test_temporary_failures_keep_values_and_notice_after_three(env):
    w, ctrl = env
    aa.refresh(ctrl, True)
    n = node(ctrl)
    before = len(n.applied)
    w.exc = aa.requests.ConnectionError("boom API_KEY=%s" % KEY)
    aa.refresh(ctrl)
    aa.refresh(ctrl)
    assert "feed" not in ctrl.poly.Notices
    aa.refresh(ctrl)
    assert "feed" in ctrl.poly.Notices
    assert len(n.applied) == before and n.nodata == []       # last values kept, nothing overwritten
    no_key_in_notices(ctrl)
    w.exc = None
    aa.refresh(ctrl)
    assert "feed" not in ctrl.poly.Notices and ctrl.aq["fails"] == 0


def test_service_error_counts_as_temporary_failure(env):
    w, ctrl = env
    w.answer = Resp(None, 503)
    for _ in range(3):
        aa.refresh(ctrl)
    assert "feed" in ctrl.poly.Notices and node(ctrl).nodata == []


def test_empty_answers_keep_values_then_show_no_data(env):
    w, ctrl = env
    aa.refresh(ctrl, True)
    w.answer = Resp([])
    aa.refresh(ctrl)
    aa.refresh(ctrl)
    n = node(ctrl)
    assert n.nodata == [] and "nodata" not in ctrl.poly.Notices
    aa.refresh(ctrl)
    assert n.nodata == [False] and "08090" in ctrl.poly.Notices["nodata"]
    w.answer = Resp(REAL)
    aa.refresh(ctrl)
    assert "nodata" not in ctrl.poly.Notices and n.applied[-1][0]["aqi"] == 22
    assert ctrl.aq["empties"] == 0


def test_overlapping_refresh_is_merged_and_rerun(env):
    w, ctrl = env
    st = aa.ensure_state(ctrl)
    st["lock"].acquire()
    aa.refresh(ctrl)
    assert st["again"] is True and w.calls == []
    st["lock"].release()


def test_unexpected_exception_does_not_escape(env, monkeypatch):
    w, ctrl = env
    monkeypatch.setattr(aa, "summarize", lambda r: 1 / 0)
    aa.refresh(ctrl, True)          # must not raise, and must release the lock
    assert ctrl.aq["lock"].acquire(blocking=False)


def test_secret_never_in_any_notice_across_flows(env):
    w, ctrl = env
    for answer in (Resp(BAD_KEY, 401), Resp(BAD_ZIP, 400), Resp(None, 503), Resp([]), Resp(REAL)):
        w.answer = answer
        for _ in range(3):
            aa.refresh(ctrl, True)
        no_key_in_notices(ctrl)


# ------------------------------------------------------------------ node class

def bare():
    n = airnow_nodes.AirQualityNode.__new__(airnow_nodes.AirQualityNode)
    n.last = None
    n.calls = []
    n.setDriver = lambda d, v, *a, **k: n.calls.append((d, v, k.get("force", False), k.get("text")))
    return n


def test_node_applies_every_driver():
    n = bare()
    n.apply(aa.summarize(REAL), True)
    sent = {d: v for d, v, f, t in n.calls}
    assert sent == {"ST": 1, "AQI": 22, "MAIN_POLLUTANT": 2, "PM25": 6, "OZONE": 22, "PM10": 12, "TIME": EPOCH_REAL}
    assert all(f for d, v, f, t in n.calls)
    assert [t for d, v, f, t in n.calls if d == "TIME"] == ["2026-12-16 12:00 EST"]


def test_node_shows_airnows_category_not_a_recalculated_one():
    n = bare()
    n.apply(aa.summarize([rec("OZONE", 40, aqiCategoryName="Moderate")]), True)
    sent = {d: v for d, v, f, t in n.calls}
    assert sent["ST"] == 2 and sent["AQI"] == 40


def test_node_missing_pollutant_shows_no_data_value():
    n = bare()
    n.apply(aa.summarize([rec("OZONE", 30)]))
    sent = {d: v for d, v, f, t in n.calls}
    assert sent["PM25"] == -1 and sent["PM10"] == -1 and sent["OZONE"] == 30


def test_node_no_data_resets_values_but_not_time():
    n = bare()
    n.apply_no_data(True)
    sent = {d: v for d, v, f, t in n.calls}
    assert sent == {"ST": 0, "AQI": -1, "MAIN_POLLUTANT": 0, "PM25": -1, "OZONE": -1, "PM10": -1}


def test_node_without_time_skips_time_driver():
    n = bare()
    n.apply(aa.summarize([rec("PM2.5", 5, localTimeZone="MARS")]))
    assert "TIME" not in {d for d, *_ in n.calls}


def test_text_keyword_falls_back_on_old_interface():
    n = airnow_nodes.AirQualityNode.__new__(airnow_nodes.AirQualityNode)
    sent = []

    def old_set(driver, value, force=False):
        sent.append(driver)
    n.setDriver = old_set
    n._send("TIME", 5, False, text="x")
    assert sent == ["TIME"]


def test_profile_and_node_drivers_match():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profile.json")
    with open(path) as fh:
        prof = json.load(fh)
    nd = [n for n in prof["nodedefs"] if n["id"] == "airquality"][0]
    cls = airnow_nodes.AirQualityNode
    assert cls.id == "airquality"
    assert {p["id"] for p in nd["properties"]} == {d["driver"] for d in cls.drivers}
    editors = {e["id"]: e for e in prof["editors"]}
    uoms = {d["driver"]: str(d["uom"]) for d in cls.drivers}
    for p in nd["properties"]:
        assert editors[p["editor"]]["ranges"][0]["uom"] == uoms[p["id"]]


def test_category_editor_names_match_the_pass_through_names():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profile.json")
    with open(path) as fh:
        prof = json.load(fh)
    names = [e for e in prof["editors"] if e["id"] == "aq_category"][0]["ranges"][0]["names"]
    for text, code in aa.CATEGORY_NAMES.items():
        assert names[str(code)].lower() == text
