"""Mijn Essent JSON API client using only aiohttp.

The browser is not involved: the integration is configured with a Cookie
header copied from a logged-in browser session. The tariff endpoint returns
the full table (descriptions, unit prices, units and yearly amounts, all
excl. btw).
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

import aiohttp
from yarl import URL

from . import const
from .cookies import parse_cookies

_LOGGER = logging.getLogger(__name__)

WINDOW_DAYS = 92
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


def create_session(cookie_input: str) -> aiohttp.ClientSession:
    """Build a session whose cookie jar holds the pasted session cookies."""
    jar = aiohttp.CookieJar(unsafe=True)
    session = aiohttp.ClientSession(cookie_jar=jar)
    cookies = dict(parse_cookies(cookie_input))
    if cookies:
        jar.update_cookies(cookies, response_url=URL(const.BASE_URL))
    return session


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
            data={"supply_address_id": address_id},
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
