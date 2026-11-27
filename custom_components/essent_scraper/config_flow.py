"""Config and options flow for the Essent integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector

from . import api, const

_LOGGER = logging.getLogger(__name__)

COOKIE_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(multiline=True)
)


def _schema(defaults: dict[str, Any], *, options: bool) -> vol.Schema:
    cookie = vol.Optional if options else vol.Required
    return vol.Schema(
        {
            cookie(
                const.CONF_COOKIE, default=str(defaults.get(const.CONF_COOKIE, ""))
            ): COOKIE_SELECTOR,
            vol.Optional(
                const.CONF_INTERVAL,
                default=str(defaults.get(const.CONF_INTERVAL, const.DEFAULT_INTERVAL)),
            ): vol.In(const.INTERVALS),
            vol.Optional(
                const.CONF_RUN_AT,
                default=str(defaults.get(const.CONF_RUN_AT, const.DEFAULT_RUN_AT)),
            ): str,
            vol.Optional(
                const.CONF_MAPPING, default=str(defaults.get(const.CONF_MAPPING, ""))
            ): str,
            vol.Optional(
                const.CONF_WRITE,
                default=bool(defaults.get(const.CONF_WRITE, const.DEFAULT_WRITE)),
            ): bool,
        }
    )


async def _validate(cookie: str) -> str:
    """Return the account id, raising EssentApiError when the cookie fails."""
    session = api.create_session(cookie)
    try:
        account = await api.fetch_account_id(session)
        await api.fetch_tariffs(session)
        return account
    finally:
        await session.close()


def _error_key(err: api.EssentApiError) -> str:
    if err.status in (401, 403):
        return "invalid_auth"
    return "cannot_connect"


class EssentConfigFlow(config_entries.ConfigFlow, domain=const.DOMAIN):
    """Add the integration with a Cookie header from a logged-in browser."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            cookie = str(user_input.get(const.CONF_COOKIE, "")).strip()
            if not cookie:
                errors["base"] = "invalid_auth"
            else:
                try:
                    account = await _validate(cookie)
                except api.EssentApiError as err:
                    _LOGGER.debug("Cookie validation failed: %s", err)
                    errors["base"] = _error_key(err)
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Unexpected error while validating the cookie")
                    errors["base"] = "unknown"
                else:
                    await self.async_set_unique_id(account)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=const.NAME,
                        data={
                            const.CONF_COOKIE: cookie,
                            const.CONF_INTERVAL: user_input.get(
                                const.CONF_INTERVAL, const.DEFAULT_INTERVAL
                            ),
                            const.CONF_RUN_AT: user_input.get(
                                const.CONF_RUN_AT, const.DEFAULT_RUN_AT
                            ),
                            const.CONF_MAPPING: user_input.get(const.CONF_MAPPING, ""),
                            const.CONF_WRITE: user_input.get(
                                const.CONF_WRITE, const.DEFAULT_WRITE
                            ),
                        },
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(user_input or {}, options=False),
            errors=errors,
        )

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return EssentOptionsFlow()


class EssentOptionsFlow(config_entries.OptionsFlow):
    """Change the cookie, schedule, mapping or write behaviour."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        entry = self.config_entry
        errors: dict[str, str] = {}

        if user_input is not None:
            cookie = (
                str(user_input.get(const.CONF_COOKIE, "")).strip()
                or str(entry.data.get(const.CONF_COOKIE, ""))
            )
            try:
                await _validate(cookie)
            except api.EssentApiError as err:
                _LOGGER.debug("Cookie validation failed: %s", err)
                errors["base"] = _error_key(err)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error while validating the cookie")
                errors["base"] = "unknown"
            else:
                new_data = {
                    **entry.data,
                    const.CONF_COOKIE: cookie,
                    const.CONF_INTERVAL: user_input.get(
                        const.CONF_INTERVAL,
                        entry.data.get(const.CONF_INTERVAL, const.DEFAULT_INTERVAL),
                    ),
                    const.CONF_RUN_AT: user_input.get(
                        const.CONF_RUN_AT,
                        entry.data.get(const.CONF_RUN_AT, const.DEFAULT_RUN_AT),
                    ),
                    const.CONF_MAPPING: user_input.get(const.CONF_MAPPING, ""),
                    const.CONF_WRITE: user_input.get(
                        const.CONF_WRITE, const.DEFAULT_WRITE
                    ),
                }
                self.hass.config_entries.async_update_entry(entry, data=new_data)
                return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="init",
            data_schema=_schema(
                {**entry.data, const.CONF_COOKIE: ""}, options=True
            ),
            errors=errors,
        )
