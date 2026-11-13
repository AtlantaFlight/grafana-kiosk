"""Media player for TTS / chime alerts played on the kiosk's speakers."""

from __future__ import annotations

from typing import Any

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    BrowseMedia,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    async_process_play_media_url,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import KioskConfigEntry, KioskCoordinator
from .entity import KioskEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KioskConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    if coordinator.data.get("audio") is not None:
        async_add_entities([KioskMediaPlayer(coordinator)])


class KioskMediaPlayer(KioskEntity, MediaPlayerEntity):
    """Plays audio URLs on the kiosk (works with TTS and Chime TTS)."""

    _attr_name = None  # use the device name
    _attr_media_content_type = MediaType.MUSIC
    _attr_supported_features = (
        MediaPlayerEntityFeature.PLAY_MEDIA
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.BROWSE_MEDIA
        | MediaPlayerEntityFeature.MEDIA_ANNOUNCE
    )

    def __init__(self, coordinator: KioskCoordinator) -> None:
        super().__init__(coordinator, "media_player")

    @property
    def _audio(self) -> dict[str, Any]:
        return self.coordinator.data.get("audio") or {}

    @property
    def state(self) -> MediaPlayerState:
        if self._audio.get("state") == "playing":
            return MediaPlayerState.PLAYING
        return MediaPlayerState.IDLE

    @property
    def volume_level(self) -> float | None:
        return self._audio.get("volume")

    @property
    def is_volume_muted(self) -> bool | None:
        return self._audio.get("muted")

    @property
    def media_content_id(self) -> str | None:
        return self._audio.get("media") or None

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        if media_source.is_media_source_id(media_id):
            sourced = await media_source.async_resolve_media(
                self.hass, media_id, self.entity_id
            )
            media_id = sourced.url
        # Make relative HA URLs absolute and signed so the Pi can fetch them.
        media_id = async_process_play_media_url(self.hass, media_id)
        await self._call(self.coordinator.client.play(media_id))

    async def async_media_stop(self) -> None:
        await self._call(self.coordinator.client.stop())

    async def async_set_volume_level(self, volume: float) -> None:
        await self._call(self.coordinator.client.set_volume(volume=volume))

    async def async_mute_volume(self, mute: bool) -> None:
        await self._call(self.coordinator.client.set_volume(muted=mute))

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        return await media_source.async_browse_media(
            self.hass,
            media_content_id,
            content_filter=lambda item: item.media_content_type.startswith("audio/"),
        )
