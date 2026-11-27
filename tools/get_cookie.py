#!/usr/bin/env python3
"""Grab the Mijn Essent session cookie for the Home Assistant integration.

Opens a normal Chromium window, waits for a completed login, then prints the one
line the integration needs. It never asks for or stores your password: you type
it yourself into the browser.

The printed value is the ``auth0`` cookie minted by a login redirect the script
runs itself. A jar whose token cookies have not expired still answers
``/auth/userinfo`` after its ``auth0`` was spent, so handing that one over would
make the integration fail with ``invalid_auth``.

Usage:
    python3 tools/get_cookie.py
    python3 tools/get_cookie.py --fresh    # discard the cached browser profile

Or through the repository's devbox environment, which brings its own Python
and Chromium (no ``pip install`` and no browser download):

    devbox run cookie

Requires Playwright with Chromium:

    python3 -m pip install playwright
    python3 -m playwright install chromium

The browser profile is kept in ``~/.cache/essent-ha-cookie`` so a later run
usually skips the password step.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

try:
    from playwright.async_api import async_playwright
except ImportError:  # pragma: no cover - friendly message instead of traceback
    raise SystemExit(
        "Playwright is not installed.\n"
        "  python3 -m pip install playwright\n"
        "  python3 -m playwright install chromium"
    )

PROFILE = Path.home() / ".cache" / "essent-ha-cookie"
WANTED = ("auth0", "auth0_compat", "did", "did_compat")
USERINFO = "https://mijn.essent.nl/auth/userinfo"
LOGIN_URL = "https://mijn.essent.nl/auth/login/?redirect=%2F"


def _essent_cookies(cookies: list[dict[str, Any]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for cookie in cookies:
        if cookie["name"] in WANTED and "essent.nl" in cookie["domain"]:
            found.setdefault(cookie["name"], cookie["value"])
    return found


async def _authenticated(context) -> bool | None:
    """Ask the BFF who it thinks this cookie jar belongs to.

    Belt and braces on top of the cookie names: during the redirect chain the
    jar can already look complete, so the answer is only trusted once
    ``/auth/userinfo`` reports an account. Returns ``None`` when the endpoint
    cannot be reached (Cloudflare, a redirect, malformed JSON), so the caller
    can fall back to the cookie shape instead of waiting forever.
    """
    try:
        response = await context.request.get(
            USERINFO, headers={"Accept": "application/json"}
        )
        payload = await response.json()
    except Exception:  # noqa: BLE001 - unreachable endpoint, not a verdict
        return None
    if response.status != 200 or not isinstance(payload, dict):
        return None
    return bool(payload.get("authenticated"))


async def _wait_for_renewal(
    context, page, previous: str | None
) -> dict[str, str] | None:
    """Wait until a login redirect lands back on mijn.essent.nl and rotates auth0.

    The cookie shape is not enough: a jar whose ``*_token-0`` cookies have not
    expired keeps answering ``authenticated`` on ``/auth/userinfo`` long after
    its ``auth0`` was spent, and handing that spent cookie to the integration
    produces ``invalid_auth``. Only a redirect that ends on mijn.essent.nl
    without passing ``/u/login`` and mints a new ``auth0`` proves the session
    can still be renewed. If the browser does show the login form, the user
    logs in there and the same redirect then mints the cookie.
    """
    last_check = -30
    for attempt in range(300):
        await asyncio.sleep(2)
        if not context.pages:
            return None
        url = page.url
        if "/u/login" in url or not url.startswith("https://mijn.essent.nl"):
            continue
        found = _essent_cookies(await context.cookies())
        if "auth0" not in found or found["auth0"] == previous:
            continue
        if attempt - last_check < 15:
            continue
        last_check = attempt
        if await _authenticated(context) is False:
            continue
        return found
    return None


async def async_main(out: Path | None, fresh: bool = False) -> int:
    if fresh and PROFILE.exists():
        backup = PROFILE.with_name(f"{PROFILE.name}.bak-{int(time.time())}")
        PROFILE.rename(backup)
        print(f"Moved the cached profile to {backup}")

    PROFILE.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        try:
            context = await playwright.chromium.launch_persistent_context(
                str(PROFILE),
                headless=False,
                viewport={"width": 1280, "height": 900},
                locale="nl-NL",
            )
        except Exception as err:  # noqa: BLE001 - explain instead of dumping a trace
            detail = (str(err).splitlines() or [type(err).__name__])[0][:200]
            print(
                f"Chromium could not open {PROFILE}.\n"
                "A profile written by a different Chromium build (a pip Playwright\n"
                "download, for example) cannot be reused, and a missing display\n"
                "does the same thing.\n"
                "Run again with --fresh to move the old profile aside and start "
                f"clean.\n({type(err).__name__}: {detail})",
                file=sys.stderr,
            )
            return 1
        page = context.pages[0] if context.pages else await context.new_page()
        previous = _essent_cookies(await context.cookies()).get("auth0")
        try:
            await page.goto(LOGIN_URL, wait_until="domcontentloaded")
        except Exception as err:  # noqa: BLE001
            print(f"Could not open mijn.essent.nl: {err}", file=sys.stderr)
            await context.close()
            return 1

        print("Log in in the browser window if it asks. Waiting up to 10 minutes...")
        found = await _wait_for_renewal(context, page, previous)
        cookies = await context.cookies()
        await context.close()

    if not found:
        print(
            "No usable session detected.\n"
            "The login redirect never completed on mijn.essent.nl, so nothing was\n"
            "written. Log in in the browser window (or run with --fresh) and try\n"
            "again.",
            file=sys.stderr,
        )
        return 1

    line = "; ".join(f"{name}={found[name]}" for name in WANTED if name in found)
    print("\nPaste this single line into the integration:\n")
    print(line)

    target = out or (Path.cwd() / "essent-cookie.txt")
    target.write_text(line + "\n")
    print(f"\nAlso saved to {target}")
    print(
        "\nPaste it now. Every run rotates the Auth0 session, so this line stops\n"
        "working as soon as the browser opens mijn.essent.nl again - do not run\n"
        "this script a second time before pasting, and only run it when the\n"
        "integration asks you to reauthenticate."
    )

    # A JSON dump helps when pasting a long line is awkward.
    dump = Path.cwd() / "essent-cookies.json"
    dump.write_text(
        json.dumps(
            [
                {
                    "name": c["name"],
                    "value": c["value"],
                    "domain": c["domain"].lstrip("."),
                    "path": c["path"],
                }
                for c in cookies
                if "essent.nl" in c["domain"] and c["name"] in WANTED
            ],
            indent=1,
        )
        + "\n"
    )
    print(f"JSON copy: {dump}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        help="write the cookie line here (default: ./essent-cookie.txt)",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="move the cached browser profile aside and start with a clean one",
    )
    args = parser.parse_args()
    return asyncio.run(async_main(args.out, args.fresh))


if __name__ == "__main__":
    raise SystemExit(main())
