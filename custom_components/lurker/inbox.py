"""Where Lurker's messages arrive."""

import asyncio
from collections.abc import Awaitable, Callable
from http import HTTPStatus
import logging

from aiohttp import BodyPartReader, ClientPayloadError
from aiohttp.hdrs import METH_POST
from aiohttp.http_exceptions import HttpProcessingError
from aiohttp.web import Request, Response, json_response

from homeassistant.core import HomeAssistant

from .camera import Camera
from .message import Unreadable, parse

_LOGGER = logging.getLogger(__name__)

LARGEST = 10 * 1024 * 1024
# An alert without a picture is smaller and never waits for uploads.
SMALL = 64 * 1024
AT_ONCE = 8
PATIENCE = 60


class Busy(Exception):
    """Too many uploads. Lurker then sends the alert without the picture."""


class TooLarge(Exception):
    """More than any picture needs."""


def handler(
    camera: Camera,
) -> Callable[[HomeAssistant, str, Request], Awaitable[Response]]:
    """Return what answers requests for this camera."""
    slots = asyncio.Semaphore(AT_ONCE)

    async def handle(hass: HomeAssistant, _: str, request: Request) -> Response:
        # Lurker asks with GET whether its code is known. Answered here, because
        # Home Assistant would write the secret address to its log.
        if request.method != METH_POST:
            return Response(status=HTTPStatus.METHOD_NOT_ALLOWED)
        try:
            async with asyncio.timeout(PATIENCE):
                raw, jpeg = await _in_turn(request, slots)
            # Goes on when Lurker hangs up.
            task = hass.async_create_task(camera.take(parse(raw), jpeg))
            taken = await asyncio.shield(task)
        except Busy, TimeoutError:
            return _answer(HTTPStatus.SERVICE_UNAVAILABLE)
        except TooLarge:
            return _answer(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        except Unreadable as error:
            _LOGGER.warning("A message was refused: %s", error)
            return _answer(HTTPStatus.BAD_REQUEST)
        except Exception:
            # Not left to Home Assistant, for the same reason.
            _LOGGER.exception("A message could not be handled")
            return _answer(HTTPStatus.INTERNAL_SERVER_ERROR)
        return _answer(HTTPStatus.OK if taken else HTTPStatus.SERVICE_UNAVAILABLE)

    return handle


def _answer(status: HTTPStatus) -> Response:
    """Confirm or not. Home Assistant itself answers 200 to codes it does not know."""
    taken = status == HTTPStatus.OK
    return json_response({"lurker": 1, "taken": taken}, status=status)


async def _in_turn(
    request: Request, slots: asyncio.Semaphore
) -> tuple[bytes, bytes | None]:
    """Read a few uploads at once, and small messages always."""
    if (request.content_length or LARGEST) <= SMALL:
        return await _read(request, SMALL)
    if slots.locked():
        raise Busy
    async with slots:
        return await _read(request, LARGEST)


async def _read(request: Request, limit: int) -> tuple[bytes, bytes | None]:
    """Return the message and the picture. The limit is for what is unpacked."""
    if (request.content_length or 0) > limit:
        raise TooLarge
    if request.content_type != "multipart/form-data":
        raise Unreadable("not a form")
    parts: dict[str | None, bytes] = {}
    left = limit
    try:
        async for part in await request.multipart():
            if not isinstance(part, BodyPartReader):
                raise Unreadable("a form in a form")
            if request.content.total_bytes > limit:
                raise TooLarge  # Names and empty parts also need room.
            data = bytearray()
            while chunk := await part.read_chunk():
                left -= len(chunk)
                if left < 0:
                    raise TooLarge
                data += chunk
            if part.name in ("event", "picture"):
                parts[part.name] = bytes(data)
    except (
        RuntimeError,
        ValueError,
        AssertionError,
        OSError,
        ClientPayloadError,
        HttpProcessingError,
    ) as error:
        raise Unreadable("a broken form") from error
    if "event" not in parts:
        raise Unreadable("no message")
    return parts["event"], parts.get("picture")
