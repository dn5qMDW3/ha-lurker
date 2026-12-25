"""Where Lurker's messages arrive."""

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


class TooLarge(Exception):
    """More than any picture needs."""


def handler(
    camera: Camera,
) -> Callable[[HomeAssistant, str, Request], Awaitable[Response]]:
    """Return what answers requests for this camera."""

    async def handle(_: HomeAssistant, __: str, request: Request) -> Response:
        # Lurker asks with GET whether its code is known. Answered here, because
        # Home Assistant would write the secret address to its log.
        if request.method != METH_POST:
            return Response(status=HTTPStatus.METHOD_NOT_ALLOWED)
        try:
            raw, jpeg = await _read(request)
            taken = await camera.take(parse(raw), jpeg)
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


async def _read(request: Request) -> tuple[bytes, bytes | None]:
    """Return the message and the picture."""
    if (request.content_length or 0) > LARGEST:
        raise TooLarge
    if request.content_type != "multipart/form-data":
        raise Unreadable("not a form")
    parts: dict[str | None, bytes] = {}
    left = LARGEST
    try:
        async for part in await request.multipart():
            if not isinstance(part, BodyPartReader):
                raise Unreadable("a form in a form")
            data = bytearray()
            while chunk := await part.read_chunk():
                left -= len(chunk)
                if left < 0:
                    raise TooLarge
                data += chunk
            parts[part.name] = bytes(data)
    except (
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
