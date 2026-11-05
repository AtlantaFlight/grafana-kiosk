"""Config flow for Grafana Kiosk."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import KioskAuthError, KioskClient, KioskError
from .const import (
    CONF_FLASH_COLOR,
    CONF_FLASH_COUNT,
    CONF_FLASH_PERIOD,
    DEFAULT_FLASH_COLOR,
    DEFAULT_FLASH_COUNT,
    DEFAULT_FLASH_PERIOD,
    DEFAULT_PORT,
    DOMAIN,
)

TOKEN_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)


class GrafanaKioskConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a grafana-kiosk device."""

    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._port: int = DEFAULT_PORT

    async def _validate(
        self, host: str, port: int, token: str
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        client = KioskClient(async_get_clientsession(self.hass), host, port, token)
        try:
            return await client.status(), {}
        except KioskAuthError:
            return None, {"base": "invalid_auth"}
        except KioskError:
            return None, {"base": "cannot_connect"}

    async def _create(
        self, status: dict[str, Any], host: str, port: int, token: str
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(status["id"])
        self._abort_if_unique_id_configured(
            updates={CONF_HOST: host, CONF_PORT: port, CONF_TOKEN: token}
        )
        return self.async_create_entry(
            title=status["name"],
            data={CONF_HOST: host, CONF_PORT: port, CONF_TOKEN: token},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            status, errors = await self._validate(
                user_input[CONF_HOST], user_input[CONF_PORT], user_input[CONF_TOKEN]
            )
            if status:
                return await self._create(
                    status, user_input[CONF_HOST], user_input[CONF_PORT], user_input[CONF_TOKEN]
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
                vol.Required(CONF_TOKEN): TOKEN_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        self._host = discovery_info.host
        self._port = discovery_info.port or DEFAULT_PORT
        self._async_abort_entries_match({CONF_HOST: self._host})
        self.context["title_placeholders"] = {"name": discovery_info.hostname.removesuffix(".local.")}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._host
        errors: dict[str, str] = {}
        if user_input is not None:
            status, errors = await self._validate(self._host, self._port, user_input[CONF_TOKEN])
            if status:
                return await self._create(status, self._host, self._port, user_input[CONF_TOKEN])
        return self.async_show_form(
            step_id="zeroconf_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): TOKEN_SELECTOR}),
            description_placeholders={"host": f"{self._host}:{self._port}"},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            status, errors = await self._validate(
                entry.data[CONF_HOST], entry.data[CONF_PORT], user_input[CONF_TOKEN]
            )
            if status:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: user_input[CONF_TOKEN]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): TOKEN_SELECTOR}),
            errors=errors,
        )

    @staticmethod
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return GrafanaKioskOptionsFlow()


class GrafanaKioskOptionsFlow(OptionsFlow):
    """Defaults for the flash buttons."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        opts = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_FLASH_COLOR, default=opts.get(CONF_FLASH_COLOR, DEFAULT_FLASH_COLOR)
                ): selector.ColorRGBSelector(),
                vol.Required(
                    CONF_FLASH_COUNT, default=opts.get(CONF_FLASH_COUNT, DEFAULT_FLASH_COUNT)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=100, mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_FLASH_PERIOD, default=opts.get(CONF_FLASH_PERIOD, DEFAULT_FLASH_PERIOD)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=100, max=10000, step=50, unit_of_measurement="ms",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
