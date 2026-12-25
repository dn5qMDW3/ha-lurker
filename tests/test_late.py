"""What arrives late, twice, or while something hangs."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
import threading
from uuid import uuid4

import aiohttp
from conftest import TAKEN, Phones, Start, add_camera, browser, send
from edge import alarms
import pytest

from custom_components.lurker import const, pictures
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shorten 150 seconds to one, and 30 to a fraction."""
    monkeypatch.setattr(const, "SILENCE", 1.0)
    monkeypatch.setattr(const, "SAY_AGAIN", 0.3)


def ago(seconds: float) -> str:
    """Return a time in the past."""
    return (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()


async def test_a_clock_that_was_set_back_still_arms(
    client: aiohttp.ClientSession, entry: ConfigEntry, phones: Phones
) -> None:
    """Otherwise nobody would notice that Lurker went silent."""
    await send(client, entry, "disarm", at=ago(0))
    await send(client, entry, "heartbeat", at=ago(3600))
    await asyncio.sleep(1.5)
    assert alarms(phones) == 1


async def test_a_repeated_disarm_does_not_end_the_next_outing(
    client: aiohttp.ClientSession, entry: ConfigEntry, phones: Phones
) -> None:
    """The answer to the first got lost, so Lurker sends it again after arming."""
    old = {"id": str(uuid4()), "at": ago(60)}
    await send(client, entry, "heartbeat", at=ago(90))
    await send(client, entry, "disarm", **old)
    await send(client, entry, "heartbeat")
    await send(client, entry, "disarm", **old)
    await asyncio.sleep(1.5)
    assert alarms(phones) == 1


async def test_a_new_code_that_cannot_be_shown_is_not_made(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    old = entry.data["webhook_id"]
    menu = await hass.config_entries.flow.async_init(
        "lurker", context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "new_code"}
    )
    await hass.config.async_update(external_url=None)
    result = await hass.config_entries.flow.async_configure(menu["flow_id"], {})
    assert result["reason"] == "no_external_url"
    assert entry.data["webhook_id"] == old


async def test_a_hanging_media_folder_does_not_stop_the_alerts(
    start: Start, config: Path, phones: Phones, monkeypatch: pytest.MonkeyPatch
) -> None:
    """For example a network drive that went away before Home Assistant started."""
    go = threading.Event()
    entry, _ = await add_camera(await start())
    monkeypatch.setattr(pictures, "delete_old", lambda *_: go.wait(20))
    starting = asyncio.create_task(start())
    try:
        await asyncio.sleep(8)
        async with browser(config) as client:
            assert await send(client, entry) == TAKEN
    finally:
        go.set()
        await starting


async def test_hanging_up_does_not_forget_that_it_is_armed(
    start: Start, config: Path, phones: Phones, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The disk was slow for longer than Lurker waits, then Home Assistant restarts."""
    entry, _ = await add_camera(await start())
    kept = entry.runtime_data._store
    real = kept._async_write_data

    async def slow(data: dict) -> None:
        await asyncio.sleep(0.6)
        await real(data)

    monkeypatch.setattr(kept, "_async_write_data", slow)
    async with browser(config) as client:
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.3):
                await send(client, entry, "heartbeat")
        await asyncio.sleep(0.6)
        assert await send(client, entry, "heartbeat") == TAKEN
    await start()
    await asyncio.sleep(1.5)
    assert alarms(phones) == 1


async def test_arming_again_right_after_disarming_counts(
    client: aiohttp.ClientSession, entry: ConfigEntry, phones: Phones
) -> None:
    await send(client, entry, "heartbeat", at=ago(30))
    await send(client, entry, "disarm", at=ago(3))
    await send(client, entry, "heartbeat", at=ago(1))
    await asyncio.sleep(1.5)
    assert alarms(phones) == 1


async def test_an_alarm_on_its_way_at_shutdown_is_not_repeated(
    *,
    hass: HomeAssistant,
    client: aiohttp.ClientSession,
    entry: ConfigEntry,
    phones: Phones,
    start: Start,
) -> None:
    go = asyncio.Event()
    phones.wait = go.wait
    await send(client, entry, "heartbeat")
    await asyncio.sleep(1.2)

    async def later(_: Event) -> None:
        await asyncio.sleep(0.3)
        go.set()
        await asyncio.sleep(0.3)

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, later)
    await hass.async_stop(force=True)
    assert alarms(phones) == 1
    await start()
    await asyncio.sleep(1.5)
    assert alarms(phones) == 1


async def test_last_heard_while_off_survives_a_restart(
    client: aiohttp.ClientSession, entry: ConfigEntry, start: Start
) -> None:
    await send(client, entry, "heartbeat")
    await send(client, entry, "disarm")
    await asyncio.sleep(2)
    await send(client, entry, "check")
    last = entry.runtime_data.last_heard
    hass = await start()
    shown = datetime.fromisoformat(hass.states.get("sensor.flat_last_heard").state)
    assert abs((last - shown).total_seconds()) < 1.1


async def test_a_slow_shutdown_raises_no_alarm(
    hass: HomeAssistant,
    client: aiohttp.ClientSession,
    entry: ConfigEntry,
    phones: Phones,
) -> None:
    """Lurker cannot check in any more, but it is not silent."""

    async def slow(_: Event) -> None:
        await asyncio.sleep(2)

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, slow)
    await send(client, entry, "heartbeat")
    await hass.async_stop(force=True)
    assert alarms(phones) == 0
