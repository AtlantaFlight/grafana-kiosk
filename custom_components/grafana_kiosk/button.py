"""Flash and reload buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_FLASH_COLOR,
    CONF_FLASH_COUNT,
    CONF_FLASH_PERIOD,
    DEFAULT_FLASH_COLOR,
    DEFAULT_FLASH_COUNT,
    DEFAULT_FLASH_PERIOD,
)
from .coordinator import KioskConfigEntry, KioskCoordinator
from .entity import KioskDisplayEntity, KioskEntity


def rgb_to_hex(rgb: list[int]) -> str:
    """[r, g, b] -> #rrggbb."""
    return "#{:02x}{:02x}{:02x}".format(*rgb)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KioskConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[ButtonEntity] = [FlashButton(coordinator, None)]
    for display_id, _ in coordinator.layout():
        entities.append(FlashButton(coordinator, display_id))
        entities.append(ReloadButton(coordinator, display_id))
    async_add_entities(entities)


class FlashButton(KioskEntity, ButtonEntity):
    """Flash all displays (display_id None) or one display.

    Colour, pulse count and pulse length come from the integration options.
    """

    _attr_icon = "mdi:alarm-light"

    def __init__(self, coordinator: KioskCoordinator, display_id: str | None) -> None:
        super().__init__(coordinator, f"{display_id}_flash" if display_id else "flash")
        self.display_id = display_id
        if display_id is None:
            self._attr_name = "Flash displays"
        else:
            name = (coordinator.display(display_id) or {}).get("name", display_id)
            self._attr_name = f"Flash {name}"

    async def async_press(self) -> None:
        opts = self.coordinator.config_entry.options
        await self._call(
            self.coordinator.client.flash(
                self.display_id,
                rgb_to_hex(opts.get(CONF_FLASH_COLOR, DEFAULT_FLASH_COLOR)),
                int(opts.get(CONF_FLASH_COUNT, DEFAULT_FLASH_COUNT)),
                int(opts.get(CONF_FLASH_PERIOD, DEFAULT_FLASH_PERIOD)),
            )
        )


class ReloadButton(KioskDisplayEntity, ButtonEntity):
    """Reload the page on a display."""

    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator: KioskCoordinator, display_id: str) -> None:
        super().__init__(coordinator, display_id, "reload")
        self._attr_name = f"Reload {self.display_name}"

    async def async_press(self) -> None:
        await self._call(self.coordinator.client.reload(self.display_id))
