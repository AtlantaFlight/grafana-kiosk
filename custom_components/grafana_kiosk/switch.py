"""One switch per display and preset, handy for Stream Deck keys."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from .coordinator import KioskConfigEntry, KioskCoordinator
from .entity import KioskDisplayEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KioskConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        PresetSwitch(coordinator, display_id, preset)
        for display_id, presets in coordinator.layout()
        for preset in presets
    )


class PresetSwitch(KioskDisplayEntity, SwitchEntity):
    """On while the preset is shown. Turning on switches to it; turning off does nothing."""

    _attr_icon = "mdi:monitor-shimmer"

    def __init__(
        self, coordinator: KioskCoordinator, display_id: str, preset: str
    ) -> None:
        super().__init__(coordinator, display_id, f"preset_{slugify(preset)}")
        self.preset = preset
        self._attr_name = f"{self.display_name} {preset}"

    @property
    def is_on(self) -> bool:
        return self.display.get("preset") == self.preset

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._call(
            self.coordinator.client.show_preset(self.display_id, self.preset)
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        # A display always shows something; pick another preset to switch away.
        self.async_write_ha_state()
