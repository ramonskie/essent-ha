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
therefore uses the **Auth0 session cookie** of a browser you already logged in
with. No password is stored.

That cookie is used **once**: the integration repeats the site's own login
redirect (`/auth/login/` → Auth0 → `/auth/login/success`) without showing a
form, Auth0 recognises the session, and Mijn Essent hands back token cookies.

From then on the integration mints new tokens on a six-hour schedule: first
with the site's own `GET /auth/refresh/`, and when Essent refuses that, by
replaying the login redirect again. Each replay rotates the Auth0 cookie, and
the rotated cookies are stored, so the session keeps renewing itself and a
monthly or quarterly tariff run never wakes up to a dead session.

If Essent's absolute session limit is reached (or you log out everywhere),
Home Assistant shows a **Reauthenticate** notification; paste a fresh `auth0`
value and everything continues.

> The value you paste is consumed on first use: the browser's
> `auth.essent.nl` session is invalidated and replaced by the integration's
> own chain. Your `mijn.essent.nl` login keeps working until its tokens
> expire; after that, log in on the site again. You only have to do this once.

## Install

1. **Settings → Marketplace → Add from link**, enter
   `https://github.com/ramonskie/essent-ha` and add it.
   On older versions: **HACS → Custom repositories**, category *Integration*.
2. **Settings → Devices & services → Add integration → Essent Tarieven**.
3. Paste the cookie and choose a schedule.

## Getting the cookie

You need the `auth0` session cookie from the **Auth0** domain, not the
short-lived token cookies from `mijn.essent.nl`.

### Option 1: the helper script (recommended)

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
python3 tools/get_cookie.py
```

A Chromium window opens. Log in yourself — the script never sees or stores
your password. When you are in, it runs one silent login redirect and prints
the `auth0` cookie that redirect minted, so the value is fresh even if the
browser still had valid tokens. It also writes `essent-cookie.txt` and
`essent-cookies.json`. Paste the line into the integration **right away**:
every run rotates the Auth0 session, so a line stops working as soon as the
browser opens mijn.essent.nl again. Do not run the script a second time before
pasting, and only run it when the integration asks you to reauthenticate.

The browser profile is kept in `~/.cache/essent-ha-cookie`, so a later run
usually skips the password step. If Chromium refuses to start, that profile was
written by a different Chromium build: add `--fresh` to move it aside and log
in again.

No Python or Playwright install needed if you have [devbox](https://www.jetify.com/devbox):

```bash
devbox run cookie   # same script, with Nix-provided Python and Chromium
```

Chromium comes from Nix (`playwright-driver.browsers`), so nothing is
downloaded into `~/.cache/ms-playwright`. If Chromium exits immediately, the
cached profile was written by a different Chromium build; `devbox run
cookie-fresh` moves it aside (`~/.cache/essent-ha-cookie.bak-*`) and starts
clean.

### Option 2: DevTools

1. Log in at <https://mijn.essent.nl> in a desktop browser.
2. Open DevTools (`F12`) → **Network** and tick **Preserve log**. Without it
   the redirect clears the request list.
3. Open <https://mijn.essent.nl/auth/login/?redirect=/> in the same tab. It
   logs you straight back in.
4. Find the request to `auth.essent.nl` whose response `location` is
   `https://mijn.essent.nl/auth/login/success?code=...` (usually
   `authorize` or `authorize/resume`).
5. In **Response Headers**, copy the `auth0=...` value from `set-cookie`.
6. Paste it into the integration.

A full `Cookie:` header works too, as long as it contains `auth0`. So does a
`Cookie:` header from a `mijn.essent.nl` request that still contains
`refresh_token-0` — in that case the integration skips the redirect and calls
`/auth/refresh/` directly. The JSON files the helper writes are accepted as
well, and so are the app's `tokens.json` / `storage_state.json`.

The cookie is stored in `.storage/core.config_entries` in your configuration
folder, like other integration credentials. Treat it as a password. The
rotated cookies from each refresh are kept in `.storage/essent_scraper.session`.

## What you get

| Entity | Meaning |
| --- | --- |
| `sensor.essent_tarieven_tarieven` | Last successful update; every extracted key in the `values` attribute |
| `button.essent_tarieven_nu_bijwerken` | Fetch now instead of waiting for the schedule |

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
  `off` also stops the six-hourly session refresh, so the next manual run may
  need a fresh cookie.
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
- The session is renewed with `GET /auth/refresh/` every six hours, so Home
  Assistant never sees the password form or the captcha. The login redirect is
  only replayed when that refresh is refused and a fresh `auth0` cookie is
  still available.
- The Essent name and logo are trademarks of Essent. They are used here only
  to show which service this integration talks to.

## Development

```bash
python3 tests/test_offline.py      # parser, formulas, mapping, cookies, schedule
python3 tests/test_session_flow.py # silent login, token rotation, tariff API
```

The first test needs no dependencies. The second needs `aiohttp`, which Home
Assistant already provides. Neither imports Home Assistant.

With devbox, both run without preparing a Python environment:

```bash
devbox run test
```
