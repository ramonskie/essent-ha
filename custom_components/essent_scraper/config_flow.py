"""Config, options and reauth flow for the Essent integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector

from . import api, const, store
from .cookies import cookie_seed, has_renewable_cookie, parse_cookies

_LOGGER = logging.getLogger(__name__)

COOKIE_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(multiline=True)
)


class MissingSessionCookie(RuntimeError):
    """The paste has neither the Auth0 session cookie nor a refresh token."""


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


async def _validate(cookie: str) -> tuple[str, str, list[dict[str, str]]]:
    """Log in (silently) and return account, cookies for the entry, live jar."""
    cookies = parse_cookies(cookie)
    if not has_renewable_cookie(cookies):
        raise MissingSessionCookie

    session = api.create_session(cookies)
    try:
        account = await api.ensure_session(session)
        return account, api.auth_header(session) or cookie, api.export_cookies(session)
    finally:
        await session.close()


async def _remember(
    hass: Any, account: str, header: str, cookies: list[dict[str, str]]
) -> None:
    """Save the freshly minted tokens so setup does not log in a second time."""
    try:
        await store.async_save(hass, account, cookie_seed(header), cookies)
    except Exception:  # noqa: BLE001 - setup can still mint tokens again
        _LOGGER.warning("Could not store the validated Essent session", exc_info=True)


def _error_key(err: Exception) -> str:
    if isinstance(err, MissingSessionCookie):
        return "session_cookie_required"
    if isinstance(err, api.SessionExpired):
        return "invalid_auth"
    if isinstance(err, api.EssentApiError):
        return "invalid_auth" if err.status in (401, 403) else "cannot_connect"
    return "unknown"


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
                errors["base"] = "session_cookie_required"
            else:
                try:
                    account, header, exported = await _validate(cookie)
                except (MissingSessionCookie, api.SessionExpired, api.EssentApiError) as err:
                    _LOGGER.debug("Cookie validation failed: %s", err)
                    errors["base"] = _error_key(err)
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Unexpected error while validating the cookie")
                    errors["base"] = "unknown"
                else:
                    await _remember(self.hass, account, header, exported)
                    await self.async_set_unique_id(account)
                    existing = next(
                        (
                            entry
                            for entry in self._async_current_entries()
                            if entry.unique_id == account
                        ),
                        None,
                    )
                    if existing is not None:
                        # The login above rotated the cookies; keep the entry
                        # in sync so the abort does not leave it with a dead one.
                        self.hass.config_entries.async_update_entry(
                            existing,
                            data={**existing.data, const.CONF_COOKIE: header},
                        )
                        return self.async_abort(reason="already_configured")
                    return self.async_create_entry(
                        title=const.NAME,
                        data={
                            const.CONF_COOKIE: header,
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

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """The stored Auth0 session expired; ask for a fresh cookie."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            cookie = str(user_input.get(const.CONF_COOKIE, "")).strip()
            try:
                account, header, exported = await _validate(cookie)
            except (MissingSessionCookie, api.SessionExpired, api.EssentApiError) as err:
                _LOGGER.debug("Cookie validation failed: %s", err)
                errors["base"] = _error_key(err)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error while validating the cookie")
                errors["base"] = "unknown"
            else:
                if entry.unique_id and entry.unique_id != account:
                    errors["base"] = "wrong_account"
                else:
                    await _remember(self.hass, account, header, exported)
                    return self.async_update_reload_and_abort(
                        entry, data_updates={const.CONF_COOKIE: header}
                    )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {vol.Required(const.CONF_COOKIE, default=""): COOKIE_SELECTOR}
            ),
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
            cookie = str(user_input.get(const.CONF_COOKIE, "")).strip()
            if not cookie:
                return self._save(user_input, str(entry.data.get(const.CONF_COOKIE, "")))
            try:
                account, header, exported = await _validate(cookie)
            except (MissingSessionCookie, api.SessionExpired, api.EssentApiError) as err:
                _LOGGER.debug("Cookie validation failed: %s", err)
                errors["base"] = _error_key(err)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error while validating the cookie")
                errors["base"] = "unknown"
            else:
                if entry.unique_id and entry.unique_id != account:
                    errors["base"] = "wrong_account"
                else:
                    await _remember(self.hass, account, header, exported)
                    return self._save(user_input, header)

        return self.async_show_form(
            step_id="init",
            data_schema=_schema(
                {**entry.data, const.CONF_COOKIE: ""}, options=True
            ),
            errors=errors,
        )

    def _save(
        self, user_input: dict[str, Any], cookie: str
    ) -> config_entries.ConfigFlowResult:
        entry = self.config_entry
        self.hass.config_entries.async_update_entry(
            entry,
            data={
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
            },
        )
        return self.async_create_entry(title="", data={})
