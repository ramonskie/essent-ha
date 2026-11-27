"""Mijn Essent client: session renewal plus the tariff JSON API.

No browser is involved. The integration is configured with the Auth0 session
cookie from a logged-in browser session, which is used to replay the site's
PKCE redirect: mijn.essent.nl sends the browser to Auth0, Auth0 recognises the
session and immediately redirects back with a code, and mijn.essent.nl swaps
that code for fresh token cookies. No password, captcha or form is involved.
Every replay rotates the Auth0 cookie, and the rotated jar is stored, so the
same trick keeps working indefinitely.

The BFF also exposes ``GET /auth/refresh/``, which trades the refresh-token
cookies for new access, id and refresh tokens and returns their expiry. It is
cheaper (one request instead of a redirect chain) but Essent only honours it
for a while after a real login, so it is tried first and the login redirect is
the fallback.

The tariff endpoint returns the full table (descriptions, unit prices, units
and yearly amounts, all excl. btw).
"""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, date, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Iterable
from urllib.parse import quote

import aiohttp
from yarl import URL

from . import const
from .cookies import (
    API_HOST,
    AUTH_COOKIE_PREFIXES,
    AUTH_HOST,
    Cookie,
    hosts_for,
    parse_cookies,
)

_LOGGER = logging.getLogger(__name__)

WINDOW_DAYS = 92
LOGIN_PATH = "/auth/login/?redirect=%2F"
REFRESH_PATH = "/auth/refresh/"
TOKEN_SKEW = 5 * 60
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class EssentApiError(RuntimeError):
    def __init__(self, where: str, status: int, detail: str = "") -> None:
        self.where = where
        self.status = status
        super().__init__(
            f"{where}: HTTP {status}" + (f" ({detail})" if detail else "")
        )


class SessionExpired(RuntimeError):
    """The saved Auth0 session is gone; the user has to paste a new cookie."""


def create_session(cookie_input: str | list[Cookie]) -> aiohttp.ClientSession:
    """Build a session whose cookie jar holds the pasted cookies."""
    jar = aiohttp.CookieJar(unsafe=True)
    session = aiohttp.ClientSession(cookie_jar=jar)
    cookies = parse_cookies(cookie_input) if isinstance(cookie_input, str) else cookie_input
    import_cookies(session, cookies)
    return session


def import_cookies(
    session: aiohttp.ClientSession, cookies: Iterable[Cookie | dict[str, str]]
) -> None:
    """Put cookies into the jar, routing each one to the right host."""
    for cookie in cookies:
        if isinstance(cookie, dict):
            cookie = Cookie(
                str(cookie.get("name", "")),
                str(cookie.get("value", "")),
                cookie.get("domain") or None,
            )
        if not cookie.name:
            continue
        for host in hosts_for(cookie):
            session.cookie_jar.update_cookies(
                {cookie.name: cookie.value}, response_url=URL(f"https://{host}/")
            )


def export_cookies(session: aiohttp.ClientSession) -> list[dict[str, str]]:
    """Serialise the jar so a rotated Auth0 session survives a restart."""
    cookies: list[dict[str, str]] = []
    for morsel in session.cookie_jar:
        domain = str(morsel["domain"] or "").lstrip(".").lower()
        if domain not in (API_HOST, AUTH_HOST):
            continue
        cookies.append(
            {"name": morsel.key, "value": morsel.value, "domain": domain}
        )
    return cookies


def auth_header(session: aiohttp.ClientSession) -> str:
    """Return only the Auth0 session cookies as a compact header.

    The access tokens are left out on purpose: they expire within hours and
    the silent login mints new ones on every run.
    """
    parts: list[str] = []
    for morsel in session.cookie_jar:
        domain = str(morsel["domain"] or "").lstrip(".").lower()
        if domain == AUTH_HOST and morsel.key.startswith(AUTH_COOKIE_PREFIXES):
            parts.append(f"{morsel.key}={morsel.value}")
    return "; ".join(parts)


async def _json(
    session: aiohttp.ClientSession, method: str, url: str, **kwargs: Any
) -> Any:
    name = url.split("/api/")[-1]
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
        "Referer": const.BASE_URL + "/",
        "Origin": const.BASE_URL,
    }
    try:
        async with session.request(
            method,
            url,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=const.REQUEST_TIMEOUT),
            **kwargs,
        ) as response:
            text = await response.text()
            if response.status >= 400:
                raise EssentApiError(
                    name, response.status, text[:200].replace("\n", " ")
                )
            try:
                return json.loads(text)
            except ValueError as err:
                raise EssentApiError(
                    name, response.status, f"not JSON: {err}"
                ) from err
    except EssentApiError:
        raise
    except aiohttp.ClientError as err:
        raise EssentApiError(name, 0, str(err)) from err
    except TimeoutError as err:
        raise EssentApiError(name, 0, "timeout") from err


async def fetch_account_id(session: aiohttp.ClientSession) -> str:
    userinfo = await _json(session, "GET", const.BASE_URL + "/auth/userinfo")
    account = (userinfo.get("userinfo") or {}).get("accountId")
    if not account:
        raise EssentApiError("auth/userinfo", 200, "no accountId")
    return str(account)


def _expiry_epoch(raw: Any) -> float | None:
    """Turn a jar expiry into epoch seconds; None when it says nothing."""
    if raw in (None, ""):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    try:
        return float(text)
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def token_is_usable(session: aiohttp.ClientSession) -> bool:
    """True when the jar holds an access token that is not about to expire.

    ``/auth/userinfo`` still answers for a while after the access token is
    gone, so asking it first would report a session that the contracts API
    rejects. Cookies imported from storage carry no expiry, so in that case
    the API is left to decide.
    """
    now = time.time()
    for morsel in session.cookie_jar:
        if morsel.key != "access_token-0":
            continue
        if str(morsel["domain"] or "").lstrip(".").lower() != API_HOST:
            continue
        expires = _expiry_epoch(morsel["expires"])
        if expires is None:
            return True
        return expires - now > TOKEN_SKEW
    return False


async def refresh_tokens(session: aiohttp.ClientSession) -> int | None:
    """Trade the refresh-token cookies for fresh access and id tokens.

    Returns the new expiry (unix seconds) when the BFF reports one. The
    response carries ``Set-Cookie`` headers for ``access_token-0``,
    ``id_token-0`` and ``refresh_token-0``, which aiohttp stores in the jar.
    """
    headers = {
        "Accept": "application/json, text/plain, */*",
        "User-Agent": USER_AGENT,
        "Referer": const.BASE_URL + "/",
        "Origin": const.BASE_URL,
    }
    try:
        async with session.get(
            const.BASE_URL + REFRESH_PATH,
            headers=headers,
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=const.REQUEST_TIMEOUT),
        ) as response:
            status = response.status
            text = await response.text()
    except aiohttp.ClientError as err:
        raise EssentApiError("auth/refresh", 0, str(err)) from err
    except TimeoutError as err:
        raise EssentApiError("auth/refresh", 0, "timeout") from err

    if status in (401, 403):
        raise SessionExpired(f"auth/refresh refused the stored session ({status})")
    if status >= 400:
        raise EssentApiError("auth/refresh", status, text[:200].replace("\n", " "))

    try:
        data = json.loads(text)
    except ValueError:
        return None
    exp = data.get("exp") if isinstance(data, dict) else None
    return int(exp) if isinstance(exp, (int, float)) else None


async def silent_login(session: aiohttp.ClientSession) -> None:
    """Repeat the site's own login redirect using the Auth0 session cookie.

    mijn.essent.nl sets a state cookie, redirects to Auth0, Auth0 answers with
    a code because the session cookie is still valid, and the callback stores
    new access token cookies in the jar.
    """
    headers = {
        "Accept": "text/html,application/xhtml+xml",
        "User-Agent": USER_AGENT,
    }
    # A rejected session is replaced by an anonymous one, which would poison
    # the stored jar. Keep a copy so a failed attempt changes nothing.
    saved = [
        Cookie(morsel.key, morsel.value, AUTH_HOST)
        for morsel in session.cookie_jar
        if str(morsel["domain"] or "").lstrip(".").lower() == AUTH_HOST
    ]
    try:
        async with session.get(
            const.BASE_URL + LOGIN_PATH,
            headers=headers,
            allow_redirects=True,
            max_redirects=10,
            timeout=aiohttp.ClientTimeout(total=const.REQUEST_TIMEOUT * 2),
        ) as response:
            final_url = str(response.url)
            status = response.status
            await response.read()
    except aiohttp.ClientError as err:
        raise EssentApiError("auth/login", 0, str(err)) from err
    except TimeoutError as err:
        raise EssentApiError("auth/login", 0, "timeout") from err

    if "/u/login" in final_url:
        if saved:
            import_cookies(session, saved)
        raise SessionExpired(
            "Mijn Essent asked for a password instead of reusing the session"
        )
    if status >= 400:
        if saved:
            import_cookies(session, saved)
        raise EssentApiError("auth/login", status, final_url)
    _LOGGER.debug("Silent login finished at %s", final_url)


async def renew(session: aiohttp.ClientSession) -> None:
    """Mint new tokens, cheapest first.

    ``/auth/refresh/`` is one request, but Essent only honours it for a while
    after a real login, so the login redirect is the fallback.
    """
    try:
        await refresh_tokens(session)
        return
    except (SessionExpired, EssentApiError) as err:
        _LOGGER.debug("Token refresh failed, falling back to a silent login: %s", err)
    await silent_login(session)


async def ensure_session(session: aiohttp.ClientSession) -> str:
    """Return the account id, renewing the tokens when they expired.

    Three steps, cheapest first:

    1. the cached token cookies are still good;
    2. ``GET /auth/refresh/`` trades the refresh token for new ones;
    3. replaying the Auth0 redirect mints a whole new session from the
       ``auth0`` cookie in the jar.
    """
    if token_is_usable(session):
        try:
            return await fetch_account_id(session)
        except EssentApiError as err:
            if err.status not in (401, 403):
                raise
            _LOGGER.debug("Stored access token was refused (%s), renewing", err)

    try:
        await refresh_tokens(session)
    except (SessionExpired, EssentApiError) as err:
        _LOGGER.debug("Token refresh failed, falling back to a silent login: %s", err)
    else:
        try:
            return await fetch_account_id(session)
        except EssentApiError as err:
            if err.status not in (401, 403):
                raise
            _LOGGER.debug("Refreshed token was refused (%s), trying a login", err)

    await silent_login(session)
    try:
        return await fetch_account_id(session)
    except EssentApiError as err:
        if err.status in (401, 403):
            raise SessionExpired(
                "The Auth0 session was accepted but the API still refuses the tokens"
            ) from err
        raise


async def fetch_tariffs(session: aiohttp.ClientSession) -> list[dict[str, Any]]:
    """Return the tariff responses for every supply address on the account."""
    root = const.BASE_URL
    account = await fetch_account_id(session)

    today = date.today()
    start = today - timedelta(days=WINDOW_DAYS)
    addresses_url = (
        root
        + "/api/contracts-middleware/supplyaddresses/v3"
        + f"?account_id={quote(account)}&contract_status=all"
        + f"&from_date={start.isoformat()}&to_date={today.isoformat()}"
    )
    addresses = await _json(session, "GET", addresses_url)
    if not isinstance(addresses, list) or not addresses:
        raise EssentApiError("supplyaddresses", 200, "no addresses")

    addresses = sorted(
        [a for a in addresses if isinstance(a, dict)],
        key=lambda a: 0 if str(a.get("contract_status")).lower() == "active" else 1,
    )

    responses: list[dict[str, Any]] = []
    seen: set[str] = set()
    for address in addresses:
        address_id = address.get("supply_address_id")
        if not address_id or str(address_id) in seen:
            continue
        seen.add(str(address_id))

        flow = await _json(
            session,
            "PUT",
            root
            + "/api/contracting/changecontract/currentcontract/v1"
            + f"?account_id={quote(account)}",
            json={"supply_address_id": address_id},
        )
        flow_id = (flow.get("meta_data") or {}).get("flow_id")
        if not flow_id:
            _LOGGER.warning("No flow_id for supply address %s", address_id)
            continue

        for step in ("supplyaddress", "consumption"):
            await _json(
                session,
                "GET",
                root
                + f"/api/contracting/changecontract/{step}/v1"
                + f"?flow_id={quote(str(flow_id))}",
            )

        url = (
            root
            + "/api/contracting/changecontract/tariffs/v1"
            + f"?flow_id={quote(str(flow_id))}"
        )
        responses.append({"url": url, "json": await _json(session, "GET", url)})

    if not responses:
        raise EssentApiError("tariffs", 200, "no tariff responses")
    return responses
