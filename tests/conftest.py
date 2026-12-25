"""A real Home Assistant for every test."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import json
from pathlib import Path
import socket
from uuid import uuid4

import aiohttp
from homeassistant import block_async_io, bootstrap
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.runner import RuntimeConfig
import pytest

ADDRESS = "https://ha.example.com"


class Phones:
    """Stands in for the phones, and records what they are sent."""

    def __init__(self) -> None:
        """Start with phones that work."""
        self.sent: list[tuple[str, dict]] = []
        self.broken: set[str] = set()
        self.wait: Callable[[], Awaitable[None]] | None = None

    def add(self, hass: HomeAssistant, name: str) -> None:
        """Register the action of a phone."""

        async def notify(call: ServiceCall) -> None:
            if self.wait:
                await self.wait()
            if name in self.broken:
                raise HomeAssistantError("no push")
            self.sent.append((name, dict(call.data)))

        hass.services.async_register("notify", name, notify)

    @property
    def titles(self) -> list[str]:
        """What arrived."""
        return [data["title"] for _, data in self.sent]


@pytest.fixture
def phones() -> Phones:
    """Two phones."""
    return Phones()


@pytest.fixture
def config(tmp_path: Path) -> Path:
    """A folder with the settings of a small Home Assistant."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    (tmp_path / "media").mkdir()
    (tmp_path / "custom_components").symlink_to("/src/custom_components")
    (tmp_path / "configuration.yaml").write_text(f"""
homeassistant:
  external_url: {ADDRESS}
  internal_url: http://192.0.2.1:8123
  media_dirs:
    local: {tmp_path}/media
http:
  server_host: 127.0.0.1
  server_port: {port}
""")
    (tmp_path / "port").write_text(str(port))
    return tmp_path


type Start = Callable[..., Awaitable[HomeAssistant]]


@pytest.fixture
async def start(
    config: Path, phones: Phones, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Start]:
    """Start Home Assistant. Starting again is a restart."""

    async def nothing(*_: object, **__: object) -> None:
        return None

    # Home Assistant expects to be started only once in a process.
    monkeypatch.setattr(bootstrap, "async_enable_logging", nothing)
    running: list[HomeAssistant] = []

    async def stop() -> None:
        while running:
            hass = running.pop()
            # The process ends here, and with it every timer.
            for entry in hass.config_entries.async_loaded_entries("lurker"):
                entry.runtime_data.stop()
            await hass.async_stop(force=True)

    async def begin(names: tuple[str, ...] = ("one", "two")) -> HomeAssistant:
        await stop()
        if block_async_io._BLOCKED_CALLS.calls:  # noqa: SLF001
            monkeypatch.setattr(block_async_io, "enable", lambda: None)
        hass = await bootstrap.async_setup_hass(
            RuntimeConfig(config_dir=str(config), skip_pip=True)
        )
        assert hass
        assert not hass.config.recovery_mode
        running.append(hass)
        for name in names:
            phones.add(hass, f"mobile_app_{name}")
        await hass.async_start()
        await hass.async_block_till_done()
        return hass

    yield begin
    await stop()


@pytest.fixture
async def hass(start: Start) -> HomeAssistant:
    """Home Assistant, started."""
    return await start()


async def add_camera(
    hass: HomeAssistant, name: str = "Flat", phones: tuple[str, ...] = ("one", "two")
) -> tuple[ConfigEntry, str]:
    """Go through the dialog like the owner. Returns the entry and its code."""
    flow = await hass.config_entries.flow.async_init(
        "lurker", context={"source": "user"}
    )
    assert flow["type"] is FlowResultType.FORM, flow
    done = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {"name": name, "phones": [f"mobile_app_{phone}" for phone in phones]},
    )
    assert done["type"] is FlowResultType.CREATE_ENTRY, done
    await hass.async_block_till_done()
    return done["result"], done["description_placeholders"]["code"]


JPEG = b"\xff\xd8\xff\xe0" + b"picture" * 20


async def send(
    client: aiohttp.ClientSession,
    camera: ConfigEntry | str,
    event: str = "person",
    picture: bytes | None = None,
    **more: object,
) -> tuple[int, dict | None]:
    """Send a message like Lurker does. Returns the status and the confirmation."""
    message = {
        "version": 1,
        "event": event,
        "id": str(uuid4()),
        "at": datetime.now(UTC).isoformat(),
    } | more
    form = aiohttp.FormData(default_to_multipart=True)
    form.add_field("event", json.dumps(message), content_type="application/json")
    if picture is not None:
        form.add_field(
            "picture", picture, filename="p.jpg", content_type="image/jpeg"
        )
    return await post(client, camera, form)


async def post(
    client: aiohttp.ClientSession, camera: ConfigEntry | str, data: object
) -> tuple[int, dict | None]:
    """Send anything."""
    name = camera if isinstance(camera, str) else camera.data["webhook_id"]
    async with client.post(f"/api/webhook/{name}", data=data) as reply:
        ours = reply.content_type == "application/json"
        return reply.status, await reply.json() if ours else None


TAKEN = (200, {"lurker": 1, "taken": True})
NOT_TAKEN = (503, {"lurker": 1, "taken": False})


@pytest.fixture
async def entry(hass: HomeAssistant) -> ConfigEntry:
    """One camera."""
    return (await add_camera(hass))[0]


@asynccontextmanager
async def browser(config: Path) -> AsyncIterator[aiohttp.ClientSession]:
    """Talk to Home Assistant over real HTTP."""
    base = f"http://127.0.0.1:{(config / 'port').read_text()}"
    async with aiohttp.ClientSession(base) as session:
        yield session


@pytest.fixture
async def client(
    hass: HomeAssistant, config: Path
) -> AsyncIterator[aiohttp.ClientSession]:
    """Talk to the running Home Assistant."""
    async with browser(config) as session:
        yield session
