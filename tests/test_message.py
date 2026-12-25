"""Reading what Lurker sends."""

from datetime import UTC, datetime
import json
from typing import Any
from uuid import UUID

import pytest

from custom_components.lurker.message import Unreadable, parse

GOOD = {
    "version": 1,
    "event": "person",
    "id": "3F2504E0-4F89-41D3-9A0C-0305E82C3301",
    "at": "2026-12-25T13:45:00Z",
    "detail": "By the door",
    "state": "person",
    "quiet": False,
}


def test_a_message_is_read() -> None:
    message = parse(json.dumps(GOOD).encode())
    assert message.event == "person"
    assert message.id == UUID("3f2504e0-4f89-41d3-9a0c-0305e82c3301")
    assert message.at == datetime(2026, 12, 25, 13, 45, tzinfo=UTC)
    assert message.detail == "By the door"
    assert message.state == "person"
    assert message.quiet is False


def test_what_may_be_left_out() -> None:
    few = {key: GOOD[key] for key in ("version", "event", "id", "at")}
    message = parse(json.dumps(few).encode())
    assert (message.detail, message.state, message.quiet) == ("", "watching", False)


def test_an_unknown_event_is_readable() -> None:
    """A newer Lurker may send more than this version knows."""
    assert parse(json.dumps(GOOD | {"event": "sound", "new": 1}).encode()).event


def test_broken_characters_are_replaced() -> None:
    """Home Assistant could not write them to its states, but the alert matters."""
    half = chr(0xD800)
    raw = json.dumps(GOOD | {"detail": f"a{half}b 🚨"}).encode()
    assert parse(raw).detail == "a?b 🚨"


def test_an_endless_text_is_cut() -> None:
    assert len(parse(json.dumps(GOOD | {"detail": "x" * 9000}).encode()).detail) == 1000


@pytest.mark.parametrize(
    "bad",
    [
        {"version": 2},
        {"version": None},
        {"event": ""},
        {"event": 5},
        {"id": "../../etc/passwd"},
        {"id": None},
        {"at": "yesterday"},
        {"at": "2026-12-25T13:45:00"},
        {"at": 1},
        {"detail": ["x"]},
        {"quiet": "yes"},
        {"state": 7},
    ],
)
def test_something_wrong_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(Unreadable):
        parse(json.dumps(GOOD | bad).encode())


@pytest.mark.parametrize(
    "raw", [b"", b"[]", b"null", b"{", b"\xff\xfe", b"[" * 100_000]
)
def test_something_else_is_refused(raw: bytes) -> None:
    with pytest.raises(Unreadable):
        parse(raw)
