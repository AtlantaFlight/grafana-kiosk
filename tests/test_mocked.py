"""Tests with a mocked kiosk API."""

from copy import deepcopy
from datetime import timedelta
from ipaddress import ip_address

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.grafana_kiosk.const import DOMAIN

BASE = "http://10.0.0.5:8099"
STATUS = {
    "id": "pi1", "name": "Office A", "version": "v1",
    "displays": [
        {"id": "left", "name": "Left", "url": "https://g/d/noc", "current_url": "https://g/d/noc?kiosk=1",
         "preset": "NOC", "presets": ["NOC", "Network"], "online": True},
        {"id": "right", "name": "Right", "url": "https://g/d/x", "current_url": "",
         "preset": "", "presets": ["NOC", "Network"], "online": False},
    ],
    "audio": None,
}
DATA = {CONF_HOST: "10.0.0.5", CONF_PORT: 8099, CONF_TOKEN: "t"}


async def setup_entry(hass, aioclient_mock, status=STATUS):
    aioclient_mock.get(f"{BASE}/api/status", json=status)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="pi1", title="Office A", data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_zeroconf_flow(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    info = ZeroconfServiceInfo(
        ip_address=ip_address("10.0.0.5"), ip_addresses=[ip_address("10.0.0.5")],
        hostname="office-a.local.", name="office-a._grafana-kiosk._tcp.local.",
        port=8099, properties={}, type="_grafana-kiosk._tcp.local.",
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info
    )
    assert result["step_id"] == "zeroconf_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: "t"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA
    assert result["result"].unique_id == "pi1"

    # second discovery of the same host aborts
    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info
    )
    assert again["type"] is FlowResultType.ABORT


async def test_entities_without_audio_and_offline_display(hass, aioclient_mock) -> None:
    await setup_entry(hass, aioclient_mock)
    assert hass.states.get("media_player.office_a") is None  # audio disabled on kiosk
    assert hass.states.get("select.office_a_left_preset").state == "NOC"
    assert hass.states.get("select.office_a_right_preset").state == "unavailable"
    assert hass.states.get("button.office_a_flash_displays").state != "unavailable"


async def test_flash_button_uses_options(hass, aioclient_mock) -> None:
    entry = await setup_entry(hass, aioclient_mock)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"flash_color": [0, 255, 0], "flash_count": 3, "flash_period_ms": 500}
    )
    aioclient_mock.post(f"{BASE}/api/flash", json={})
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.office_a_flash_displays"}, blocking=True
    )
    call = [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/api/flash")][-1]
    assert call[2] == {"color": "#00ff00", "count": 3, "period_ms": 500}


async def test_reload_when_presets_change(hass, aioclient_mock) -> None:
    entry = await setup_entry(hass, aioclient_mock)
    assert hass.states.get("switch.office_a_left_alerts") is None

    changed = deepcopy(STATUS)
    for d in changed["displays"]:
        d["presets"].append("Alerts")
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/api/status", json=changed)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=10))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("switch.office_a_left_alerts") is not None


async def test_reauth_on_401(hass, aioclient_mock) -> None:
    aioclient_mock.get(f"{BASE}/api/status", status=401, json={"error": "invalid token"})
    entry = MockConfigEntry(domain=DOMAIN, unique_id="pi1", title="Office A", data=DATA)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert flows and flows[0]["context"]["source"] == "reauth"

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {CONF_TOKEN: "new"})
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] == "new"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
