"""HTTP client for the grafana-kiosk control API."""

from __future__ import annotations

from typing import Any

import aiohttp


class KioskError(Exception):
    """The kiosk could not be reached or rejected the request."""


class KioskAuthError(KioskError):
    """The token was rejected."""


class KioskClient:
    """Talks to one grafana-kiosk device."""

    def __init__(
        self, session: aiohttp.ClientSession, host: str, port: int, token: str
    ) -> None:
        self._session = session
        self._base = f"http://{host}:{port}"
        self._headers = {"Authorization": f"Bearer {token}"}

    async def _request(self, method: str, path: str, body: Any = None) -> Any:
        try:
            async with self._session.request(
                method,
                self._base + path,
                json=body,
                headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 401:
                    raise KioskAuthError("invalid token")
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    raise KioskError(data.get("error", f"HTTP {resp.status}"))
                return data
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise KioskError(f"{method} {path}: {err}") from err

    async def status(self) -> dict[str, Any]:
        """Return the device status."""
        return await self._request("GET", "/api/status")

    async def show_preset(self, display: str, preset: str) -> None:
        """Switch a display to a preset."""
        await self._request(
            "POST", f"/api/displays/{display}/navigate", {"preset": preset}
        )

    async def show_url(self, display: str, url: str, kiosk: bool = True) -> None:
        """Switch a display to a URL."""
        await self._request(
            "POST", f"/api/displays/{display}/navigate", {"url": url, "kiosk": kiosk}
        )

    async def reload(self, display: str) -> None:
        """Reload a display."""
        await self._request("POST", f"/api/displays/{display}/reload", {})

    async def flash(
        self, display: str | None, color: str, count: int, period_ms: int
    ) -> None:
        """Flash one display, or all displays when display is None."""
        path = "/api/flash" if display is None else f"/api/displays/{display}/flash"
        await self._request(
            "POST", path, {"color": color, "count": count, "period_ms": period_ms}
        )

    async def play(self, url: str) -> None:
        """Play an audio URL."""
        await self._request("POST", "/api/audio/play", {"url": url})

    async def stop(self) -> None:
        """Stop audio."""
        await self._request("POST", "/api/audio/stop", {})

    async def set_volume(
        self, volume: float | None = None, muted: bool | None = None
    ) -> None:
        """Set volume (0-1) and/or mute."""
        body: dict[str, Any] = {}
        if volume is not None:
            body["volume"] = volume
        if muted is not None:
            body["muted"] = muted
        await self._request("POST", "/api/audio/volume", body)
