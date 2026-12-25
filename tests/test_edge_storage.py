"""Folders that are missing, read-only or full of something else."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path

import aiohttp
from conftest import JPEG, TAKEN, Phones, Start, browser, send
from edge import alarms
import pytest

from custom_components.lurker import const
from custom_components.lurker.pictures import delete_old
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant

type Client = aiohttp.ClientSession


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shorten 150 seconds to one."""
    monkeypatch.setattr(const, "SILENCE", 1.0)


@contextmanager
def read_only(folder: Path) -> Iterator[None]:
    folder.chmod(0o500)
    try:
        yield
    finally:
        folder.chmod(0o700)


async def alert_without_a_picture(
    client: Client, entry: ConfigEntry, phones: Phones
) -> None:
    assert await send(client, entry, picture=JPEG, detail="By the door") == TAKEN
    assert len(phones.sent) == 2
    assert phones.sent[0][1]["message"] == "By the door"
    assert "image" not in phones.sent[0][1]["data"]


async def test_a_read_only_media_folder_does_not_stop_the_alert(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    with read_only(config / "media"):
        await alert_without_a_picture(client, entry, phones)


async def test_a_file_in_place_of_the_folder_does_not_stop_the_alert(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path
) -> None:
    (config / "media" / "camsec").write_text("mine")
    await alert_without_a_picture(client, entry, phones)


async def test_a_missing_media_folder_is_made_again(
    client: Client, entry: ConfigEntry, config: Path
) -> None:
    (config / "media").rmdir()
    assert await send(client, entry, picture=JPEG) == TAKEN
    assert len(list((config / "media" / "camsec").iterdir())) == 1


async def test_unreadable_pictures_do_not_stop_the_start(
    hass: HomeAssistant, client: Client, entry: ConfigEntry, config: Path
) -> None:
    folder = config / "media" / "camsec"
    folder.mkdir()
    folder.chmod(0)
    try:
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.LOADED
        assert await send(client, entry, picture=JPEG) == TAKEN
    finally:
        folder.chmod(0o700)


async def test_armed_is_remembered_once_the_storage_works_again(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path, start: Start
) -> None:
    """The disk was full for a moment, just when Lurker was armed."""
    with read_only(config / ".storage"):
        await send(client, entry, "heartbeat")
    for _ in range(3):
        assert await send(client, entry, "heartbeat") == TAKEN
    await start()
    await asyncio.sleep(1.5)
    assert alarms(phones) == 1


async def test_broken_storage_does_not_stop_the_next_alert(
    client: Client, entry: ConfigEntry, phones: Phones, config: Path, start: Start
) -> None:
    """The power went while it was written."""
    await send(client, entry, "heartbeat")
    [file] = (config / ".storage").glob("lurker.*")
    file.write_text("")
    await start()
    async with browser(config) as again:
        assert await send(again, entry) == TAKEN
    assert len(phones.sent) == 2


@pytest.mark.parametrize(
    "name",
    [
        "lurker-٢٠٢٦١١٢٥-١٢٠٠٠٠-3f2504e0.jpg",
        "lurker-20261125-120000-3f2504e0.jpg\n",
        "lurker-20261125-120000-3F2504E0.jpg",
        "lurker-20261125-120000-3f2504e0.jpeg",
    ],
)
def test_almost_our_name_is_not_ours(tmp_path: Path, name: str) -> None:
    file = tmp_path / name
    file.write_bytes(JPEG)
    os.utime(file, (0, 0))
    delete_old(tmp_path, datetime.now(UTC))
    assert file.exists()


def test_a_link_with_our_name_stays_and_so_does_its_target(tmp_path: Path) -> None:
    target = tmp_path / "holiday.jpg"
    target.write_bytes(JPEG)
    os.utime(target, (0, 0))
    link = tmp_path / "lurker-20261125-120000-3f2504e0.jpg"
    link.symlink_to(target)
    delete_old(tmp_path, datetime.now(UTC) + timedelta(days=400))
    assert target.exists()
    assert link.is_symlink()
