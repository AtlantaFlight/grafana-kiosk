"""Polling coordinator for a grafana-kiosk device."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import KioskAuthError, KioskClient, KioskError
from .const import DOMAIN, SCAN_INTERVAL_SECONDS

_LOGGER = logging.getLogger(__name__)

type KioskConfigEntry = ConfigEntry[KioskCoordinator]


class KioskCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches /api/status from one kiosk."""

    config_entry: KioskConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: KioskConfigEntry, client: KioskClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=SCAN_INTERVAL_SECONDS),
        )
        self.client = client

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.client.status()
        except KioskAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except KioskError as err:
            raise UpdateFailed(str(err)) from err

    def display(self, display_id: str) -> dict[str, Any] | None:
        """Return the status of one display."""
        for d in self.data.get("displays", []):
            if d["id"] == display_id:
                return d
        return None

    def layout(self) -> list[tuple[str, tuple[str, ...]]]:
        """Displays and their presets; entities are created from this."""
        return [(d["id"], tuple(d["presets"])) for d in self.data.get("displays", [])]
