"""What the edge tests share: requests that are sent by hand, piece by piece."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import json
from pathlib import Path
from uuid import uuid4

from conftest import Phones

SILENT = "🚨 Lurker went silent"
END = b"--x--\r\n"


def message(event: str = "person", **more: object) -> bytes:
    """Return the JSON that Lurker sends."""
    given = {
        "version": 1,
        "event": event,
        "id": str(uuid4()),
        "at": datetime.now(UTC).isoformat(),
        "detail": "",
        "state": "watching",
        "quiet": False,
    }
    return json.dumps(given | more).encode()


def part(name: str, data: bytes) -> bytes:
    """Return one part of a form with the boundary x."""
    head = f'--x\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
    return head.encode() + data + b"\r\n"


class Slow:
    """A request whose body arrives in pieces."""

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Keep the connection."""
        self._reader = reader
        self._writer = writer

    async def send(self, data: bytes) -> None:
        """Send a piece of the body."""
        self._writer.write(b"%x\r\n%b\r\n" % (len(data), data))
        await self._writer.drain()

    async def answer(self) -> tuple[int, dict | None]:
        """End the body. Returns the status and the confirmation."""
        self._writer.write(b"0\r\n\r\n")
        async with asyncio.timeout(10):
            head, _, body = (await self._reader.read()).partition(b"\r\n\r\n")
        ours = b"application/json" in head
        return int(head.split()[1]), json.loads(body) if ours else None


@asynccontextmanager
async def slow(config: Path, code: str, more: str = "") -> AsyncIterator[Slow]:
    """Begin a request and return once Home Assistant waits for its body."""
    port = int((config / "port").read_text())
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(
        f"POST /api/webhook/{code} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
        "Content-Type: multipart/form-data; boundary=x\r\n"
        f"Transfer-Encoding: chunked\r\n{more}\r\n".encode()
    )
    await writer.drain()
    await asyncio.sleep(0.2)
    try:
        yield Slow(reader, writer)
    finally:
        writer.close()


def alarms(phones: Phones) -> int:
    """How often the first phone was told that Lurker went silent."""
    return [
        data["title"] for name, data in phones.sent if name == "mobile_app_one"
    ].count(SILENT)
