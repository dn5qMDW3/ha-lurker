"""What the device page shows."""

import asyncio
from pathlib import Path

import aiohttp
from conftest import JPEG, Phones, Start, add_camera, browser, send
from custom_components.lurker import const
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest

type Client = aiohttp.ClientSession

STATE = "sensor.flat_state"
HEARD = "sensor.flat_last_heard"
PICTURE = "image.flat_last_picture"
ALERT = "event.flat_last_alert"


def value(hass: HomeAssistant, entity: str) -> str:
    state = hass.states.get(entity)
    assert state, f"{entity} is missing"
    return state.state


async def test_one_device_that_only_shows(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Whoever gets into Home Assistant must not be able to switch Lurker off."""
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.name == "Flat"
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert {entity.entity_id for entity in entities} == {STATE, HEARD, PICTURE, ALERT}
    assert "lurker" not in hass.services.async_services()


async def test_the_state_follows_the_camera(
    hass: HomeAssistant,
    client: Client,
    entry: ConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(const, "SILENCE", 0.5)
    assert value(hass, STATE) == "off"
    for sent, shown in (("watching", "watching"), ("person", "person")):
        await send(client, entry, "heartbeat", state=sent)
        assert value(hass, STATE) == shown
    await send(client, entry, "heartbeat", state="something new")
    assert value(hass, STATE) == "watching"
    await asyncio.sleep(0.8)
    assert value(hass, STATE) == "silent"
    await send(client, entry, "heartbeat")
    assert value(hass, STATE) == "watching"
    await send(client, entry, "disarm")
    assert value(hass, STATE) == "off"


async def test_the_last_picture_can_be_seen(
    hass: HomeAssistant, client: Client, entry: ConfigEntry
) -> None:
    assert value(hass, PICTURE) == "unknown"
    await send(client, entry, "snapshot", JPEG)
    assert value(hass, PICTURE) != "unknown"
    address = hass.states.get(PICTURE).attributes["entity_picture"]
    async with client.get(address) as reply:
        assert reply.status == 200
        assert reply.content_type == "image/jpeg"
        assert await reply.read() == JPEG


async def test_each_picture_replaces_the_last(
    hass: HomeAssistant, client: Client, entry: ConfigEntry
) -> None:
    for data in (JPEG, JPEG + b"2"):
        await send(client, entry, "snapshot", data)
        address = hass.states.get(PICTURE).attributes["entity_picture"]
        async with client.get(address) as reply:
            assert await reply.read() == data


async def test_the_last_alert_is_an_event(
    hass: HomeAssistant, client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    """Also when no phone can be told, for the owner's own automations."""
    phones.broken = {"mobile_app_one", "mobile_app_two"}
    await send(client, entry, detail="By the door")
    alert = hass.states.get(ALERT)
    assert alert.attributes["event_type"] == "person"
    assert alert.attributes["detail"] == "By the door"
    await send(client, entry, "problem", quiet=True)
    assert hass.states.get(ALERT).attributes["event_type"] == "notice"


async def test_a_repeat_is_one_event(
    hass: HomeAssistant, client: Client, entry: ConfigEntry
) -> None:
    seen = []
    hass.bus.async_listen(
        "state_changed",
        lambda event: seen.append(event)
        if event.data["entity_id"] == ALERT
        else None,
    )
    for _ in range(3):
        await send(client, entry, id="3f2504e0-4f89-41d3-9a0c-0305e82c3301")
    await hass.async_block_till_done()
    assert len(seen) == 1


async def test_silence_is_an_event(
    hass: HomeAssistant,
    client: Client,
    entry: ConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(const, "SILENCE", 0.3)
    await send(client, entry, "heartbeat")
    await asyncio.sleep(0.6)
    assert hass.states.get(ALERT).attributes["event_type"] == "silent"


async def test_heartbeats_do_not_fill_the_database(
    hass: HomeAssistant, client: Client, entry: ConfigEntry
) -> None:
    await send(client, entry, "heartbeat")
    first = value(hass, HEARD)
    assert first != "unknown"
    await asyncio.sleep(1.1)
    await send(client, entry, "heartbeat")
    assert value(hass, HEARD) == first
    await send(client, entry, "disarm")
    assert value(hass, HEARD) != first, "exact once it is off"


async def test_a_restart_keeps_what_is_known(
    start: Start, config: Path, phones: Phones
) -> None:
    hass = await start()
    entry, _ = await add_camera(hass)
    async with browser(config) as client:
        await send(client, entry, "heartbeat")
        await send(client, entry, "person", JPEG, detail="By the door")
    heard = value(hass, HEARD)
    hass = await start()
    assert value(hass, STATE) == "watching"
    assert value(hass, HEARD) == heard
    assert hass.states.get(ALERT).attributes["detail"] == "By the door"
    address = hass.states.get(PICTURE).attributes["entity_picture"]
    async with browser(config) as client, client.get(address) as reply:
        assert await reply.read() == JPEG


async def test_a_deleted_picture_does_no_harm(
    start: Start, config: Path, phones: Phones
) -> None:
    hass = await start()
    entry, _ = await add_camera(hass)
    async with browser(config) as client:
        await send(client, entry, "snapshot", JPEG)
    for file in (config / "media" / "camsec").iterdir():
        file.unlink()
    hass = await start()
    assert value(hass, STATE) == "off"
    assert value(hass, PICTURE) == "unknown"


async def test_removing_the_camera_removes_everything(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(STATE) is None
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
