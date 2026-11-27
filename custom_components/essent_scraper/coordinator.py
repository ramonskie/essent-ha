"""Coordinator: fetch tariffs, refresh the session and write helpers."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.util import dt as dt_util

from . import api, apply, const, extract, store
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
        seed: str,
        account: str,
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
        self.seed = seed
        self.account = account
        self._session_lock = asyncio.Lock()

    async def _async_save_session(self) -> None:
        try:
            await store.async_save(
                self.hass, self.account, self.seed, api.export_cookies(self.session)
            )
        except Exception:  # noqa: BLE001 - never fail a scrape for this
            _LOGGER.warning("Could not store the refreshed Essent session", exc_info=True)

    async def async_keep_alive(self) -> None:
        """Mint fresh tokens so the session never idles out.

        ``/auth/refresh/`` is the cheap route, but Essent stops accepting it a
        while after the last login, so the fallback replays the login redirect
        with the stored Auth0 cookie. Either way the cookie jar is rotated and
        stored again, which keeps both the access token and the Auth0 session
        alive between monthly or quarterly tariff runs.
        """
        if (
            str(self.entry.data.get(const.CONF_INTERVAL, const.DEFAULT_INTERVAL))
            == "off"
        ):
            return

        async with self._session_lock:
            last: Exception | None = None
            for step in (api.refresh_tokens, api.silent_login):
                try:
                    await step(self.session)
                except (api.SessionExpired, api.EssentApiError) as err:
                    _LOGGER.debug("Essent %s failed: %s", step.__name__, err)
                    last = err
                except Exception:  # noqa: BLE001 - keep the schedule alive
                    _LOGGER.exception("Unexpected error during the Essent keep-alive")
                    return
                else:
                    await self._async_save_session()
                    return

            if isinstance(last, api.EssentApiError) and last.status == 0:
                _LOGGER.warning("Essent keep-alive could not reach the site: %s", last)
                return
            _LOGGER.warning("Essent session expired: %s", last)
            self.entry.async_start_reauth(self.hass)

    async def _async_update_data(self) -> dict[str, Any]:
        async with self._session_lock:
            try:
                await api.ensure_session(self.session)
                try:
                    responses = await api.fetch_tariffs(self.session)
                except api.EssentApiError as err:
                    if err.status not in (401, 403):
                        raise
                    # The userinfo fast-path can accept a jar whose token the
                    # contracts API rejects; renew once and retry.
                    _LOGGER.debug(
                        "Tariff API refused the session (%s); renewing and retrying",
                        err,
                    )
                    await api.renew(self.session)
                    responses = await api.fetch_tariffs(self.session)
            except api.SessionExpired as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except api.EssentApiError as err:
                if err.status in (401, 403):
                    raise ConfigEntryAuthFailed(
                        f"{err}; paste a fresh cookie from auth.essent.nl"
                    ) from err
                raise UpdateFailed(str(err)) from err
            finally:
                await self._async_save_session()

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
