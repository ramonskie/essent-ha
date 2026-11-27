"""Cookie parsing and normalisation (stdlib only).

The integration needs two kinds of cookies:

* ``auth0`` / ``did`` on ``auth.essent.nl`` — the Auth0 session. This is the
  long-lived part: it lets the integration request new tokens without a
  browser, a password or a captcha.
* the ``*_token-*`` cookies on ``mijn.essent.nl`` — short-lived access tokens
  that the silent login replaces.

A raw ``Cookie:`` header cannot say which domain a cookie belongs to, so
cookies are routed by name. A ``storage_state.json`` or ``tokens.json`` keeps
the real domains when they are present.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie

AUTH_HOST = "auth.essent.nl"
API_HOST = "mijn.essent.nl"
KNOWN_HOSTS = (AUTH_HOST, API_HOST)

AUTH_COOKIE_PREFIXES = ("auth0", "did")
SESSION_COOKIE_NAMES = ("auth0", "auth0_compat")


@dataclass(frozen=True)
class Cookie:
    name: str
    value: str
    domain: str | None = None


def has_session_cookie(cookies: list[Cookie]) -> bool:
    """True when the paste includes the Auth0 session cookie."""
    names = {cookie.name for cookie in cookies}
    return any(name in names for name in SESSION_COOKIE_NAMES)


def has_renewable_cookie(cookies: list[Cookie]) -> bool:
    """True when the paste can be renewed without a password.

    Either the Auth0 session cookie (silent login redirect) or the refresh
    token that ``/auth/refresh/`` trades for a new access token.
    """
    if has_session_cookie(cookies):
        return True
    for cookie in cookies:
        if cookie.name.startswith("refresh_token-") and not cookie.name.endswith(
            "-length"
        ):
            return True
    return False


def _host(raw: object) -> str | None:
    host = str(raw or "").strip().lstrip(".").lower()
    return host if host in KNOWN_HOSTS else None


def _hosts_for(cookie: Cookie) -> tuple[str, ...]:
    if cookie.domain in KNOWN_HOSTS:
        return (cookie.domain,)
    if cookie.name.startswith(AUTH_COOKIE_PREFIXES):
        return (AUTH_HOST,)
    return (API_HOST,)


def hosts_for(cookie: Cookie) -> tuple[str, ...]:
    """Which hosts a cookie should be sent to."""
    return _hosts_for(cookie)


def parse_cookies(raw: str) -> list[Cookie]:
    """Accept a Cookie header, a tokens.json map or a storage_state list."""
    raw = (raw or "").strip()
    if not raw:
        return []

    if raw[0] in "[{":
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            cookies = data.get("cookies")
            if isinstance(cookies, list):
                data = cookies
            else:
                return [
                    Cookie(str(name), str(value)) for name, value in data.items()
                ]
        if isinstance(data, list):
            parsed: list[Cookie] = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                value = item.get("value")
                if not name or value is None:
                    continue
                domain = _host(item.get("domain"))
                if item.get("domain") and domain is None:
                    # Analytics and other domains are not needed.
                    continue
                parsed.append(Cookie(str(name), str(value), domain))
            return parsed

    jar = SimpleCookie()
    try:
        jar.load(raw)
        return [Cookie(name, morsel.value) for name, morsel in jar.items()]
    except CookieError:
        pass

    pairs: list[Cookie] = []
    for part in raw.split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        if name.strip():
            pairs.append(Cookie(name.strip(), value.strip()))
    return pairs


def cookie_seed(raw: str) -> str:
    """Stable fingerprint of the pasted cookie, used to detect a re-paste."""
    normalised = (raw or "").strip()
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()
