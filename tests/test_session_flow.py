"""Session-flow tests against a mock of the Mijn Essent login + tariff API.

Needs aiohttp (a Home Assistant dependency). Run from the repository root:

    python3 tests/test_session_flow.py
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import time
import types
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from http.cookies import SimpleCookie
from pathlib import Path

from aiohttp import web
from yarl import URL

HERE = Path(__file__).resolve().parent
INTEGRATION = HERE.parent / "custom_components" / "essent_scraper"
FIXTURE = json.loads((HERE / "fixtures" / "tariffs.json").read_text())

pkg = types.ModuleType("essent_pkg")
pkg.__path__ = [str(INTEGRATION)]
sys.modules["essent_pkg"] = pkg


def load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"essent_pkg.{name}", INTEGRATION / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


for _name in ("builtin", "schedule", "const", "cookies"):
    load(_name)

api = load("api")
cookies = sys.modules["essent_pkg.cookies"]
const = sys.modules["essent_pkg.const"]

TOKEN = "fresh-access-token"
failures = 0
login_hits = {"count": 0}
LENIENT = {"on": False}


def check(name: str, got, want) -> None:
    global failures
    if got == want:
        print(f"PASS {name}")
    else:
        failures += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


async def login(request: web.Request) -> web.Response:
    login_hits["count"] += 1
    response = web.Response(status=302, headers={"Location": "/auth/authorize"})
    response.set_cookie("redirect_nonce", "n1")
    return response


async def refresh(request: web.Request) -> web.Response:
    if not request.cookies.get("refresh_token-0"):
        return web.Response(status=403)
    response = web.json_response({"exp": 1234567890})
    # The real BFF sends an Expires attribute, so the jar keeps an HTTP date
    # string rather than a number.
    response.set_cookie(
        "access_token-0", TOKEN, expires="Fri, 27 Nov 2099 00:00:00 GMT"
    )
    response.set_cookie("refresh_token-0", "rotated-refresh")
    return response


async def authorize(request: web.Request) -> web.Response:
    if request.cookies.get("auth0") == "session-cookie":
        return web.Response(
            status=302,
            headers={"Location": "/auth/login/success?code=c&state=n1"},
        )
    response = web.Response(status=302, headers={"Location": "/u/login?state=x"})
    response.set_cookie("auth0", "anonymous")
    return response


async def success(request: web.Request) -> web.Response:
    if request.query.get("state") != request.cookies.get("redirect_nonce"):
        return web.Response(status=400, text="bad state")
    response = web.Response(status=302, headers={"Location": "/"})
    response.set_cookie(
        "access_token-0", TOKEN, expires="Fri, 27 Nov 2099 00:00:00 GMT"
    )
    return response


async def home(request: web.Request) -> web.Response:
    return web.Response(text="<html>home</html>", content_type="text/html")


async def userinfo(request: web.Request) -> web.Response:
    if LENIENT["on"] or request.cookies.get("access_token-0") == TOKEN:
        return web.json_response({"userinfo": {"accountId": "acc1"}})
    return web.json_response({"authenticated": False}, status=403)


async def addresses(request: web.Request) -> web.Response:
    if request.cookies.get("access_token-0") != TOKEN:
        return web.json_response({"message": "Unauthorized"}, status=401)
    return web.json_response(
        [{"supply_address_id": "a1", "contract_status": "active"}]
    )


async def current(request: web.Request) -> web.Response:
    if request.content_type != "application/json":
        return web.json_response({"message": "Could not parse JSON"}, status=400)
    if (await request.json()).get("supply_address_id") != "a1":
        return web.json_response({"code": "input_validation"}, status=400)
    return web.json_response({"meta_data": {"flow_id": "f1"}})


async def step(request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


async def tariffs(request: web.Request) -> web.Response:
    return web.json_response(FIXTURE)


def jar_with_expiry(value: str, expires: str | None):
    """A session whose access token carries the given expiry attribute."""
    session = api.create_session("")
    cookie = SimpleCookie()
    cookie["access_token-0"] = value
    cookie["access_token-0"]["domain"] = api.API_HOST
    cookie["access_token-0"]["path"] = "/"
    if expires is not None:
        cookie["access_token-0"]["expires"] = expires
    session.cookie_jar.update_cookies(
        cookie, response_url=URL(f"http://{api.API_HOST}/")
    )
    return session


async def main() -> int:
    app = web.Application()
    app.router.add_get("/", home)
    app.router.add_get("/auth/login/", login)
    app.router.add_get("/auth/refresh/", refresh)
    app.router.add_get("/auth/authorize", authorize)
    app.router.add_get("/auth/login/success", success)
    app.router.add_get("/auth/userinfo", userinfo)
    app.router.add_get("/api/contracts-middleware/supplyaddresses/v3", addresses)
    app.router.add_put("/api/contracting/changecontract/currentcontract/v1", current)
    app.router.add_get("/api/contracting/changecontract/supplyaddress/v1", step)
    app.router.add_get("/api/contracting/changecontract/consumption/v1", step)
    app.router.add_get("/api/contracting/changecontract/tariffs/v1", tariffs)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    origin = f"http://127.0.0.1:{port}"

    cookies.AUTH_HOST = "127.0.0.1"
    cookies.API_HOST = "127.0.0.1"
    cookies.KNOWN_HOSTS = ("127.0.0.1",)
    api.AUTH_HOST = "127.0.0.1"
    api.API_HOST = "127.0.0.1"
    api.const.BASE_URL = origin

    try:
        session = api.create_session("auth0=session-cookie")
        account = await api.ensure_session(session)
        check("silent login returns account", account, "acc1")
        check(
            "fresh token in jar",
            session.cookie_jar.filter_cookies(URL(origin)).get("access_token-0").value,
            TOKEN,
        )
        check("auth header keeps the session", api.auth_header(session).startswith("auth0="), True)

        exported = api.export_cookies(session)
        check(
            "export keeps both cookies",
            sorted(c["name"] for c in exported),
            ["access_token-0", "auth0", "redirect_nonce"],
        )

        revived = api.create_session("")
        api.import_cookies(revived, exported)
        check(
            "stored session is reusable",
            await api.fetch_account_id(revived),
            "acc1",
        )
        await revived.close()

        responses = await api.fetch_tariffs(session)
        check("tariff responses", len(responses), 1)
        check("tariff payload", responses[0]["json"] == FIXTURE, True)

        await session.close()

        dead = api.create_session("access_token-0=old; auth0=expired")
        try:
            await api.silent_login(dead)
        except api.SessionExpired:
            check("login form detected", True, True)
        else:
            check("login form detected", False, True)
        check(
            "failed login keeps the stored session",
            dead.cookie_jar.filter_cookies(URL(origin)).get("auth0").value,
            "expired",
        )
        await dead.close()

        check(
            "no auth0 cookie is rejected before any request",
            cookies.has_renewable_cookie(cookies.parse_cookies("access_token-0=x")),
            False,
        )

        hits_before = login_hits["count"]
        renewed = api.create_session("access_token-0=old; refresh_token-0=rt")
        check("refresh-only paste is accepted", await api.ensure_session(renewed), "acc1")
        check("refresh avoids the login redirect", login_hits["count"], hits_before)
        check(
            "refresh rotated the access token",
            renewed.cookie_jar.filter_cookies(URL(origin)).get("access_token-0").value,
            TOKEN,
        )
        await renewed.close()

        dead_refresh = api.create_session("access_token-0=old; refresh_token-0=")
        try:
            await api.ensure_session(dead_refresh)
        except api.SessionExpired:
            check("dead session raises SessionExpired", True, True)
        else:
            check("dead session raises SessionExpired", False, True)
        await dead_refresh.close()

        check(
            "jar without a token is not usable",
            api.token_is_usable(api.create_session("auth0=session-cookie")),
            False,
        )

        # Essent sends Expires on the token cookies, so the jar holds an HTTP
        # date string; comparing it to a float used to crash the update.
        future = jar_with_expiry("t", "Fri, 27 Nov 2099 00:00:00 GMT")
        check("HTTP-date expiry is usable", api.token_is_usable(future), True)
        await future.close()

        expired = jar_with_expiry("t", "Fri, 27 Nov 2020 00:00:00 GMT")
        check("expired HTTP-date is not usable", api.token_is_usable(expired), False)
        await expired.close()

        soon_at = datetime.now(UTC) + timedelta(seconds=60)
        soon = jar_with_expiry("t", format_datetime(soon_at, usegmt=True))
        check("token inside the skew renews", api.token_is_usable(soon), False)
        await soon.close()

        later_at = datetime.now(UTC) + timedelta(hours=1)
        later = jar_with_expiry("t", format_datetime(later_at, usegmt=True))
        check("token beyond the skew is usable", api.token_is_usable(later), True)
        await later.close()

        unknown = jar_with_expiry("t", "not-a-date")
        check(
            "unparseable expiry is left to the API", api.token_is_usable(unknown), True
        )
        await unknown.close()

        # /auth/userinfo keeps answering after the access token is spent, so it
        # must not be trusted on its own: the contracts API 401s and the user
        # is left with a session that dies mid-run.
        LENIENT["on"] = True
        try:
            hits_before = login_hits["count"]
            stale = api.create_session("auth0=session-cookie")
            check(
                "lenient userinfo returns the account",
                await api.ensure_session(stale),
                "acc1",
            )
            check(
                "stale jar still triggers a login",
                login_hits["count"],
                hits_before + 1,
            )
            check(
                "minted token satisfies the contracts API",
                len(await api.fetch_tariffs(stale)),
                1,
            )
            await stale.close()
        finally:
            LENIENT["on"] = False
    finally:
        await runner.cleanup()

    print()
    if failures:
        print(f"{failures} check(s) failed")
        return 1
    print("all checks passed")
    return 0


raise SystemExit(asyncio.run(main()))
