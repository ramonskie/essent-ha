"""Essent Tarieven: read Mijn Essent tariffs into input_number helpers."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from typing import Callable

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from . import api, const, store
from .cookies import cookie_seed
from .coordinator import EssentCoordinator
from .schedule import next_run_at

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor", "button"]

# An access token lives about ten hours and the refresh-token cookie a week.
# Rotating the tokens every six hours keeps a monthly or quarterly tariff run
# from ever waking up to a dead session.
KEEP_ALIVE = timedelta(hours=6)


@dataclass
class EssentRuntime:
    coordinator: EssentCoordinator
    session: aiohttp.ClientSession
    unsub: Callable[[], None] | None = None
    unsub_keep_alive: Callable[[], None] | None = None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    raw_cookie = str(entry.data.get(const.CONF_COOKIE, ""))
    seed = cookie_seed(raw_cookie)
    account = str(entry.unique_id or entry.entry_id)

    session = api.create_session(raw_cookie)
    stored = await store.async_load(hass, account)
    if stored and stored.get("seed") == seed:
        api.import_cookies(session, stored.get("cookies") or [])

    coordinator = EssentCoordinator(hass, entry, session, seed, account)
    entry.runtime_data = EssentRuntime(coordinator=coordinator, session=session)

    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await session.close()
        raise

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _schedule_next(hass, entry)
    runtime: EssentRuntime = entry.runtime_data
    runtime.unsub_keep_alive = async_track_time_interval(
        hass, partial(_keep_alive, hass, entry), KEEP_ALIVE
    )
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    runtime: EssentRuntime = entry.runtime_data
    for unsub in (runtime.unsub, runtime.unsub_keep_alive):
        if unsub is not None:
            unsub()
    runtime.unsub = None
    runtime.unsub_keep_alive = None
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await runtime.session.close()
    return unloaded


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _schedule_next(hass: HomeAssistant, entry: ConfigEntry) -> None:
    runtime: EssentRuntime = entry.runtime_data
    if runtime.unsub is not None:
        runtime.unsub()
        runtime.unsub = None

    next_run = next_run_at(
        str(entry.data.get(const.CONF_INTERVAL, const.DEFAULT_INTERVAL)),
        str(entry.data.get(const.CONF_RUN_AT, const.DEFAULT_RUN_AT)),
        dt_util.now(),
    )
    if next_run is None:
        return

    _LOGGER.info("Next Essent update: %s", next_run.isoformat(timespec="minutes"))
    runtime.unsub = async_track_point_in_time(
        hass, partial(_trigger, hass, entry), next_run
    )


def _trigger(hass: HomeAssistant, entry: ConfigEntry, _now) -> None:
    hass.async_create_task(_async_run_and_reschedule(hass, entry))


async def _async_run_and_reschedule(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    await entry.runtime_data.coordinator.async_refresh()
    _schedule_next(hass, entry)


def _keep_alive(hass: HomeAssistant, entry: ConfigEntry, _now) -> None:
    hass.async_create_task(
        entry.runtime_data.coordinator.async_keep_alive(),
        f"essent keep alive {entry.entry_id}",
    )
