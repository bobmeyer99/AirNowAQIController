"""Node class for the AirNow AQI plugin: one Air Quality node."""

from __future__ import annotations

import udi_interface

LOGGER = udi_interface.LOGGER

NO_DATA = -1


def _num(v):
    return NO_DATA if v is None else int(v)


class AirQualityNode(udi_interface.Node):
    id = "airquality"
    drivers = [
        {"driver": "ST", "value": 0, "uom": 25, "name": "Air Quality"},
        {"driver": "AQI", "value": -1, "uom": 56, "name": "Air Quality Index"},
        {"driver": "MAIN_POLLUTANT", "value": 0, "uom": 25, "name": "Main Pollutant"},
        {"driver": "PM25", "value": -1, "uom": 56, "name": "PM2.5 AQI"},
        {"driver": "OZONE", "value": -1, "uom": 56, "name": "Ozone AQI"},
        {"driver": "PM10", "value": -1, "uom": 56, "name": "PM10 AQI"},
        {"driver": "TIME", "value": 0, "uom": 151, "name": "Reading Time"},
    ]
    last = None

    def _send(self, driver, value, force=False, text=None):
        """Set one driver; text= shows a readable string next to the number (falls back on an older udi_interface)."""
        try:
            if text is not None:
                self.setDriver(driver, value, force=force, text=text)
            else:
                self.setDriver(driver, value, force=force)
        except TypeError:
            self.setDriver(driver, value, force=force)

    def apply(self, v, force=False):
        """Show a summary from airnow_api.summarize()."""
        self.last = v
        self._send("ST", int(v["category"]), force)
        self._send("AQI", int(v["aqi"]), force)
        self._send("MAIN_POLLUTANT", int(v["pollutant"]), force)
        self._send("PM25", _num(v.get("pm25")), force)
        self._send("OZONE", _num(v.get("ozone")), force)
        self._send("PM10", _num(v.get("pm10")), force)
        if v.get("updated"):
            self._send("TIME", int(v["updated"]), force, text=v.get("time_text"))

    def apply_no_data(self, force=False):
        """AirNow has nothing (or rejected the settings): show No Data rather than stale numbers."""
        self.last = None
        self._send("ST", 0, force)
        self._send("AQI", NO_DATA, force)
        self._send("MAIN_POLLUTANT", 0, force)
        self._send("PM25", NO_DATA, force)
        self._send("OZONE", NO_DATA, force)
        self._send("PM10", NO_DATA, force)
