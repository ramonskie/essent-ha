"""Coordinator: fetch tariffs and write the mapped input_number helpers."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.util import dt as dt_util

from . import api, apply, const, extract
from .mapping import load_constants, load_derived, load_mapping

_LOGGER = logging.getLogger(__name__)


def mapping_path(hass: HomeAssistant, entry: ConfigEntry) -> Path:
    configured = str(entry.data.get(const.CONF_MAPPING) or "").strip()
    if not configured:
        return Path(hass.config.path(const.DEFAULT_MAPPING))
    path = Path(configured)
    if not path.is_absolute():
        path = Path(hass.config.path(configured))
    return path


async def async_write_values(
    hass: HomeAssistant, entry: ConfigEntry, values: dict[str, dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    """Evaluate the mapping and call input_number.set_value for each target."""
    path = mapping_path(hass, entry)
    if path.is_file():
        mapping = load_mapping(path)
        derived = load_derived(path)
        constants = load_constants(path)
    else:
        mapping = {}
        derived = dict(const.BUILTIN_DERIVED)
        constants = {}

    written: list[dict[str, Any]] = []
    targets, skipped, errors = apply.resolve_targets(
        values, mapping, derived, constants
    )

    for key, entity, value in targets:
        state = hass.states.get(entity)
        if state is None:
            skipped.append(
                {"key": key, "entity": entity, "reason": "entity not found"}
            )
            continue

        rounded = round(value, 6)
        low = state.attributes.get("min")
        high = state.attributes.get("max")
        if low is not None and high is not None:
            try:
                if not float(low) <= rounded <= float(high):
                    errors.append(
                        {
                            "key": key,
                            "entity": entity,
                            "error": f"{rounded} outside range {low}..{high}",
                        }
                    )
                    continue
            except (TypeError, ValueError):
                pass

        try:
            domain = entity.split(".", 1)[0]
            await hass.services.async_call(
                domain,
                "set_value",
                {"entity_id": entity, "value": rounded},
                blocking=True,
            )
        except Exception as err:  # noqa: BLE001 - surface to the sensor
            errors.append({"key": key, "entity": entity, "error": str(err)})
            continue
        written.append({"key": key, "entity": entity, "value": rounded})

    return {"written": written, "skipped": skipped, "errors": errors}


class EssentCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch on a calendar schedule; no fixed polling interval."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        session: aiohttp.ClientSession,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=const.DOMAIN,
            update_interval=None,
        )
        self.entry = entry
        self.session = session

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            responses = await api.fetch_tariffs(self.session)
        except api.EssentApiError as err:
            raise UpdateFailed(str(err)) from err

        extracted = extract.extract([], responses, assume_btw="excl")
        values = extracted["values"]
        result: dict[str, Any] = {
            "values": values,
            "counts": extracted["counts"],
            "written": [],
            "skipped": [],
            "errors": [],
            "updated_at": dt_util.utcnow(),
        }

        if self.entry.data.get(const.CONF_WRITE, const.DEFAULT_WRITE):
            result.update(await async_write_values(self.hass, self.entry, values))

        return result
