"""One camera: its alerts, its pictures and the alarm for when it goes quiet."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import const, pictures, words
from .const import CONF_PHONES, DOMAIN
from .message import Message

_LOGGER = logging.getLogger(__name__)

OFF, WATCHING, PERSON, SILENT = STATES = ("off", "watching", "person", "silent")
REMEMBERED = 500

type LurkerConfigEntry = ConfigEntry[Camera]
type AlertListener = Callable[[str, str], None]


def store(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    """Return what must survive a restart."""
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")


class Camera:
    """What Home Assistant knows about one Mac with Lurker."""

    def __init__(self, hass: HomeAssistant, entry: LurkerConfigEntry) -> None:
        """Nothing is known yet."""
        self.state = OFF
        self.last_heard: datetime | None = None
        self.last_picture: Path | None = None
        self.pictures = 0
        self._hass = hass
        self._entry = entry
        self._store = store(hass, entry)
        self._armed = False
        self._told = False
        # Alerts by their ID, with the attempt to notify. None when that failed.
        self._alerts: dict[UUID, asyncio.Task[bool] | None] = {}
        self._timer: CALLBACK_TYPE | None = None
        # Counts up whenever the camera is heard or disarmed.
        self._round = 0
        self._listeners: list[CALLBACK_TYPE] = []
        self._alert_listeners: list[AlertListener] = []
        self._ends: list[CALLBACK_TYPE] = []

    async def start(self) -> None:
        """Go on where the last run ended."""
        known = await self._store.async_load() or {}
        self._armed = known.get("armed", False)
        self._told = known.get("told", False)
        if self._armed:
            self.state = SILENT if self._told else WATCHING
        if name := known.get("picture"):
            self.last_picture = Path(name)
        if heard := known.get("heard"):
            self.last_heard = dt_util.parse_datetime(heard)
        # Lurker cannot check in before Home Assistant is up.
        self._ends = [
            async_at_started(self._hass, self._started),
            async_track_time_interval(self._hass, self._clean, timedelta(days=1)),
        ]
        await self._clean()

    @callback
    def stop(self) -> None:
        """End everything that runs by itself."""
        self._round += 1
        self._wait(None)
        for end in self._ends:
            end()

    async def take(self, message: Message, jpeg: bytes | None) -> bool:
        """Handle a message. False when no phone could be told."""
        self.last_heard = dt_util.utcnow()
        file = await self._save(message, jpeg) if jpeg else None
        # Only a heartbeat arms: an alert may arrive late, after disarming.
        if message.event == "heartbeat":
            await self._heard(PERSON if message.state == PERSON else WATCHING)
        elif message.event == "disarm":
            await self._disarmed()
        self._changed()
        address = pictures.media(self._hass)
        shown = f"{address[0]}/{file.name}" if file and address else None
        text = words.notification(message, shown, dt_util.utcnow(), self._name)
        return text is None or await self._once(message, text)

    # Alerts

    async def _once(self, message: Message, text: dict[str, Any]) -> bool:
        """Notify once per alert, however often Lurker sends it."""
        if message.id not in self._alerts:
            kind = "notice" if message.quiet else message.event
            self._announce(kind, message.detail)
        if (task := self._alerts.get(message.id)) is None:
            task = self._hass.async_create_task(self._notify(text))
            self._alerts[message.id] = task
            while len(self._alerts) > REMEMBERED:
                del self._alerts[next(iter(self._alerts))]
        # Goes on when Lurker hangs up.
        taken = await asyncio.shield(task)
        if not taken and self._alerts.get(message.id) is task:
            self._alerts[message.id] = None
        return taken

    async def _notify(self, text: dict[str, Any]) -> bool:
        """Tell every phone. One is enough."""

        async def tell(phone: str) -> bool:
            try:
                await self._hass.services.async_call(
                    "notify", phone, text, blocking=True
                )
            except Exception:  # noqa: BLE001 - one phone must not stop the other
                _LOGGER.warning("notify.%s did not take an alert", phone, exc_info=True)
                return False
            return True

        return any(await asyncio.gather(*map(tell, self._entry.data[CONF_PHONES])))

    @property
    def _name(self) -> str | None:
        """Only needed when there are several cameras."""
        cameras = self._hass.config_entries.async_entries(
            DOMAIN, include_ignore=False, include_disabled=False
        )
        return self._entry.title if len(cameras) > 1 else None

    # Pictures

    async def _save(self, message: Message, jpeg: bytes) -> Path | None:
        """Save a picture. Whatever goes wrong, the alert must still go out."""
        address = pictures.media(self._hass)
        if address is None or not jpeg.startswith(b"\xff\xd8\xff"):
            _LOGGER.warning("A picture was not saved: no JPEG, or no media folder")
            return None
        try:
            file = await self._hass.async_add_executor_job(
                pictures.save, address[1], message, jpeg
            )
        except (OSError, OverflowError, ValueError) as error:
            _LOGGER.warning("A picture could not be saved: %s", error)
            return None
        self.last_picture = file
        self.pictures += 1
        await self._remember()
        return file

    async def _clean(self, _: datetime | None = None) -> None:
        if (address := pictures.media(self._hass)) is None:
            return
        try:
            await self._hass.async_add_executor_job(
                pictures.delete_old, address[1], dt_util.utcnow()
            )
        except OSError as error:
            _LOGGER.warning("Old pictures could not be deleted: %s", error)

    # Silence

    async def _heard(self, state: str) -> None:
        self._round += 1
        self._wait(const.SILENCE)
        self.state = state
        if not self._armed or self._told:
            self._armed, self._told = True, False
            await self._remember()

    async def _disarmed(self) -> None:
        self._round += 1
        self._wait(None)
        self.state = OFF
        if self._armed:
            self._armed = self._told = False
            await self._remember()

    @callback
    def _started(self, _: HomeAssistant) -> None:
        if self._armed and not self._told:
            self._wait(const.SILENCE)

    @callback
    def _wait(self, seconds: float | None) -> None:
        if self._timer:
            self._timer()
        self._timer = (
            async_call_later(self._hass, seconds, self._fell_silent)
            if seconds is not None
            else None
        )

    async def _fell_silent(self, _: datetime) -> None:
        self._timer = None
        now = self._round
        if self.state != SILENT:
            self.state = SILENT
            self._changed()
            self._announce("silent", "")
        taken = await self._notify(words.went_silent(self._entry.entry_id, self._name))
        if now != self._round:
            return  # Heard or disarmed in the meantime.
        if taken:
            self._told = True
            await self._remember()
        else:
            self._wait(const.SAY_AGAIN)

    async def _remember(self) -> None:
        await self._store.async_save(
            {
                "armed": self._armed,
                "told": self._told,
                "picture": str(self.last_picture) if self.last_picture else None,
                "heard": self.last_heard.isoformat() if self.last_heard else None,
            }
        )

    # Whoever shows it

    @callback
    def listen(self, changed: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call this after every change. Returns how to stop."""
        self._listeners.append(changed)
        return lambda: self._listeners.remove(changed)

    @callback
    def listen_to_alerts(self, alert: AlertListener) -> CALLBACK_TYPE:
        """Call this once per alert. Returns how to stop."""
        self._alert_listeners.append(alert)
        return lambda: self._alert_listeners.remove(alert)

    @callback
    def _changed(self) -> None:
        for listener in self._listeners:
            listener()

    @callback
    def _announce(self, kind: str, detail: str) -> None:
        for listener in self._alert_listeners:
            listener(kind, detail)
