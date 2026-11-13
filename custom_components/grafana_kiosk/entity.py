"""Base entities for Grafana Kiosk."""

from __future__ import annotations

from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import KioskError
from .const import DOMAIN
from .coordinator import KioskCoordinator


class KioskEntity(CoordinatorEntity[KioskCoordinator]):
    """An entity belonging to a kiosk device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: KioskCoordinator, key: str) -> None:
        super().__init__(coordinator)
        data = coordinator.data
        self._attr_unique_id = f"{data['id']}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, data["id"])},
            name=data["name"],
            manufacturer="Grafana Kiosk",
            model="grafana-kiosk",
            sw_version=data.get("version") or None,
        )

    async def _call(self, coro: Any) -> None:
        """Run an API call, surface errors and refresh state."""
        try:
            await coro
        except KioskError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_refresh()


class KioskDisplayEntity(KioskEntity):
    """An entity for one display of a kiosk."""

    def __init__(
        self, coordinator: KioskCoordinator, display_id: str, key: str
    ) -> None:
        super().__init__(coordinator, f"{display_id}_{key}")
        self.display_id = display_id

    @property
    def display(self) -> dict[str, Any]:
        """Current status of this display."""
        return self.coordinator.display(self.display_id) or {}

    @property
    def display_name(self) -> str:
        """Friendly name of this display."""
        return self.display.get("name", self.display_id)

    @property
    def available(self) -> bool:
        return super().available and bool(self.display.get("online"))
