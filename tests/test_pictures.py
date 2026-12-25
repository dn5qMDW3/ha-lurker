"""Pictures are kept for 30 days. Everything else in the folder is not ours."""

import asyncio
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
from uuid import UUID

from conftest import JPEG, Start, add_camera
import pytest

from custom_components.lurker.message import Message
from custom_components.lurker.pictures import delete_old, save

NOW = datetime(2026, 12, 25, 13, 45, tzinfo=UTC)
NAME = "lurker-20261125-120000-3f2504e0.jpg"


def put(folder: Path, name: str, days: float) -> Path:
    file = folder / name
    file.write_bytes(JPEG)
    then = (NOW - timedelta(days=days)).timestamp()
    os.utime(file, (then, then))
    return file


def test_a_picture_is_named_after_its_alert(tmp_path: Path) -> None:
    name = UUID("3f2504e0-4f89-41d3-9a0c-0305e82c3301")
    file = save(tmp_path / "new", Message("person", name, NOW, "", "", False), JPEG)
    assert file.name.startswith("lurker-20261225-")
    assert file.name.endswith("-3f2504e0.jpg")
    assert [file] == list(file.parent.iterdir()), "nothing half-written is left"


@pytest.mark.parametrize(("days", "stays"), [(29.9, True), (30.1, False)])
def test_pictures_go_after_30_days(tmp_path: Path, days: float, stays: bool) -> None:
    file = put(tmp_path, NAME, days)
    delete_old(tmp_path, NOW)
    assert file.exists() is stays


@pytest.mark.parametrize(
    "name",
    [
        "20251125-120000-123.jpg",
        "holiday.jpg",
        "lurker-holiday.jpg",
        "lurker-20261125-120000-3f2504e0.jpg.jpg",
        "Lurker-20261125-120000-3f2504e0.jpg",
    ],
)
def test_other_files_stay(tmp_path: Path, name: str) -> None:
    file = put(tmp_path, name, 400)
    delete_old(tmp_path, NOW)
    assert file.exists()


def test_other_folders_stay(tmp_path: Path) -> None:
    (tmp_path / NAME).mkdir()
    (tmp_path / "sub").mkdir()
    file = put(tmp_path / "sub", NAME, 400)
    delete_old(tmp_path, NOW)
    assert file.exists()
    assert (tmp_path / NAME).exists()


def test_without_a_folder_nothing_happens(tmp_path: Path) -> None:
    delete_old(tmp_path / "missing", NOW)


async def test_old_pictures_go_when_home_assistant_starts(
    start: Start, config: Path
) -> None:
    folder = config / "media" / "camsec"
    folder.mkdir()
    old, foreign = put(folder, NAME, 400), put(folder, "20251125-120000-123.jpg", 400)
    hass = await start()
    await add_camera(hass)
    # In the background, because the folder may be slow.
    async with asyncio.timeout(10):
        await hass.async_block_till_done(wait_background_tasks=True)
    assert not old.exists()
    assert foreign.exists()
