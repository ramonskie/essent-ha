"""Persist the live cookie jar between Home Assistant restarts.

The Auth0 session cookie is rotated every time the integration refreshes the
session, so the copy from the initial configuration entry goes stale. The
rotated jar is stored per Essent account in ``.storage`` and only used when it
was created from the cookie that is currently in the config entry.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import const

STORE_VERSION = 1


def _key(account: str) -> str:
    return f"{const.DOMAIN}.session.{account}"


def _store(hass: HomeAssistant, account: str) -> Store[dict[str, Any]]:
    return Store(hass, STORE_VERSION, _key(account))


async def async_load(hass: HomeAssistant, account: str) -> dict[str, Any] | None:
    """Return the stored session for an account, or None."""
    return await _store(hass, account).async_load()


async def async_save(
    hass: HomeAssistant, account: str, seed: str, cookies: list[dict[str, str]]
) -> None:
    """Store the rotated cookies together with the seed they came from."""
    if not cookies:
        return
    await _store(hass, account).async_save(
        {
            "seed": seed,
            "cookies": cookies,
            "saved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
    )
