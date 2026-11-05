"""Dashboard URL text entity per display."""

from __future__ import annotations

from typing import Any

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import KioskConfigEntry, KioskCoordinator
from .entity import KioskDisplayEntity

MAX_STATE = 255  # Home Assistant state length limit


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KioskConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        DashboardUrl(coordinator, display_id) for display_id, _ in coordinator.layout()
    )


class DashboardUrl(KioskDisplayEntity, TextEntity):
    """The dashboard URL requested for a display.

    URLs longer than 255 characters are truncated in the state; the full value
    is in the ``url`` attribute. Use the grafana_kiosk.show service to set
    long URLs.
    """

    _attr_icon = "mdi:link-variant"
    _attr_mode = TextMode.TEXT
    _attr_native_max = MAX_STATE

    def __init__(self, coordinator: KioskCoordinator, display_id: str) -> None:
        super().__init__(coordinator, display_id, "url")
        self._attr_name = f"{self.display_name} URL"

    @property
    def native_value(self) -> str | None:
        url = self.display.get("url")
        return url[:MAX_STATE] if url else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "url": self.display.get("url"),
            "current_url": self.display.get("current_url"),
            "preset": self.display.get("preset") or None,
        }

    async def async_set_value(self, value: str) -> None:
        await self._call(self.coordinator.client.show_url(self.display_id, value))
