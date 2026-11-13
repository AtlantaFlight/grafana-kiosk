"""Grafana Kiosk integration: control grafana-kiosk displays from Home Assistant."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import KioskClient, KioskError
from .button import rgb_to_hex
from .const import (
    CONF_FLASH_COLOR,
    CONF_FLASH_COUNT,
    CONF_FLASH_PERIOD,
    DEFAULT_FLASH_COLOR,
    DEFAULT_FLASH_COUNT,
    DEFAULT_FLASH_PERIOD,
    DOMAIN,
)
from .coordinator import KioskConfigEntry, KioskCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BUTTON,
    Platform.MEDIA_PLAYER,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.TEXT,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

ATTR_DEVICE_ID = "device_id"
ATTR_DISPLAY = "display"
ATTR_URL = "url"
ATTR_PRESET = "preset"
ATTR_KIOSK = "kiosk"
ATTR_COLOR = "color"
ATTR_COUNT = "count"
ATTR_PERIOD = "period_ms"

SHOW_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string]),
            vol.Optional(ATTR_DISPLAY): cv.string,
            vol.Optional(ATTR_URL): cv.url,
            vol.Optional(ATTR_PRESET): cv.string,
            vol.Optional(ATTR_KIOSK, default=True): cv.boolean,
        }
    ),
    cv.has_at_least_one_key(ATTR_URL, ATTR_PRESET),
)

FLASH_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional(ATTR_DISPLAY): cv.string,
        vol.Optional(ATTR_COLOR): vol.All(
            vol.Coerce(list), vol.Length(min=3, max=3), [vol.All(int, vol.Range(0, 255))]
        ),
        vol.Optional(ATTR_COUNT): vol.All(int, vol.Range(1, 100)),
        vol.Optional(ATTR_PERIOD): vol.All(int, vol.Range(100, 10000)),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register services."""

    def coordinators(call: ServiceCall) -> list[KioskCoordinator]:
        registry = dr.async_get(hass)
        found = []
        for device_id in call.data[ATTR_DEVICE_ID]:
            device = registry.async_get(device_id)
            entry = None
            if device:
                for entry_id in device.config_entries:
                    e = hass.config_entries.async_get_entry(entry_id)
                    if e and e.domain == DOMAIN and e.state is ConfigEntryState.LOADED:
                        entry = e
            if entry is None:
                raise ServiceValidationError(f"{device_id} is not a loaded Grafana Kiosk device")
            found.append(entry.runtime_data)
        return found

    def displays(coordinator: KioskCoordinator, display: str | None) -> list[str]:
        """Resolve a display by id or name; None means all displays."""
        ids = [d["id"] for d in coordinator.data["displays"]]
        if display is None:
            return ids
        for d in coordinator.data["displays"]:
            if display in (d["id"], d["name"]):
                return [d["id"]]
        raise ServiceValidationError(
            f"{coordinator.data['name']} has no display {display!r} (have: {', '.join(ids)})"
        )

    async def show(call: ServiceCall) -> None:
        for coordinator in coordinators(call):
            for display_id in displays(coordinator, call.data.get(ATTR_DISPLAY)):
                try:
                    if ATTR_PRESET in call.data:
                        await coordinator.client.show_preset(display_id, call.data[ATTR_PRESET])
                    else:
                        await coordinator.client.show_url(
                            display_id, call.data[ATTR_URL], call.data[ATTR_KIOSK]
                        )
                except KioskError as err:
                    raise HomeAssistantError(str(err)) from err
            await coordinator.async_refresh()

    async def flash(call: ServiceCall) -> None:
        for coordinator in coordinators(call):
            opts = coordinator.config_entry.options
            color = call.data.get(ATTR_COLOR) or opts.get(CONF_FLASH_COLOR, DEFAULT_FLASH_COLOR)
            count = call.data.get(ATTR_COUNT) or opts.get(CONF_FLASH_COUNT, DEFAULT_FLASH_COUNT)
            period = call.data.get(ATTR_PERIOD) or opts.get(CONF_FLASH_PERIOD, DEFAULT_FLASH_PERIOD)
            display = call.data.get(ATTR_DISPLAY)
            targets = [None] if display is None else displays(coordinator, display)
            for display_id in targets:
                try:
                    await coordinator.client.flash(display_id, rgb_to_hex(color), int(count), int(period))
                except KioskError as err:
                    raise HomeAssistantError(str(err)) from err

    hass.services.async_register(DOMAIN, "show", show, schema=SHOW_SCHEMA)
    hass.services.async_register(DOMAIN, "flash", flash, schema=FLASH_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: KioskConfigEntry) -> bool:
    """Set up a kiosk from a config entry."""
    client = KioskClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        entry.data[CONF_TOKEN],
    )
    coordinator = KioskCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # Entities are created from the displays/presets configured on the kiosk;
    # reload when that configuration changes.
    layout = coordinator.layout()

    @callback
    def _check_layout() -> None:
        if coordinator.last_update_success and coordinator.layout() != layout:
            _LOGGER.info("Display/preset configuration of %s changed, reloading", entry.title)
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(coordinator.async_add_listener(_check_layout))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: KioskConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
