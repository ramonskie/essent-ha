# Essent Tarieven for Home Assistant

A custom integration (Marketplace / HACS) that reads your Essent contract
tariffs from Mijn Essent and writes them into `input_number` helpers. It runs
inside Home Assistant, so it works on **Home Assistant Container**, Core,
Supervised and HA OS — no Supervisor, no app store and no add-on required.

If you run HA OS or Supervised and prefer the add-on with browser login, use
the app repository instead:
[ramonskie/essent-scraper](https://github.com/ramonskie/essent-scraper).

## Why a cookie instead of e-mail and password?

Mijn Essent logs in through Auth0 with a Cloudflare Turnstile challenge. That
needs a real browser, and Home Assistant has no browser. The integration
therefore uses the session cookie of a browser you already logged in with.
No password is stored.

The cookie lasts weeks. When it expires, the integration reports a failed
update; paste a fresh cookie in the options. That is the trade-off for not
running a separate app.

## Install

1. **Settings → Marketplace → Add from link**, enter
   `https://github.com/ramonskie/essent-ha` and add it.
   On older versions: **HACS → Custom repositories**, category *Integration*.
2. **Settings → Devices & services → Add integration → Essent Tarieven**.
3. Paste the cookie and choose a schedule.

## Getting the cookie

1. Log in at <https://mijn.essent.nl> in a desktop browser.
2. Open DevTools (`F12`) → **Network**.
3. Reload the page and select a request to `mijn.essent.nl`.
4. Under **Request Headers**, copy the whole value of `Cookie`.
5. Paste it into the integration. A `tokens.json` or `storage_state.json`
   blob from the app also works.

The cookie is stored in `.storage/core.config_entries` in your configuration
folder, like other integration credentials. Treat it as a password.

## What you get

| Entity | Meaning |
| --- | --- |
| `sensor.essent_tarieven` | Last successful update; every extracted key in the `values` attribute |
| `button.essent_nu_bijwerken` | Fetch now instead of waiting for the schedule |

With the default mapping the integration writes these helpers (all incl. btw):

- `input_number.ha_energy_all_in_dubbeltarief_piek_stroom`
- `input_number.ha_energy_all_in_dubbeltarief_dal_stroom`
- `input_number.ha_energy_all_in_enkeltarief_gas`
- `input_number.ha_energy_teruglevering_all_in_enkeltarief_stroom`
- `input_number.energy_vaste_leveringskosten_stroom`
- `input_number.energy_vaste_leveringskosten_gas`
- `input_number.energy_netbeheerkosten_stroom`
- `input_number.energy_netbeheerkosten_gas`
- `input_number.energy_all_in_enkeltarief_stroom`
- `input_number.energy_all_in_enkeltarief_gas`
- `input_number.energy_vermindering_energiebelasting_stroom`

Missing helpers are skipped and listed in the sensor attributes, not created.
Check the range of each helper: the standing charge for 2026 is above 100, so
`energy_vaste_leveringskosten_stroom` needs a higher `max` (for example 200).

## Options

- **New Cookie header** — leave empty to keep the stored one.
- **Schedule** — `daily`, `weekly` (Monday), `monthly` (1st),
  `quarterly` (Jan/Apr/Jul/Oct 1st), `yearly` (1 January) or `off`.
- **Run at** — local time of day, default `06:00`.
- **Mapping file** — optional. Empty means `/config/essent/mapping.yaml`, or
  the built-in formulas when that file does not exist.
- **Write to input_number helpers** — turn off to only collect the values in
  the sensor.

A mapping file uses the same format as the app repository; see
[`essent_mapping.example.yaml`](https://github.com/ramonskie/essent-scraper/blob/main/homeassistant/essent_mapping.example.yaml).
That file must be placed on the HA host; the integration reads
`/config/essent/mapping.yaml`.

## Notes

- This is not the built-in `essent` integration, which reads dynamic energy
  prices. This one reads your **contract tariffs** from Mijn Essent.
- One config entry per Essent account.
- Values are read from the tariff JSON API, not by scraping pages.
- The API is private and can change; failures are logged and the previous
  values stay in place.
- The integration does not apply the 7,5% "Korting Zaakvoordeel", matching the
  app.

## Development

```bash
python3 tests/test_offline.py
```

The tests cover the parser, formulas, built-in mapping, cookie parsing and the
schedule without importing Home Assistant.
