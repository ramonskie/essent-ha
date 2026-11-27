#!/usr/bin/env python3
"""Grab the Mijn Essent session cookie for the Home Assistant integration.

Opens a normal Chromium window, waits for you to log in, then prints the one
line the integration needs. It never asks for or stores your password: you type
it yourself into the browser.

Usage:
    python3 tools/get_cookie.py

Requires Playwright with Chromium:

    python3 -m pip install playwright
    python3 -m playwright install chromium

The first run downloads nothing else, and the browser profile is kept in
``~/.cache/essent-ha-cookie`` so a later run usually skips the password step.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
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


def _essent_cookies(cookies: list[dict[str, Any]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for cookie in cookies:
        if cookie["name"] in WANTED and "essent.nl" in cookie["domain"]:
            found.setdefault(cookie["name"], cookie["value"])
    return found


async def _wait_for_login(context) -> dict[str, str] | None:
    """Poll the cookie jar until a logged-in Essent session appears.

    The cookie jar is used instead of page JavaScript: a redirect or a busy
    page can leave an ``evaluate`` call pending forever, while reading cookies
    always returns immediately. ``access_token-0`` only exists once the OAuth
    callback has actually completed, which rules out an anonymous ``auth0``.
    """
    for _ in range(300):
        await asyncio.sleep(2)
        if not context.pages:
            return None
        cookies = await context.cookies()
        found = _essent_cookies(cookies)
        logged_in = any(
            cookie["name"] == "access_token-0" and "mijn.essent.nl" in cookie["domain"]
            for cookie in cookies
        )
        if "auth0" in found and logged_in:
            return found
    return None


async def async_main(out: Path | None) -> int:
    PROFILE.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            str(PROFILE),
            headless=False,
            viewport={"width": 1280, "height": 900},
            locale="nl-NL",
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto("https://mijn.essent.nl/", wait_until="domcontentloaded")
        except Exception as err:  # noqa: BLE001
            print(f"Could not open mijn.essent.nl: {err}", file=sys.stderr)
            await context.close()
            return 1

        print("Log in in the browser window. Waiting up to 10 minutes...")
        found = await _wait_for_login(context)
        cookies = await context.cookies()
        await context.close()

    if not found:
        print("No logged-in session detected.", file=sys.stderr)
        return 1

    line = "; ".join(f"{name}={found[name]}" for name in WANTED if name in found)
    print("\nPaste this single line into the integration:\n")
    print(line)

    target = out or (Path.cwd() / "essent-cookie.txt")
    target.write_text(line + "\n")
    print(f"\nAlso saved to {target}")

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
    args = parser.parse_args()
    return asyncio.run(async_main(args.out))


if __name__ == "__main__":
    raise SystemExit(main())
