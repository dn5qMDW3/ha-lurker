"""What the phone says. The same as the automations this replaces."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from custom_components.lurker.message import Message
from custom_components.lurker.words import notification, went_silent

NOW = datetime(2026, 12, 25, 13, 45, tzinfo=UTC)
LOUD = {"name": "default", "critical": 1, "volume": 1.0}


def say(
    event: str,
    detail: str = "",
    *,
    quiet: bool = False,
    picture: str | None = None,
    late: float = 0,
    camera: str | None = None,
) -> dict | None:
    at = NOW - timedelta(minutes=late)
    message = Message(event, uuid4(), at, detail, "watching", quiet)
    return notification(message, picture, NOW, camera)


@pytest.mark.parametrize(
    ("event", "title", "sound"),
    [
        ("person", "🚨 Someone is in the apartment", LOUD),
        ("lid", "💻 The laptop is going to sleep", LOUD),
        ("problem", "⚠️ Lurker has a problem", LOUD),
        ("test", "🔐 Arming Lurker", LOUD),
        ("check", "🔔 Lurker test alert", LOUD),
        ("power", "🔌 Laptop unplugged", "default"),
        ("recovered", "Lurker is working again", "default"),
        ("watching", "👁️ Lurker is now watching", "default"),
        ("seen", "📝 What the camera saw", "none"),
    ],
)
def test_title_and_sound(event: str, title: str, sound: object) -> None:
    said = say(event, "Text")
    assert said == {
        "title": title,
        "message": "Text",
        "data": {"group": "lurker", "push": {"sound": sound}},
    }


@pytest.mark.parametrize("event", ["heartbeat", "disarm", "snapshot", "sound"])
def test_some_events_say_nothing(event: str) -> None:
    assert say(event) is None


def test_a_quiet_problem_is_a_notice() -> None:
    said = say("problem", "iCloud", quiet=True)
    assert said["title"] == "ℹ️ Lurker notice"
    assert said["data"]["push"] == {"sound": "none"}


def test_without_a_detail() -> None:
    assert say("test")["message"] == "This is a test alert."
    assert say("person")["message"] == "No picture could be sent."
    shown = say("person", picture="/media/local/camsec/a.jpg")
    assert shown["message"] == "Open this alert to see the picture."
    assert shown["data"]["image"] == "/media/local/camsec/a.jpg"


@pytest.mark.parametrize(
    ("late", "text"),
    [(0, "Text"), (1.4, "Text"), (1.6, "Text (2 minutes ago)"), (-90, "Text")],
)
def test_a_late_alert_says_so(late: float, text: str) -> None:
    assert say("person", "Text", late=late)["message"] == text


def test_with_several_cameras_the_alert_names_one() -> None:
    assert say("person", camera="Cellar")["data"]["subtitle"] == "Cellar"
    assert went_silent("abc", "Cellar")["data"]["subtitle"] == "Cellar"


def test_went_silent() -> None:
    said = went_silent("abc", None)
    assert said["title"] == "🚨 Lurker went silent"
    assert said["message"] == (
        "The laptop stopped checking in while armed. It may be shut, stolen or offline."
    )
    assert said["data"] == {
        "group": "lurker",
        "push": {"sound": LOUD},
        "tag": "lurker-silent-abc",
    }


@pytest.mark.parametrize(
    "command", ["request_location_update", "clear_badge", "command_webview", "TTS"]
)
def test_a_command_for_the_phone_stays_a_text(command: str) -> None:
    """The Home Assistant app obeys some messages instead of showing them."""
    assert say("person", command)["message"] == f"{command}."
