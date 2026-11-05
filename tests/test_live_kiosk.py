"""End-to-end tests against a running grafana-kiosk (see README "Testing").

Requires KIOSK_E2E=host:port:token pointing at a kiosk started with
testdata/e2e/config.yaml.
"""

import asyncio
import os

import aiohttp
import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr

from custom_components.grafana_kiosk.const import DOMAIN

E2E = os.environ.get("KIOSK_E2E")
pytestmark = [
    pytest.mark.skipif(not E2E, reason="KIOSK_E2E not set"),
    pytest.mark.usefixtures("socket_enabled"),
]


def kiosk():
    host, port, token = E2E.split(":")
    return host, int(port), token


async def api_status():
    host, port, token = kiosk()
    async with aiohttp.ClientSession() as s, s.get(
        f"http://{host}:{port}/api/status", headers={"Authorization": f"Bearer {token}"}
    ) as r:
        return await r.json()


async def setup(hass: HomeAssistant):
    host, port, token = kiosk()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    bad = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_PORT: port, CONF_TOKEN: "nope"}
    )
    assert bad["errors"] == {"base": "invalid_auth"}

    done = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_PORT: port, CONF_TOKEN: token}
    )
    assert done["type"] is FlowResultType.CREATE_ENTRY, done
    assert done["title"] == "E2E Pi"
    await hass.async_block_till_done()
    return done["result"]


async def refresh(hass, entry, delay=1.0):
    await asyncio.sleep(delay)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_cannot_connect(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: 1, CONF_TOKEN: "x"}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_entities_and_control(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.e2e_pi_left_preset", "option": "NOC"}, blocking=True,
    )

    # entities exist
    states = {s.entity_id: s for s in hass.states.async_all()}
    for eid in [
        "select.e2e_pi_left_preset", "select.e2e_pi_right_preset",
        "text.e2e_pi_left_url", "text.e2e_pi_right_url",
        "switch.e2e_pi_left_noc", "switch.e2e_pi_left_network",
        "switch.e2e_pi_right_alerts",
        "button.e2e_pi_flash_displays", "button.e2e_pi_flash_left",
        "button.e2e_pi_reload_right", "media_player.e2e_pi",
    ]:
        assert eid in states, f"missing {eid}; have {sorted(states)}"
    assert "switch.e2e_pi_left_alerts" not in states  # Alerts is right-only
    assert states["select.e2e_pi_right_preset"].attributes["options"] == ["NOC", "Network", "Alerts"]
    assert hass.states.get("select.e2e_pi_left_preset").state == "NOC"
    assert hass.states.get("switch.e2e_pi_left_noc").state == "on"

    # select -> real browser navigates
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.e2e_pi_right_preset", "option": "NOC"}, blocking=True,
    )
    await refresh(hass, entry)
    assert hass.states.get("select.e2e_pi_right_preset").state == "NOC"
    assert hass.states.get("switch.e2e_pi_right_alerts").state == "off"
    right = next(d for d in (await api_status())["displays"] if d["id"] == "right")
    assert right["current_url"].startswith("http://127.0.0.1:8765/d/noc/")

    # Stream Deck style: preset switch on
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.e2e_pi_right_alerts"}, blocking=True
    )
    await refresh(hass, entry)
    assert hass.states.get("switch.e2e_pi_right_alerts").state == "on"
    assert hass.states.get("select.e2e_pi_right_preset").state == "Alerts"

    # text: custom URL -> select becomes unknown
    custom = "http://127.0.0.1:8765/d/alert/?var-host=db1"
    await hass.services.async_call(
        "text", "set_value", {"entity_id": "text.e2e_pi_left_url", "value": custom}, blocking=True
    )
    await refresh(hass, entry)
    url_state = hass.states.get("text.e2e_pi_left_url")
    assert url_state.state == custom
    assert "var-host=db1" in url_state.attributes["current_url"]
    assert hass.states.get("select.e2e_pi_left_preset").state == "unknown"

    # flash button + service
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.e2e_pi_flash_displays"}, blocking=True
    )
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, entry.unique_id)})
    await hass.services.async_call(
        DOMAIN, "flash",
        {"device_id": device.id, "display": "Right", "color": [0, 128, 255], "count": 2},
        blocking=True,
    )

    # show service with preset and with an alert dashboard URL
    await hass.services.async_call(
        DOMAIN, "show", {"device_id": device.id, "preset": "Network"}, blocking=True
    )
    await refresh(hass, entry)
    assert hass.states.get("select.e2e_pi_left_preset").state == "Network"
    assert hass.states.get("select.e2e_pi_right_preset").state == "Network"
    await hass.services.async_call(
        DOMAIN, "show",
        {"device_id": device.id, "display": "left", "url": "http://127.0.0.1:8765/d/noc/?orgId=1"},
        blocking=True,
    )
    await refresh(hass, entry)
    assert hass.states.get("select.e2e_pi_left_preset").state == "NOC"

    # media player (what Chime TTS calls)
    await hass.services.async_call(
        "media_player", "volume_set",
        {"entity_id": "media_player.e2e_pi", "volume_level": 0.35}, blocking=True,
    )
    await hass.services.async_call(
        "media_player", "play_media",
        {
            "entity_id": "media_player.e2e_pi",
            "media_content_id": "http://127.0.0.1:8765/chime.mp3",
            "media_content_type": "music",
            "announce": True,
        },
        blocking=True,
    )
    mp = hass.states.get("media_player.e2e_pi")
    assert mp.state == "playing", mp
    assert mp.attributes["volume_level"] == 0.35
    await hass.services.async_call(
        "media_player", "media_stop", {"entity_id": "media_player.e2e_pi"}, blocking=True
    )
    assert hass.states.get("media_player.e2e_pi").state == "idle"

    # leave displays as they started
    await hass.services.async_call(
        DOMAIN, "show", {"device_id": device.id, "display": "right", "preset": "Network"}, blocking=True
    )
    assert await hass.config_entries.async_unload(entry.entry_id)
