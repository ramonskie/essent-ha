"""Essent Tarieven: read Mijn Essent tariffs into input_number helpers."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import partial
from typing import Callable

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.util import dt as dt_util

from . import api, const
from .coordinator import EssentCoordinator
from .schedule import next_run_at

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor", "button"]


@dataclass
class EssentRuntime:
    coordinator: EssentCoordinator
    session: aiohttp.ClientSession
    unsub: Callable[[], None] | None = None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    session = api.create_session(str(entry.data.get(const.CONF_COOKIE, "")))
    coordinator = EssentCoordinator(hass, entry, session)
    entry.runtime_data = EssentRuntime(coordinator=coordinator, session=session)

    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await session.close()
        raise

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _schedule_next(hass, entry)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    runtime: EssentRuntime = entry.runtime_data
    if runtime.unsub is not None:
        runtime.unsub()
        runtime.unsub = None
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
