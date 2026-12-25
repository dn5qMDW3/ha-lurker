"""What somebody with a stolen code can send."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
import gzip
import logging
import os
from pathlib import Path
import random
import re
from types import SimpleNamespace
from uuid import uuid4

import aiohttp
from conftest import JPEG, NOT_TAKEN, TAKEN, Phones, post, send
from edge import END, message, part, slow
import pytest

from custom_components.lurker import inbox, pictures
from homeassistant.components.webhook import async_handle_webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.util.aiohttp import MockRequest

type Client = aiohttp.ClientSession

MIB = 1024 * 1024
LARGE = JPEG + bytes(MIB)
REFUSED = (400, {"lurker": 1, "taken": False})
TOO_LARGE = (413, {"lurker": 1, "taken": False})
EXACTLY = re.compile(r"lurker-[0-9]{8}-[0-9]{6}-[0-9a-f]{8}\.jpg")


def form(data: bytes) -> aiohttp.payload.Payload:
    return aiohttp.payload.BytesPayload(
        data, content_type="multipart/form-data; boundary=x"
    )


def endless(pieces: AsyncIterator[bytes]) -> aiohttp.payload.Payload:
    return aiohttp.payload.AsyncIterablePayload(
        pieces, content_type="multipart/form-data; boundary=x"
    )


async def test_too_much_before_the_first_part_is_refused(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    async def body() -> AsyncIterator[bytes]:
        for _ in range(12 * 16):
            yield (b"y" * 1022 + b"\r\n") * 64
        yield part("event", message()) + END

    assert await post(client, entry, endless(body())) == TOO_LARGE
    assert phones.sent == []


async def test_too_many_empty_parts_are_refused(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    """Their names are kept in memory, so they are not for free."""

    async def body() -> AsyncIterator[bytes]:
        for number in range(12 * 1024 // 4):
            yield part(f"{number}" + "y" * 4000, b"")
        yield part("event", message()) + END

    assert await post(client, entry, endless(body())) == TOO_LARGE
    assert phones.sent == []


async def test_a_packed_giant_is_refused(
    entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    code = entry.data["webhook_id"]
    async with slow(config, code, "Content-Encoding: gzip\r\n") as request:
        giant = part("event", message()) + part("picture", JPEG + bytes(50 * MIB))
        await request.send(gzip.compress(giant + END))
        assert await request.answer() == TOO_LARGE
    assert phones.sent == []


async def test_what_is_small_only_when_packed_waits_for_its_turn(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    """Otherwise any number of them would unpack to 10 MB each."""
    body = part("event", message()) + part("picture", JPEG + bytes(5 * MIB)) + END
    url = f"/api/webhook/{entry.data['webhook_id']}"
    kind = {
        "Content-Type": "multipart/form-data; boundary=x",
        "Content-Encoding": "gzip",
    }
    async with client.post(url, data=gzip.compress(body), headers=kind) as reply:
        assert (reply.status, await reply.json()) == TOO_LARGE
    assert phones.sent == []


async def test_the_largest_picture_arrives_whole(
    client: Client, entry: ConfigEntry, config: Path
) -> None:
    picture = JPEG + random.Random(1).randbytes(10 * MIB - 2000)  # noqa: S311
    assert await send(client, entry, picture=picture) == TAKEN
    [file] = (config / "media" / "camsec").iterdir()
    assert file.read_bytes() == picture


async def test_a_picture_that_looks_like_a_form_arrives_whole(
    client: Client, entry: ConfigEntry, config: Path
) -> None:
    chance = random.Random(2)  # noqa: S311
    pieces = [b"\r\n--", b"\r\n--x", b"--x--", b"\r\n", b"\r", b"\n", b"-", b"abc"]
    data = b"".join(chance.choice(pieces) for _ in range(40_000))
    # The boundary at the start of a line is the only thing that ends a part.
    picture = JPEG + data.replace(b"\r\n--x", b"\r\n-x")
    body = part("event", message()) + part("picture", picture) + END
    assert await post(client, entry, form(body)) == TAKEN
    [file] = (config / "media" / "camsec").iterdir()
    assert file.read_bytes() == picture


async def test_a_strange_character_set_is_unreadable(
    client: Client, entry: ConfigEntry
) -> None:
    body = part("_charset_", b"y" * 40) + part("event", message()) + END
    assert await post(client, entry, form(body)) == REFUSED


@pytest.mark.parametrize("version", [True, "1"])
async def test_only_version_1_is_read(
    client: Client, entry: ConfigEntry, version: object
) -> None:
    assert await send(client, entry, version=version) == REFUSED


async def test_garbage_is_refused_and_the_next_alert_arrives(
    client: Client,
    entry: ConfigEntry,
    phones: Phones,
    config: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    chance = random.Random(3)  # noqa: S311
    good = part("event", message("snapshot")) + part("picture", JPEG) + END
    spice = [b"\r\n", b"--x", b'"', b"\x00", b"\xff", b":", b"{", b"Content-Type: "]
    for _ in range(400):
        bad = bytearray(good)
        for _ in range(chance.randint(1, 6)):
            at = chance.randrange(len(bad))
            bad[at : at + chance.randint(0, 12)] = chance.choice(spice)
        status, answer = await post(client, entry, form(bytes(bad)))
        assert status in {200, 400}, bytes(bad)
        assert answer == {"lurker": 1, "taken": status == 200}
    phones.sent.clear()
    assert await send(client, entry, picture=JPEG) == TAKEN
    assert len(phones.sent) == 2
    for file in (config / "media" / "camsec").iterdir():
        assert EXACTLY.fullmatch(file.name)
    assert entry.data["webhook_id"] not in caplog.text


@pytest.mark.parametrize(
    "detail",
    [
        # 4000 bytes, but only 990 characters.
        "👩👧👦" * 330,
        # Halves of characters, in the wrong order.
        (chr(0xDEA8) + chr(0xD83D)) * 600,
    ],
)
async def test_an_odd_text_arrives(
    client: Client, entry: ConfigEntry, phones: Phones, detail: str
) -> None:
    assert await send(client, entry, detail=detail) == TAKEN
    text = phones.sent[0][1]["message"]
    text.encode()
    if not any(0xD800 <= ord(letter) < 0xE000 for letter in detail):
        assert text == detail
    assert await send(client, entry) == TAKEN


@pytest.mark.parametrize(
    "at",
    [
        "0001-01-01T00:00:00+23:59",
        "0999-12-31T00:00:00Z",
        "9999-12-31T23:59:59-23:59",
    ],
)
async def test_an_impossible_time_does_not_stop_the_alert(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path, at: str
) -> None:
    assert await send(client, entry, picture=JPEG, at=at) == TAKEN
    assert len(phones.sent) == 2
    folder = config / "media" / "camsec"
    for file in folder.iterdir() if folder.exists() else ():
        assert EXACTLY.fullmatch(file.name), "it would never be deleted"


async def test_the_code_is_never_logged(
    *,
    hass: HomeAssistant,
    client: Client,
    entry: ConfigEntry,
    phones: Phones,
    config: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Home Assistant logs warnings unless told otherwise.
    caplog.set_level(logging.WARNING)
    caplog.set_level(logging.DEBUG, "custom_components.lurker")
    code = entry.data["webhook_id"]
    path = f"/api/webhook/{code}"
    menu = await hass.config_entries.flow.async_init(
        "lurker", context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    shown = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "show_code"}
    )
    phones.broken = {"mobile_app_one", "mobile_app_two"}
    for method in ("GET", "HEAD", "PUT", "POST"):
        await (await client.request(method, path)).read()
    await send(client, entry, picture=b"no picture")
    async with slow(config, code) as request:
        await request.send(b"--x\r\n")
    # What Home Assistant's own interface can send.
    odd = MockRequest(b"", "test", method="POST", headers={})
    assert (await async_handle_webhook(hass, code, odd)).status in {400, 500}
    with monkeypatch.context() as patch:
        patch.setattr(entry.runtime_data, "take", None)
        assert (await send(client, entry))[0] == 500
    await hass.config_entries.async_reload(entry.entry_id)
    await asyncio.sleep(0.1)
    assert "lurker" in caplog.text
    assert code not in caplog.text
    assert shown["description_placeholders"]["code"] not in caplog.text


async def test_a_flood_does_not_disturb_the_next_alert(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    answers = await asyncio.gather(
        *(send(client, entry, picture=JPEG) for _ in range(600))
    )
    assert answers == [TAKEN] * 600
    phones.sent.clear()
    name = str(uuid4())
    for _ in range(3):
        assert await send(client, entry, id=name) == TAKEN
    assert len(phones.sent) == 2


async def test_pictures_cannot_fill_the_disk(
    client: Client,
    entry: ConfigEntry,
    phones: Phones,
    config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Older ones stay: they may be the evidence. The alert itself still arrives."""
    monkeypatch.setattr(pictures, "ROOM", 3 * len(JPEG))
    for _ in range(6):
        assert await send(client, entry, picture=JPEG) == TAKEN
    assert len(list((config / "media" / "camsec").iterdir())) == 3
    assert len(phones.sent) == 12
    assert "image" in phones.sent[0][1]["data"]
    assert "image" not in phones.sent[-1][1]["data"]


async def test_a_picture_without_a_known_event_is_not_kept(
    client: Client, entry: ConfigEntry, config: Path
) -> None:
    assert await send(client, entry, "nonsense", JPEG) == TAKEN
    assert not list((config / "media").rglob("*.jpg"))
    assert await send(client, entry, "snapshot", JPEG) == TAKEN
    assert len(list((config / "media").rglob("*.jpg"))) == 1


@asynccontextmanager
async def _stalled(config: Path, code: str) -> AsyncIterator[None]:
    """As many uploads that never end as are read at once, and some more."""
    async with AsyncExitStack() as uploads:
        for _ in range(inbox.AT_ONCE + 2):
            upload = await uploads.enter_async_context(slow(config, code))
            await upload.send(b"--x")
        yield


async def test_stalled_uploads_do_not_hold_up_an_alert(
    client: Client, entry: ConfigEntry, config: Path
) -> None:
    """Lurker sends it without the picture when the picture is refused."""
    async with _stalled(config, entry.data["webhook_id"]), asyncio.timeout(2):
        assert await send(client, entry, picture=LARGE) == NOT_TAKEN
        assert await send(client, entry) == TAKEN


async def test_stalled_uploads_are_given_up(
    client: Client, entry: ConfigEntry, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inbox, "PATIENCE", 2)
    async with _stalled(config, entry.data["webhook_id"]):
        await asyncio.sleep(3)
        assert await send(client, entry, picture=LARGE) == TAKEN


async def test_a_picture_that_vanishes_meanwhile_costs_no_other(
    client: Client, entry: ConfigEntry, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two cameras share the folder, and one may be cleaning up."""
    assert await send(client, entry, picture=JPEG) == TAKEN
    listed = os.scandir

    @contextmanager
    def vanishing(folder: Path) -> Iterator[list[os.DirEntry[str]]]:
        with listed(folder) as files:
            found = list(files)
        for one in found:
            Path(one).unlink()
        yield found

    monkeypatch.setattr(pictures, "os", SimpleNamespace(scandir=vanishing))
    assert await send(client, entry, picture=JPEG) == TAKEN
    assert len(list((config / "media" / "camsec").iterdir())) == 1
