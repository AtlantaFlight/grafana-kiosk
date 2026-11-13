"""Preset select per display."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import KioskConfigEntry, KioskCoordinator
from .entity import KioskDisplayEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KioskConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        PresetSelect(coordinator, display_id) for display_id, _ in coordinator.layout()
    )


class PresetSelect(KioskDisplayEntity, SelectEntity):
    """Shows and sets the preset on a display. Unknown when a custom URL is shown."""

    _attr_icon = "mdi:monitor-dashboard"

    def __init__(self, coordinator: KioskCoordinator, display_id: str) -> None:
        super().__init__(coordinator, display_id, "preset")
        self._attr_name = f"{self.display_name} preset"

    @property
    def options(self) -> list[str]:
        return list(self.display.get("presets", []))

    @property
    def current_option(self) -> str | None:
        return self.display.get("preset") or None

    async def async_select_option(self, option: str) -> None:
        await self._call(self.coordinator.client.show_preset(self.display_id, option))
