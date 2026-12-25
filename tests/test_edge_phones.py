"""Phones that are slow, broken or real, and messages that overtake each other."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import aiohttp
from conftest import NOT_TAKEN, TAKEN, Phones, add_camera, send
from edge import alarms
import pytest

from custom_components.lurker import const
from homeassistant.components.mobile_app import notify
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

type Client = aiohttp.ClientSession

BOTH = {"mobile_app_one", "mobile_app_two"}


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shorten 150 seconds to one, and 30 to a fraction."""
    monkeypatch.setattr(const, "SILENCE", 1.0)
    monkeypatch.setattr(const, "SAY_AGAIN", 0.3)


async def test_the_first_retry_after_hanging_up_tries_the_phones_again(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    """Lurker gives up after 10 seconds, as long as a phone may take."""
    go = asyncio.Event()
    phones.wait, phones.broken = go.wait, set(BOTH)
    name = str(uuid4())
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.5):
            await send(client, entry, id=name)
    await asyncio.sleep(0.2)
    go.set()
    await asyncio.sleep(0.2)
    phones.broken = set()
    assert await send(client, entry, id=name) == TAKEN
    assert len(phones.sent) == 2


async def test_hanging_up_does_not_lose_the_alert(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    go = asyncio.Event()
    phones.wait = go.wait
    name = str(uuid4())
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.5):
            await send(client, entry, id=name)
    await asyncio.sleep(0.2)
    go.set()
    await asyncio.sleep(0.2)
    assert len(phones.sent) == 2
    assert await send(client, entry, id=name) == TAKEN
    assert len(phones.sent) == 2


async def test_a_heartbeat_overtaken_by_the_disarming_does_not_arm(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    """It was sent before, and only the network was slower."""
    now = datetime.now(UTC)
    await send(client, entry, "heartbeat", at=(now - timedelta(seconds=60)).isoformat())
    await send(client, entry, "disarm", at=now.isoformat())
    await send(client, entry, "heartbeat", at=(now - timedelta(seconds=30)).isoformat())
    await asyncio.sleep(1.5)
    assert alarms(phones) == 0


async def test_a_heartbeat_during_a_failing_alarm_ends_it(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    go = asyncio.Event()
    phones.wait, phones.broken = go.wait, set(BOTH)
    await send(client, entry, "heartbeat")
    await asyncio.sleep(1.2)
    await send(client, entry, "heartbeat")
    phones.wait = None
    go.set()
    await asyncio.sleep(0.1)
    phones.broken = set()
    # Longer than until the alarm would be tried again.
    await asyncio.sleep(0.6)
    for _ in range(3):
        await send(client, entry, "heartbeat")
        await asyncio.sleep(0.25)
    assert alarms(phones) == 0


async def test_an_alert_gets_through_while_the_alarm_hangs(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    go = asyncio.Event()
    phones.wait = go.wait
    await send(client, entry, "heartbeat")
    await asyncio.sleep(1.2)
    phones.wait = None
    async with asyncio.timeout(5):
        assert await send(client, entry) == TAKEN
    go.set()


async def test_cameras_go_silent_on_their_own(
    hass: HomeAssistant, client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    other, _ = await add_camera(hass, "Office")
    await send(client, entry, "heartbeat")
    await send(client, other, "heartbeat")
    await send(client, other, "disarm")
    await asyncio.sleep(1.5)
    assert alarms(phones) == 1
    assert {data["data"]["subtitle"] for _, data in phones.sent} == {"Flat"}


async def real_phone(
    hass: HomeAssistant,
    session: aiohttp.ClientSession,
    monkeypatch: pytest.MonkeyPatch,
    app_data: dict[str, object],
) -> str:
    """Sign in with the Home Assistant app. Returns the phone's own secret."""
    # Home Assistant's own session needs a network, and the container has none.
    monkeypatch.setattr(notify, "async_get_clientsession", lambda _: session)
    secret = "f" * 64
    user = await hass.auth.async_create_user("Owner")
    await hass.config_entries.flow.async_init(
        "mobile_app",
        context={"source": "registration"},
        data={
            "app_data": app_data,
            "app_id": "io.robbie.HomeAssistant",
            "app_name": "Home Assistant",
            "app_version": "2026.12",
            "device_id": "real",
            "device_name": "real",
            "manufacturer": "Apple",
            "model": "iPhone",
            "os_name": "iOS",
            "os_version": "27.0",
            "supports_encryption": False,
            "user_id": user.id,
            "webhook_id": secret,
        },
    )
    await hass.async_block_till_done()
    [phone] = hass.config_entries.async_loaded_entries("mobile_app")
    assert phone.title == "real"
    assert hass.services.has_service("notify", "mobile_app_real")
    return secret


async def test_the_secret_of_a_phone_is_not_logged(
    hass: HomeAssistant,
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Whoever has it can act as that phone in Home Assistant."""
    local = {"push_websocket_channel": True}
    secret = await real_phone(hass, client, monkeypatch, local)
    entry, _ = await add_camera(hass, phones=("real",))
    caplog.clear()
    assert await send(client, entry) == NOT_TAKEN
    assert {record.name for record in caplog.records} == {
        "custom_components.lurker.camera"
    }
    assert secret not in caplog.text
