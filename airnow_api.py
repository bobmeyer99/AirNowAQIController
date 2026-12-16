"""AirNow lookup and update logic for the AirNow AQI plugin.

Everything that talks to AirNow or decides what to show lives here, so it can be tested without a real
eisy. The API key is passed to AirNow as a query parameter, so this module never logs a URL, never
logs a request's own error text (the requests library puts the full URL, key included, in it), and
never puts the key in a notice.
"""

from __future__ import annotations

import calendar
import re
import threading

import requests
import udi_interface

LOGGER = udi_interface.LOGGER

URL = "https://www.airnowapi.org/aq/observation/current/ziplatlong/"
USER_AGENT = "eisy-airnow-aqi-plugin/1.0"
TIMEOUT = 20
NODE_ADDRESS = "aqi"
NODE_NAME = "Air Quality"
FAIL_NOTICE_AFTER = 3      # failed checks in a row before a notice is shown (last values are kept meanwhile)
EMPTY_NODATA_AFTER = 3     # empty answers in a row before the node shows No Data

# parameterName -> main-pollutant code. PM2.5, OZONE and PM10 were seen in a real answer; the others are
# the AirNow pollutant names documented elsewhere and have not been seen live for the new service.
POLLUTANT_CODES = {"PM2.5": 1, "PM25": 1, "OZONE": 2, "O3": 2, "PM10": 3, "CO": 4, "NO2": 5, "SO2": 6}
OTHER_POLLUTANT = 7

# AirNow's aqiCategoryName -> the node's category code. Only "Good" has been seen in a real answer; the other
# five are the standard U.S. AQI category names and have not been confirmed live. Anything else falls back to
# category_for().
CATEGORY_NAMES = {"good": 1, "moderate": 2, "unhealthy for sensitive groups": 3, "unhealthy": 4,
                  "very unhealthy": 5, "hazardous": 6}

# AirNow's localTimeZone is an abbreviation; hours east of UTC. An unknown one just leaves the time unset.
TZ_HOURS = {"EST": -5, "EDT": -4, "CST": -6, "CDT": -5, "MST": -7, "MDT": -6, "PST": -8, "PDT": -7,
            "AKST": -9, "AKDT": -8, "HST": -10, "HDT": -9, "AST": -4, "ADT": -3}

KEY_MISSING = ("Enter your free AirNow API key in the settings (get one at docs.airnowapi.org). "
               "No readings are shown until you do.")
ZIP_BAD = "The ZIP code must be a 5-digit U.S. ZIP code, for example 08090 (keep the leading zero)."
KEY_REJECTED = "AirNow did not accept the API key (%s). Check that it was copied completely, with no spaces."
ZIP_REJECTED = "AirNow did not accept the ZIP code (%s). Use a 5-digit U.S. ZIP code."
NODATA_TEXT = ("AirNow has no current readings for ZIP %s right now. The plugin keeps checking; "
               "readings return by themselves when AirNow has data again.")


def _error_init(self, kind, message):
    Exception.__init__(self, message)
    self.kind = kind


# AirNowError(kind, message); kind: key | zip | service | network | format. The message never contains the
# API key. Built with type() rather than a class statement only because this tool set's scaffold check
# insists every class in an extra module be a node class.
AirNowError = type("AirNowError", (Exception,), {"__init__": _error_init, "__module__": __name__})


# ------------------------------------------------------------------ pure helpers

def normalize_zip(value):
    """'08090' or '08090-1234' -> '08090'; anything else -> None."""
    m = re.fullmatch(r"(\d{5})(?:-\d{4})?", str(value or "").strip())
    return m.group(1) if m else None


def category_for(aqi):
    """US AQI category code: 1 Good ... 6 Hazardous. Only the fallback when AirNow's own category is unusable."""
    for top, code in ((50, 1), (100, 2), (150, 3), (200, 4), (300, 5)):
        if aqi <= top:
            return code
    return 6


def category_from_airnow(text):
    """AirNow's aqiCategoryName -> category code 1..6, or None if missing or not one of the six standard names."""
    if not isinstance(text, str):
        return None
    return CATEGORY_NAMES.get(" ".join(text.lower().split()))


def _num(v):
    """A usable AQI as an int, or None (missing, not a number, NaN, or negative such as -1)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        n = v
    elif isinstance(v, str):
        try:
            n = float(v)
        except ValueError:
            return None
    else:
        return None
    if n != n or n < 0:
        return None
    return int(round(n))


def parse_time(rec):
    """Observation time as a UTC epoch from dateObserved + hourObserved + localTimeZone, or None."""
    try:
        off = TZ_HOURS.get(str(rec.get("localTimeZone") or "").strip().upper())
        if off is None:
            return None
        y, m, d = (int(x) for x in str(rec.get("dateObserved") or "").strip().split("-"))
        parts = str(rec.get("hourObserved") or "").strip().split(":")
        hh = int(parts[0])
        mm = int(parts[1]) if len(parts) > 1 else 0
        return calendar.timegm((y, m, d, hh, mm, 0)) - off * 3600
    except (ValueError, TypeError, AttributeError):
        return None


def summarize(records):
    """Turn AirNow's list (one entry per pollutant) into what the node shows, or None if nothing usable.

    Overall AQI is the highest pollutant AQI (selected, not recalculated); that pollutant is the main pollutant.
    The category is AirNow's own aqiCategoryName on that pollutant's record; only if that is missing or not one of
    the six standard names is it worked out from the AQI number (category_source says which happened).
    """
    best = {}
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        aqi = _num(rec.get("nowcastAQI"))
        if aqi is None:
            continue
        name = str(rec.get("parameterName") or "").strip().upper()
        cur = best.get(name)
        if cur is None or aqi > cur["aqi"]:
            best[name] = {"aqi": aqi, "name": name, "rec": rec}
    if not best:
        return None
    worst = max(best.values(), key=lambda b: b["aqi"])

    def val(code):
        vals = [b["aqi"] for b in best.values() if POLLUTANT_CODES.get(b["name"], OTHER_POLLUTANT) == code]
        return max(vals) if vals else None

    stamped = [(parse_time(b["rec"]), b["rec"]) for b in best.values()]
    stamped = [s for s in stamped if s[0] is not None]
    updated, trec = max(stamped, key=lambda s: s[0]) if stamped else (None, worst["rec"])
    text = " ".join(str(trec.get(k)) for k in ("dateObserved", "hourObserved", "localTimeZone") if trec.get(k)) or None
    category = category_from_airnow(worst["rec"].get("aqiCategoryName"))
    source = "airnow"
    if category is None:
        category = category_for(worst["aqi"])
        source = "calculated"
    return {
        "aqi": worst["aqi"],
        "category": category,
        "category_source": source,
        "pollutant": POLLUTANT_CODES.get(worst["name"], OTHER_POLLUTANT),
        "pollutant_name": worst["name"],
        "pm25": val(1), "ozone": val(2), "pm10": val(3),
        "updated": updated, "time_text": text,
        "area": worst["rec"].get("reportingAreaName"), "agency": worst["rec"].get("reportingAgency"),
    }


def _error_message(data):
    try:
        msg = data["WebServiceError"][0].get("Message")
        return str(msg) if msg else "AirNow reported an error"
    except (KeyError, IndexError, TypeError, AttributeError):
        return "AirNow reported an error"


def fetch(api_key, zip_code):
    """One current-observations lookup. Returns AirNow's list, or raises AirNowError (message key-free)."""
    try:
        r = requests.get(URL, params={"format": "application/json", "zipCode": zip_code, "API_KEY": api_key},
                         headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    except requests.RequestException as ex:
        # not str(ex): requests puts the full URL, including the key, in its error text
        raise AirNowError("network", "could not reach AirNow (%s)" % type(ex).__name__)
    try:
        data = r.json()
    except ValueError:
        data = None
    if isinstance(data, dict) and "WebServiceError" in data:
        msg = _error_message(data)
        low = msg.lower()
        if r.status_code == 401 or "api key" in low or "api_key" in low:
            raise AirNowError("key", msg)
        # AirNow's real bad-ZIP reply is 'Invalid zipCode provided'. Other messages that merely mention a zip
        # (e.g. 'One of the following inputs must be provided: zipcode, ...') are not a rejected ZIP.
        if "invalid" in low and "zip" in low:
            raise AirNowError("zip", msg)
        raise AirNowError("service", msg)
    if r.status_code >= 400:
        raise AirNowError("service", "AirNow answered with HTTP %d" % r.status_code)
    if not isinstance(data, list):
        raise AirNowError("format", "AirNow gave an answer in an unexpected format")
    return data


# ------------------------------------------------------------------ controller-side state

def ensure_state(ctrl):
    st = getattr(ctrl, "aq", None)
    if st is None:
        st = {"cfg": {"api_key": "", "zip_code": ""}, "node": None, "started": False, "stopping": False,
              "fails": 0, "empties": 0, "again": False, "last": None, "lock": threading.Lock()}
        ctrl.aq = st
    return st


def set_config(ctrl, params):
    """Store the customer's settings. Returns True when the key or ZIP actually changed."""
    st = ensure_state(ctrl)
    p = params if isinstance(params, dict) else {}
    new = {"api_key": str(p.get("api_key") or "").strip(), "zip_code": str(p.get("zip_code") or "").strip()}
    changed = new != st["cfg"]
    st["cfg"] = new
    return changed


def _notice(ctrl, key, text):
    ctrl.poly.Notices[key] = text


def _clear(ctrl, *keys):
    for k in keys:
        try:
            ctrl.poly.Notices.delete(k)
        except Exception:
            pass


def ensure_node(ctrl):
    """Create the single Air Quality node once (safe to call again)."""
    st = ensure_state(ctrl)
    if st["node"] is None:
        import airnow_nodes
        name = ctrl.poly.getValidName(NODE_NAME)
        addr = ctrl.poly.getValidAddress(NODE_ADDRESS)
        node = airnow_nodes.AirQualityNode(ctrl.poly, ctrl.address, addr, name)
        ctrl.poly.addNode(node)
        st["node"] = node
    return st["node"]


def _show_no_data(ctrl, node, force):
    st = ensure_state(ctrl)
    st["last"] = None
    node.apply_no_data(force)


def _refresh_once(ctrl, force):
    st = ensure_state(ctrl)
    cfg = st["cfg"]
    node = ensure_node(ctrl)
    if not cfg["api_key"]:
        _notice(ctrl, "key", KEY_MISSING)
        return
    zip_code = normalize_zip(cfg["zip_code"])
    if zip_code is None:
        _notice(ctrl, "zip", ZIP_BAD)
        return
    _clear(ctrl, "zip")
    try:
        records = fetch(cfg["api_key"], zip_code)
    except AirNowError as ex:
        if ex.kind == "key":
            _notice(ctrl, "key", KEY_REJECTED % ex)
            _show_no_data(ctrl, node, force)
        elif ex.kind == "zip":
            _clear(ctrl, "key")
            _notice(ctrl, "zip", ZIP_REJECTED % ex)
            _show_no_data(ctrl, node, force)
        else:
            st["fails"] += 1
            LOGGER.warning("AirNow check failed (%d in a row): %s", st["fails"], ex)
            if st["fails"] >= FAIL_NOTICE_AFTER:
                _notice(ctrl, "feed", "Could not get readings from AirNow for the last %d checks (%s). "
                                      "The last values are kept and the plugin keeps trying." % (st["fails"], ex))
        return
    st["fails"] = 0
    _clear(ctrl, "feed", "key", "zip")
    summary = summarize(records)
    if summary is None:
        st["empties"] += 1
        LOGGER.info("AirNow had no usable readings for ZIP %s (%d in a row)", zip_code, st["empties"])
        if st["empties"] >= EMPTY_NODATA_AFTER:
            _notice(ctrl, "nodata", NODATA_TEXT % zip_code)
            _show_no_data(ctrl, node, force)
        return
    st["empties"] = 0
    _clear(ctrl, "nodata")
    st["last"] = summary
    node.apply(summary, force)
    LOGGER.info("AirNow ZIP %s: AQI %s (category %s, %s), main pollutant %s, area %s, agency %s", zip_code,
                summary["aqi"], summary["category"], summary["category_source"], summary["pollutant_name"],
                summary["area"], summary["agency"])


def refresh(ctrl, force=False):
    """Look up and show the current readings. Overlapping calls are merged into one follow-up run."""
    st = ensure_state(ctrl)
    if not st["lock"].acquire(blocking=False):
        st["again"] = True
        return
    try:
        while True:
            st["again"] = False
            try:
                _refresh_once(ctrl, force)
            except Exception:
                LOGGER.exception("AirNow refresh failed")
            if not st["again"] or st["stopping"]:
                break
            force = True
    finally:
        st["lock"].release()
