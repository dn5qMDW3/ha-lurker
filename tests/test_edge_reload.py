"""Requests that are under way while the camera is changed, renamed or removed."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import aiohttp
from conftest import JPEG, TAKEN, Phones, Start, send
from edge import END, alarms, message, part, slow
import pytest

from custom_components.lurker import const
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant

type Client = aiohttp.ClientSession


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shorten 150 seconds to one, and 30 to a fraction."""
    monkeypatch.setattr(const, "SILENCE", 1.0)
    monkeypatch.setattr(const, "SAY_AGAIN", 0.3)


async def test_a_heartbeat_during_a_reload_raises_no_false_alarm(
    hass: HomeAssistant,
    client: Client,
    entry: ConfigEntry,
    phones: Phones,
    config: Path,
) -> None:
    """The Mac checks in all the time, so nobody may be told that it is silent."""
    await send(client, entry, "heartbeat")
    async with slow(config, entry.data["webhook_id"]) as request:
        await hass.config_entries.async_reload(entry.entry_id)
        await request.send(part("event", message("heartbeat")) + END)
        await request.answer()
    for _ in range(8):
        assert await send(client, entry, "heartbeat") == TAKEN
        await asyncio.sleep(0.25)
    assert alarms(phones) == 0


async def test_a_confirmed_disarm_during_a_reload_counts(
    hass: HomeAssistant,
    client: Client,
    entry: ConfigEntry,
    phones: Phones,
    config: Path,
) -> None:
    """Lurker sends it again only when it was not confirmed."""
    await send(client, entry, "heartbeat")
    async with slow(config, entry.data["webhook_id"]) as request:
        await hass.config_entries.async_reload(entry.entry_id)
        await request.send(part("event", message("disarm")) + END)
        if await request.answer() != TAKEN:
            await send(client, entry, "disarm")
    await asyncio.sleep(1.5)
    assert alarms(phones) == 0


async def test_a_heartbeat_during_the_removal_leaves_nothing_behind(
    hass: HomeAssistant, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    async with slow(config, entry.data["webhook_id"]) as request:
        await hass.config_entries.async_remove(entry.entry_id)
        await request.send(part("event", message("heartbeat")) + END)
        await request.answer()
    await asyncio.sleep(1.5)
    assert (alarms(phones), list((config / ".storage").glob("lurker*"))) == (0, [])


async def test_a_request_that_waits_does_not_outlive_its_code(
    hass: HomeAssistant, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    """A new code makes the old one useless at once."""
    async with slow(config, entry.data["webhook_id"]) as request:
        menu = await hass.config_entries.flow.async_init(
            "lurker", context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
        for answer in ({"next_step_id": "new_code"}, {}):
            await hass.config_entries.flow.async_configure(menu["flow_id"], answer)
        await hass.async_block_till_done()
        await request.send(part("event", message("person")) + END)
        answer = await request.answer()
    assert phones.sent == []
    assert answer != TAKEN


async def test_a_picture_during_a_reload_does_not_undo_the_disarming(
    *,
    hass: HomeAssistant,
    client: Client,
    entry: ConfigEntry,
    phones: Phones,
    config: Path,
    start: Start,
) -> None:
    """After the next start, a camera that is off must not go silent."""
    await send(client, entry, "heartbeat")
    async with slow(config, entry.data["webhook_id"]) as request:
        await hass.config_entries.async_reload(entry.entry_id)
        assert await send(client, entry, "disarm") == TAKEN
        await request.send(
            part("event", message("snapshot")) + part("picture", JPEG) + END
        )
        await request.answer()
    await start()
    await asyncio.sleep(1.5)
    assert alarms(phones) == 0


async def test_a_restart_during_the_repeating_still_raises_one_alarm(
    client: Client, entry: ConfigEntry, phones: Phones, start: Start
) -> None:
    phones.broken = {"mobile_app_one", "mobile_app_two"}
    await send(client, entry, "heartbeat")
    await asyncio.sleep(1.2)
    # Mended only when the old Home Assistant is gone.
    hass = await start(())
    phones.broken = set()
    for name in ("one", "two"):
        phones.add(hass, f"mobile_app_{name}")
    await asyncio.sleep(2)
    assert alarms(phones) == 1


async def test_last_heard_is_exact_when_silent_after_a_restart(
    client: Client, entry: ConfigEntry, start: Start
) -> None:
    """After a theft this is what the owner looks at."""
    for _ in range(5):
        await send(client, entry, "heartbeat")
        last = datetime.now(UTC)
        await asyncio.sleep(0.7)
    hass = await start()
    await asyncio.sleep(1.5)
    assert hass.states.get("sensor.flat_state").state == "silent"
    shown = datetime.fromisoformat(hass.states.get("sensor.flat_last_heard").state)
    # The state has whole seconds.
    assert abs((last - shown).total_seconds()) < 1.1


async def _fail_once(
    hass: HomeAssistant, entry: ConfigEntry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Load it again in the middle of an update."""
    with monkeypatch.context() as broken:

        async def fail(*_: object) -> None:
            raise ImportError("half an update")

        broken.setattr(hass.config_entries, "async_forward_entry_setups", fail)
        await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR


async def test_a_failed_start_leaves_no_second_watcher(
    hass: HomeAssistant,
    client: Client,
    entry: ConfigEntry,
    phones: Phones,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await send(client, entry, "heartbeat")
    await _fail_once(hass, entry, monkeypatch)
    await hass.config_entries.async_reload(entry.entry_id)
    for _ in range(8):
        assert await send(client, entry, "heartbeat") == TAKEN
        await asyncio.sleep(0.25)
    assert alarms(phones) == 0


async def test_removing_after_a_failed_start_leaves_nothing_behind(
    *,
    hass: HomeAssistant,
    client: Client,
    entry: ConfigEntry,
    phones: Phones,
    monkeypatch: pytest.MonkeyPatch,
    config: Path,
) -> None:
    await send(client, entry, "heartbeat")
    await _fail_once(hass, entry, monkeypatch)
    await hass.config_entries.async_remove(entry.entry_id)
    await asyncio.sleep(1.5)
    assert (alarms(phones), list((config / ".storage").glob("lurker*"))) == (0, [])
