# AirNow AQI

Shows the current outdoor **Air Quality Index (AQI)** for a ZIP code on your eisy, using the U.S. EPA's free **AirNow** service. You can use it in programs, for example to close a vent or turn on an air purifier when the air gets bad.

## What you get

- **Air Quality**: the category (Good, Moderate, Unhealthy for Sensitive Groups, Unhealthy, Very Unhealthy or Hazardous), taken from AirNow's own category for the pollutant that sets the overall AQI. This is the node's status, handy in program conditions. If AirNow's category text is ever missing or is not one of those six names, the plugin works the category out from the AQI number using the standard AQI ranges instead, so the node is never left blank.
- **Air Quality Index**: the overall AQI. It is the highest of the per-pollutant AQI values AirNow reports near your ZIP, which is how the AQI is defined. The plugin picks the highest value; it does not recalculate any value.
- **Main Pollutant**: the pollutant that sets the overall AQI.
- **PM2.5, Ozone and PM10 AQI**: each pollutant's own AQI, as AirNow reported it. **No Data** means that pollutant is not measured near your ZIP right now.
- **Reading Time**: when AirNow's reading was taken (local time at the monitor).
- A **Refresh Now** command on the main node.

Readings are checked every 30 minutes. AirNow itself only updates about once an hour, and its limit is far higher than this.

## Setup

1. Get a free AirNow API key: go to <https://docs.airnowapi.org/>, choose **Log In**, request an account, and confirm your email. AirNow emails you the key.
2. Install the plugin and open its settings page.
3. Enter your key in **api_key** and your 5-digit U.S. ZIP code in **zip_code** (for example `08090`; keep the leading zero).
4. Save. The readings appear within a few seconds.

To change location, just change **zip_code**. The readings update right away; no restart is needed.

If a notice appears on the settings page, it says what to fix (missing or rejected key, a ZIP that is not 5 digits or that AirNow rejects, or AirNow being unreachable).

## How problems are handled

- If AirNow is briefly unreachable or returns an error, the last values are kept. After 3 failed checks in a row a notice appears; it clears by itself when AirNow answers again.
- If AirNow answers but has no readings for your ZIP, the last values are kept for 2 checks; after the 3rd the node shows **No Data** (and a notice), and returns to normal by itself when readings come back.
- A rejected API key or ZIP shows **No Data** immediately, with a notice.
- The API key is never written to the log or put in a notice.

## What has and has not been tested

- The live service was queried with a real key for ZIP 08090 and its answer is the basis for the code: one entry per pollutant, with PM2.5, OZONE and PM10 seen, each with the category "Good". The error replies for a wrong key (HTTP 401, "Invalid API key") and a wrong ZIP (HTTP 400, "Invalid zipCode provided") were also seen live. The automated tests use those real answers.
- Run on a real eisy (model 5226): the plugin started, created its nodes, and set every value for ZIP 08090 without errors (overall AQI 22, main pollutant Ozone, category Good). The eisy's own log was checked for that. **Not yet checked:** how the values and the **No Data** display for the "-1" value actually look on the node in the Admin Console.
- Not seen live: AirNow's category text for anything other than "Good" (the plugin expects the six standard names and falls back to the AQI ranges for anything else), AirNow's answer when it has no readings (the plugin treats an empty list as "no readings"), and the names AirNow uses for carbon monoxide, nitrogen dioxide and sulfur dioxide (the plugin accepts the usual names CO, NO2 and SO2; any other name shows as "Other").
- Only U.S. ZIP codes are supported. Latitude/longitude lookups are not offered.
- AirNow's service may have maintenance windows; the plugin handles them as a temporary failure.

## Data source and attribution

Air quality data comes from the **U.S. EPA AirNow program** (<https://www.airnow.gov/>), made possible by the state, local, tribal and federal agencies that operate the monitors; the list of contributing agencies is at <https://www.airnow.gov/partners/>, and the reporting agency for each reading is written to the plugin log.

**The data is preliminary and not fully verified.** It is shown as AirNow delivered it, and AirNow says it should not be used for regulation, trend analysis, guidance, or other government or public decision making. Official regulatory data is available from EPA's Air Quality System.

AirNow's data-use guidelines also ask that products built on its data be made known to the relevant agencies and the EPA AirNow program; if you publish or distribute this plugin, review those guidelines at <https://docs.airnowapi.org/> and follow them. This plugin is not endorsed by the EPA or any reporting agency.

Settings shown on the plugin's configuration page (including the API key) are visible to anyone who can open that page.

## License Notice

This plugin's development referenced the following source(s), whose license is not on the standard permissive allowlist. Review their license terms before relying on or redistributing this plugin:

- [feat: migrate to the 2026 AirNow API web services (0.2.0) by briandconnelly · Pull Request #7 · briandconnelly/airnow · GitHub](https://github.com/briandconnelly/airnow/pull/7) -- license: NOASSERTION
- [fix(local): migrate AirNow to new endpoint (/current/ziplatlong/) by neuner76 · Pull Request #121 · neuner76/topnewsclips · GitHub](https://github.com/neuner76/topnewsclips/pull/121) -- license: unknown
- [fix: move AQI fetch to AirNow ziplatlong endpoint by barrettclark · Pull Request #19 · barrettclark/pi-tempest · GitHub](https://github.com/barrettclark/pi-tempest/pull/19) -- license: unknown
- [Fix failing scheduled audits, AirNow 410, DeFi phone overflow, /lthcs/ request fan-out, poc_signal_breadth P0 by btabiado · Pull Request #70 · btabiado/alpine-data · GitHub](https://github.com/btabiado/alpine-data/pull/70) -- license: unknown
- [Implement fix-airnow-retired-endpoint by driverdan · Pull Request #313 · driverdan/localdash · GitHub](https://github.com/driverdan/localdash/pull/313) -- license: AGPL-3.0
- [Redact API keys from logs and stored error strings by driverdan · Pull Request #270 · driverdan/localdash · GitHub](https://github.com/driverdan/localdash/pull/270) -- license: AGPL-3.0
- [fix: migrate AirNow to its replacement endpoint and stop serving stale AQI by ryankirkland · Pull Request #189 · ryankirkland/wsf-ferry-companion · GitHub](https://github.com/ryankirkland/wsf-ferry-companion/pull/189) -- license: unknown
- [Propose fix-airnow-retired-endpoint by driverdan · Pull Request #312 · driverdan/localdash · GitHub](https://github.com/driverdan/localdash/pull/312) -- license: AGPL-3.0

See LICENSE.md for full third-party attribution.
