"""One message from Lurker, version 1 of the protocol."""

from dataclasses import dataclass
from datetime import datetime
import json
from typing import Any
from uuid import UUID

VERSION = 1
LONGEST_DETAIL = 1000


class Unreadable(Exception):
    """Not a message this version understands."""


@dataclass(frozen=True, slots=True)
class Message:
    """Something that happened at the camera."""

    event: str
    id: UUID
    at: datetime
    detail: str
    state: str
    quiet: bool


def parse(raw: bytes) -> Message:
    """Read a message. An event this version does not know is fine."""
    try:
        given = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise Unreadable("no JSON") from error
    if not isinstance(given, dict) or _get(given, "version", int) != VERSION:
        raise Unreadable("another version")
    event = _get(given, "event", str)
    if not event:
        raise Unreadable("no event")
    try:
        name = UUID(_get(given, "id", str))
        at = datetime.fromisoformat(_get(given, "at", str))
    except ValueError as error:
        raise Unreadable("no ID or time") from error
    if at.tzinfo is None:
        raise Unreadable("a time without a zone")
    # Half a character is valid JSON, but Home Assistant cannot store it.
    detail = _get(given, "detail", str, "").encode(errors="replace").decode()
    return Message(
        event=event,
        id=name,
        at=at,
        detail=detail[:LONGEST_DETAIL],
        state=_get(given, "state", str, "watching"),
        quiet=_get(given, "quiet", bool, False),
    )


def _get[T](
    given: dict[str, Any], key: str, kind: type[T], other: T | None = None
) -> T:
    value = given.get(key, other)
    # For Python, true is also a number.
    if type(value) is not kind:
        raise Unreadable(f"wrong {key}")
    return value
