"""The alarm for a camera that no longer checks in."""

import asyncio
from pathlib import Path

from conftest import TAKEN, Phones, Start, add_camera, browser, send
import pytest

from custom_components.lurker import const
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

SILENT = "🚨 Lurker went silent"


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shorten 150 seconds to one, and 30 to a fraction."""
    monkeypatch.setattr(const, "SILENCE", 1.0)
    monkeypatch.setattr(const, "SAY_AGAIN", 0.3)


def alarms(phones: Phones) -> int:
    """How often the first phone was told."""
    return [
        data["title"] for name, data in phones.sent if name == "mobile_app_one"
    ].count(SILENT)


def test_the_real_times() -> None:
    """Patched only inside the tests, so read them from the file."""
    text = Path(const.__file__).read_text()
    assert "SILENCE = 150" in text
    assert "SAY_AGAIN = 30" in text


async def test_silence_raises_one_loud_alarm(client, entry, phones) -> None:
    await send(client, entry, "heartbeat")
    await asyncio.sleep(0.7)
    assert alarms(phones) == 0
    await asyncio.sleep(1.8)
    assert alarms(phones) == 1
    assert phones.sent[0][1]["data"]["push"]["sound"]["critical"] == 1


async def test_heartbeats_keep_it_quiet(client, entry, phones) -> None:
    for _ in range(5):
        await send(client, entry, "heartbeat")
        await asyncio.sleep(0.5)
    assert alarms(phones) == 0


async def test_disarming_ends_it(client, entry, phones) -> None:
    await send(client, entry, "heartbeat")
    assert await send(client, entry, "disarm") == TAKEN
    await asyncio.sleep(1.5)
    assert alarms(phones) == 0


async def test_only_a_heartbeat_arms(client, entry, phones) -> None:
    """An alert may arrive late, after disarming."""
    await send(client, entry, "heartbeat")
    await send(client, entry, "disarm")
    for event in ("person", "watching", "snapshot", "problem"):
        await send(client, entry, event)
    await asyncio.sleep(1.5)
    assert alarms(phones) == 0


async def test_an_alert_is_no_heartbeat(client, entry, phones) -> None:
    """Old alerts can still arrive while the camera itself is gone."""
    await send(client, entry, "heartbeat")
    await asyncio.sleep(0.7)
    await send(client, entry, "problem")
    await asyncio.sleep(0.7)
    assert alarms(phones) == 1


async def test_a_heartbeat_after_the_alarm_arms_again(client, entry, phones) -> None:
    await send(client, entry, "heartbeat")
    await asyncio.sleep(1.4)
    await send(client, entry, "heartbeat")
    await asyncio.sleep(1.4)
    assert alarms(phones) == 2


async def test_the_alarm_is_repeated_until_a_phone_takes_it(
    client, entry, phones
) -> None:
    phones.broken = {"mobile_app_one", "mobile_app_two"}
    await send(client, entry, "heartbeat")
    await asyncio.sleep(1.5)
    phones.broken = set()
    await asyncio.sleep(1)
    assert alarms(phones) == 1


async def test_a_heartbeat_ends_the_repeating(client, entry, phones) -> None:
    phones.broken = {"mobile_app_one", "mobile_app_two"}
    await send(client, entry, "heartbeat")
    await asyncio.sleep(1.2)
    await send(client, entry, "disarm")
    phones.broken = set()
    await asyncio.sleep(1)
    assert alarms(phones) == 0


async def test_disarming_while_the_alarm_is_on_its_way_counts(
    client, entry, phones, start: Start
) -> None:
    """The next start must not think that the camera is still armed."""
    go = asyncio.Event()
    phones.wait = go.wait
    await send(client, entry, "heartbeat")
    await asyncio.sleep(1.2)
    await send(client, entry, "disarm")
    go.set()
    await asyncio.sleep(0.2)
    sent = alarms(phones)
    await start()
    await asyncio.sleep(1.5)
    assert alarms(phones) == sent


async def test_removing_the_camera_ends_it(
    hass: HomeAssistant, client, entry: ConfigEntry, phones, config: Path
) -> None:
    await send(client, entry, "heartbeat")
    await hass.config_entries.async_remove(entry.entry_id)
    await asyncio.sleep(1.5)
    assert alarms(phones) == 0
    assert list((config / ".storage").glob("lurker*")) == []


async def armed(start: Start, config: Path) -> ConfigEntry:
    hass = await start()
    entry, _ = await add_camera(hass)
    async with browser(config) as client:
        await send(client, entry, "heartbeat")
    return entry


async def test_a_restart_while_armed_still_raises_it(
    start: Start, config: Path, phones: Phones
) -> None:
    await armed(start, config)
    await start()
    await asyncio.sleep(0.5)
    assert alarms(phones) == 0, "it gets the full time to be heard again"
    await asyncio.sleep(1)
    assert alarms(phones) == 1


async def test_a_restart_does_not_repeat_the_alarm(
    start: Start, config: Path, phones: Phones
) -> None:
    await armed(start, config)
    await asyncio.sleep(1.5)
    await start()
    await asyncio.sleep(1.5)
    assert alarms(phones) == 1


async def test_a_restart_while_disarmed_stays_quiet(
    start: Start, config: Path, phones: Phones
) -> None:
    entry = await armed(start, config)
    async with browser(config) as client:
        await send(client, entry, "disarm")
    await start()
    await asyncio.sleep(1.5)
    assert alarms(phones) == 0


async def test_a_phone_that_appears_late_still_gets_it(
    start: Start, config: Path, phones: Phones
) -> None:
    await armed(start, config)
    hass = await start(())
    await asyncio.sleep(1.3)
    phones.add(hass, "mobile_app_one")
    await asyncio.sleep(0.7)
    assert alarms(phones) == 1


async def test_changing_the_settings_while_armed_keeps_it(
    hass: HomeAssistant, client, entry: ConfigEntry, phones
) -> None:
    await send(client, entry, "heartbeat")
    await hass.config_entries.async_reload(entry.entry_id)
    await asyncio.sleep(1.5)
    assert alarms(phones) == 1
