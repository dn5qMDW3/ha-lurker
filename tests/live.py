r"""Runs until stopped, so that Lurker itself can talk to the integration.

docker compose run --rm test does not run this. Start it with
docker run --rm -v "$PWD":/src:ro --tmpfs /tmp:mode=1777 -u 1000:1000 \
  -p 127.0.0.1:18123:8123 -p 127.0.0.1:18124:8124 ha-lurker-test tests/live.py
and then, in Lurker's repository (not public), run the LiveTests with CAMSEC_HA=1.
"""

import asyncio
from pathlib import Path

from aiohttp import web
from conftest import Phones, Start, add_camera
import pytest

from custom_components.lurker import const


async def test_live(
    start: Start, phones: Phones, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forward port 8123 to Home Assistant, and tell on 8124 what happened."""
    monkeypatch.setattr(const, "SILENCE", 35)
    hass = await start()
    entry, code = await add_camera(hass)

    async def pipe(source: asyncio.StreamReader, to: asyncio.StreamWriter) -> None:
        try:
            while data := await source.read(65536):
                to.write(data)
                await to.drain()
        except ConnectionError:
            pass
        finally:
            to.close()

    async def forward(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        port = int((config / "port").read_text())
        try:
            up, down = await asyncio.open_connection("127.0.0.1", port)
        except OSError:
            writer.close()
            return
        await asyncio.gather(pipe(reader, down), pipe(up, writer))

    async def tell(_: web.Request) -> web.Response:
        camera = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        folder = config / "media" / "camsec"
        return web.json_response(
            {
                "code": code,
                "state": camera.state,
                "phone": [data for name, data in phones.sent if name.endswith("one")],
                "pictures": [file.stat().st_size for file in folder.glob("*.jpg")],
            }
        )

    async def restart(_: web.Request) -> web.Response:
        nonlocal hass
        hass = await start()
        return web.json_response({})

    app = web.Application()
    app.add_routes([web.get("/", tell), web.post("/restart", restart)])
    runner = web.AppRunner(app)
    await runner.setup()
    everywhere = "0.0.0.0"  # noqa: S104 - only inside the container
    await web.TCPSite(runner, everywhere, 8124).start()
    async with await asyncio.start_server(forward, everywhere, 8123) as server:
        await server.serve_forever()
