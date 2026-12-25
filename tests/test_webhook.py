"""Taking alerts, over real HTTP."""

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import aiohttp
from conftest import (
    JPEG,
    NOT_TAKEN,
    TAKEN,
    Phones,
    add_camera,
    post,
    send,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
import pytest

type Client = aiohttp.ClientSession


def saved(config: Path) -> list[Path]:
    return sorted((config / "media" / "camsec").glob("*"))


async def test_an_alert_reaches_every_phone(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    assert await send(client, entry, detail="By the door") == TAKEN
    assert sorted(name for name, _ in phones.sent) == [
        "mobile_app_one",
        "mobile_app_two",
    ]
    assert {data["message"] for _, data in phones.sent} == {"By the door"}


async def test_the_picture_is_saved_and_shown(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    assert await send(client, entry, picture=JPEG) == TAKEN
    [file] = saved(config)
    assert file.read_bytes() == JPEG
    assert phones.sent[0][1]["data"]["image"] == f"/media/local/camsec/{file.name}"


@pytest.mark.parametrize("event", ["heartbeat", "snapshot", "disarm", "something"])
async def test_some_events_are_only_confirmed(
    client: Client, entry: ConfigEntry, phones: Phones, event: str
) -> None:
    assert await send(client, entry, event) == TAKEN
    assert phones.sent == []


async def test_an_extra_picture_is_saved(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    assert await send(client, entry, "snapshot", JPEG) == TAKEN
    assert len(saved(config)) == 1
    assert phones.sent == []


@pytest.mark.parametrize("method", ["GET", "PUT", "HEAD"])
async def test_only_post_is_taken(
    client: Client, entry: ConfigEntry, method: str
) -> None:
    """Lurker asks with GET whether its code is known."""
    path = f"/api/webhook/{entry.data['webhook_id']}"
    async with client.request(method, path) as reply:
        assert reply.status == 405


async def test_an_unknown_code_is_not_confirmed(
    client: Client, entry: ConfigEntry
) -> None:
    assert await send(client, "0" * 64) == (200, None)


async def test_the_code_of_a_removed_camera_is_worthless(
    hass: HomeAssistant, client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    await hass.config_entries.async_remove(entry.entry_id)
    assert await send(client, entry) == (200, None)
    assert phones.sent == []


async def test_a_new_code_ends_the_old_one(
    hass: HomeAssistant, client: Client, entry: ConfigEntry
) -> None:
    old = entry.data["webhook_id"]
    menu = await hass.config_entries.flow.async_init(
        "lurker", context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    for answer in ({"next_step_id": "new_code"}, {}):
        await hass.config_entries.flow.async_configure(menu["flow_id"], answer)
    await hass.async_block_till_done()
    assert await send(client, old) == (200, None)
    assert await send(client, entry) == TAKEN


async def test_unreadable_messages_are_refused(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    refused = (400, {"lurker": 1, "taken": False})
    assert await send(client, entry, version=2) == refused
    assert await post(client, entry, b"hello") == refused
    assert await post(client, entry, {"event": "person"}) == refused
    form = aiohttp.FormData(default_to_multipart=True)
    form.add_field("picture", JPEG, filename="p.jpg")
    assert await post(client, entry, form) == refused
    broken = aiohttp.payload.BytesPayload(
        b"--x\r\nnothing", content_type="multipart/form-data; boundary=x"
    )
    assert await post(client, entry, broken) == refused
    assert phones.sent == []


async def test_too_much_is_refused(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    refused = (413, {"lurker": 1, "taken": False})
    huge = JPEG + bytes(10 * 1024 * 1024)
    assert await send(client, entry, picture=huge) == refused

    async def without_a_length():  # noqa: ANN202
        yield b'--x\r\nContent-Disposition: form-data; name="picture"\r\n\r\n'
        for _ in range(11):
            yield bytes(1024 * 1024)

    endless = aiohttp.payload.AsyncIterablePayload(
        without_a_length(), content_type="multipart/form-data; boundary=x"
    )
    assert await post(client, entry, endless) == refused
    assert phones.sent == []
    assert saved(config) == []


async def test_one_working_phone_is_enough(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    phones.broken = {"mobile_app_one"}
    assert await send(client, entry) == TAKEN
    assert [name for name, _ in phones.sent] == ["mobile_app_two"]


async def test_a_phone_that_is_gone_does_not_stop_the_other(
    hass: HomeAssistant, client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    hass.services.async_remove("notify", "mobile_app_one")
    assert await send(client, entry) == TAKEN
    assert len(phones.sent) == 1


async def test_a_retry_after_a_failure_notifies(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    phones.broken = {"mobile_app_one", "mobile_app_two"}
    name = str(uuid4())
    assert await send(client, entry, id=name) == NOT_TAKEN
    phones.broken = set()
    assert await send(client, entry, id=name) == TAKEN
    assert len(phones.sent) == 2


async def test_a_repeat_notifies_once(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    name = str(uuid4())
    for _ in range(3):
        assert await send(client, entry, id=name) == TAKEN
    assert await send(client, entry, id=name.upper()) == TAKEN
    assert len(phones.sent) == 2


async def test_a_repeat_at_the_same_time_notifies_once(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    """Lurker sends again after 3 seconds, and a slow phone can take 10."""
    go = asyncio.Event()
    phones.wait = go.wait
    name = str(uuid4())
    both = [
        asyncio.create_task(send(client, entry, id=name, picture=JPEG)),
        asyncio.create_task(send(client, entry, id=name)),
    ]
    await asyncio.sleep(0.3)
    go.set()
    assert await asyncio.gather(*both) == [TAKEN, TAKEN]
    assert len(phones.sent) == 2


async def test_an_alert_is_not_lost_when_lurker_hangs_up(
    hass: HomeAssistant, client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    go = asyncio.Event()
    phones.wait = go.wait
    name = str(uuid4())
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.3):
            await send(client, entry, id=name)
    go.set()
    assert await send(client, entry, id=name) == TAKEN
    await hass.async_block_till_done()
    assert len(phones.sent) == 2


async def test_a_late_picture_is_saved_without_a_second_notification(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    name = str(uuid4())
    assert await send(client, entry, id=name) == TAKEN
    assert await send(client, entry, id=name, picture=JPEG) == TAKEN
    assert len(saved(config)) == 1
    assert len(phones.sent) == 2


async def test_the_same_picture_is_saved_once(
    client: Client, entry: ConfigEntry, config: Path
) -> None:
    same = {"id": str(uuid4()), "at": "2026-12-25T13:45:00Z"}
    for _ in range(2):
        await send(client, entry, picture=JPEG, **same)
    assert len(saved(config)) == 1


async def test_an_alert_goes_out_when_the_picture_cannot_be_saved(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    (config / "media" / "camsec").write_text("in the way")
    assert await send(client, entry, picture=JPEG) == TAKEN
    assert phones.sent[0][1]["message"] == "No picture could be sent."
    assert "image" not in phones.sent[0][1]["data"]


async def test_something_else_than_a_jpeg_is_not_saved(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    assert await send(client, entry, picture=b"<script>") == TAKEN
    assert saved(config) == []
    assert len(phones.sent) == 2


async def test_two_cameras_say_which_one_it_is(
    hass: HomeAssistant, client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    second, _ = await add_camera(hass, "Cellar", ("one",))
    await send(client, second)
    await send(client, entry, id=str(uuid4()))
    assert [data["data"]["subtitle"] for _, data in phones.sent] == [
        "Cellar",
        "Flat",
        "Flat",
    ]


async def test_the_log_never_shows_the_code(
    client: Client,
    entry: ConfigEntry,
    phones: Phones,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whoever reads the log could otherwise send false alerts."""
    caplog.clear()
    path = f"/api/webhook/{entry.data['webhook_id']}"
    for method in ("GET", "PUT", "HEAD", "POST"):
        await client.request(method, path)
    phones.broken = {"mobile_app_one", "mobile_app_two"}
    await send(client, entry)

    def broken(*_: object) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr("custom_components.lurker.inbox.parse", broken)
    assert (await send(client, entry))[0] == 500
    records = [
        record for record in caplog.records if record.name != "aiohttp.access"
    ]
    assert records
    text = "".join(caplog.handler.format(record) for record in records)
    assert entry.data["webhook_id"] not in text


async def test_json_answers_have_the_right_type(
    client: Client, entry: ConfigEntry
) -> None:
    async with client.post(f"/api/webhook/{entry.data['webhook_id']}") as reply:
        assert reply.content_type == "application/json"
        assert json.loads(await reply.text())["taken"] is False
