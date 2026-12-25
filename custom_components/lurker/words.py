"""What the phone says and how loud it is."""

from datetime import datetime
import re
from typing import Any

from .message import Message

# Heard even when the phone is on silent.
LOUD = {"name": "default", "critical": 1, "volume": 1.0}
MUTE = "none"
# The Home Assistant app obeys these instead of showing them.
COMMANDS = re.compile(r"TTS|\w*_\w*")

TITLES = {
    "person": "🚨 Someone is in the apartment",
    "lid": "💻 The laptop is going to sleep",
    "problem": "⚠️ Lurker has a problem",
    "test": "🔐 Arming Lurker",
    "check": "🔔 Lurker test alert",
    "power": "🔌 Laptop unplugged",
    "recovered": "Lurker is working again",
    "watching": "👁️ Lurker is now watching",
    "seen": "📝 What the camera saw",
}
CRITICAL = {"person", "lid", "problem", "test", "check"}


def notification(
    message: Message, picture: str | None, now: datetime, camera: str | None
) -> dict[str, Any] | None:
    """Return what to send to the phones, or None when there is nothing to say."""
    if (title := TITLES.get(message.event)) is None:
        return None
    if message.quiet:
        title, sound = "ℹ️ Lurker notice", MUTE
    elif message.event in CRITICAL:
        sound = LOUD
    else:
        # What the camera saw follows an alert within seconds.
        sound = MUTE if message.event == "seen" else "default"

    if message.detail:
        text = message.detail
        if COMMANDS.fullmatch(text):
            text += "."
    elif message.event == "test":
        text = "This is a test alert."
    elif picture:
        text = "Open this alert to see the picture."
    else:
        text = "No picture could be sent."
    minutes = round((now - message.at).total_seconds() / 60)
    if minutes > 1:
        text += f" ({minutes} minutes ago)"

    data = _data(sound, camera)
    if picture:
        data["image"] = picture
    return {"title": title, "message": text, "data": data}


def went_silent(entry_id: str, camera: str | None) -> dict[str, Any]:
    """Return the alarm for a camera that no longer checks in."""
    return {
        "title": "🚨 Lurker went silent",
        "message": "The laptop stopped checking in while armed. "
        "It may be shut, stolen or offline.",
        # With a tag, a second one replaces the first.
        "data": _data(LOUD, camera) | {"tag": f"lurker-silent-{entry_id}"},
    }


def _data(sound: str | dict[str, Any], camera: str | None) -> dict[str, Any]:
    data: dict[str, Any] = {"group": "lurker", "push": {"sound": sound}}
    if camera:
        data["subtitle"] = camera
    return data
