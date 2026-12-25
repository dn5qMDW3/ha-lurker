"""Pictures, kept for 30 days in Home Assistant's media folder."""

from contextlib import suppress
from datetime import datetime, timedelta
import os
from pathlib import Path
import re

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .message import Message

KEEP = timedelta(days=30)
# The name the folder had before this integration, so that all pictures are together.
FOLDER = "camsec"
# With the setup code, somebody could otherwise fill the disk.
ROOM = 2 * 1024**3
# Only these are ever deleted.
OURS = re.compile(r"lurker-[0-9]{8}-[0-9]{6}-[0-9a-f]{8}\.(jpg|part)")


def media(hass: HomeAssistant) -> tuple[str, Path] | None:
    """Return the address and the folder of the pictures."""
    folders = hass.config.media_dirs
    if not folders:
        return None
    name = "local" if "local" in folders else next(iter(folders))
    return f"/media/{name}/{FOLDER}", Path(folders[name], FOLDER)


def save(folder: Path, message: Message, jpeg: bytes) -> Path:
    """Save a picture under a name that the same alert always gets again."""
    folder.mkdir(parents=True, exist_ok=True)
    # The older ones stay: they may be the evidence.
    if sum(known.st_size for _, known in _ours(folder)) + len(jpeg) > ROOM:
        raise OSError("the pictures of 30 days have used up their room")
    at = dt_util.as_local(message.at).strftime("%Y%m%d-%H%M%S")
    file = folder / f"lurker-{at}-{message.id.hex[:8]}.jpg"
    # Renamed when complete, so that nobody sees half a picture.
    part = file.with_suffix(".part")
    part.write_bytes(jpeg)
    part.replace(file)
    return file


def delete_old(folder: Path, now: datetime) -> None:
    """Delete our own pictures after 30 days, by the time they were saved."""
    if not folder.is_dir():
        return
    oldest = (now - KEEP).timestamp()
    for file, known in _ours(folder):
        if known.st_mtime < oldest:
            file.unlink(missing_ok=True)


def _ours(folder: Path) -> list[tuple[Path, os.stat_result]]:
    found = []
    with os.scandir(folder) as files:
        for file in files:
            if OURS.fullmatch(file.name) and file.is_file(follow_symlinks=False):
                # Another camera may just have deleted it.
                with suppress(FileNotFoundError):
                    found.append((Path(file), file.stat()))
    return found
