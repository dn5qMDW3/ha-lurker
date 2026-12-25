"""The last picture."""

from datetime import UTC, datetime
from pathlib import Path
from typing import override

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .camera import LurkerConfigEntry
from .entity import LurkerEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LurkerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add it, with the picture from before a restart."""
    saved = await hass.async_add_executor_job(
        _saved_at, entry.runtime_data.last_picture
    )
    async_add_entities([LastPicture(hass, entry, saved)])


def _saved_at(file: Path | None) -> datetime | None:
    try:
        return datetime.fromtimestamp(file.stat().st_mtime, UTC) if file else None
    except OSError:
        return None  # Deleted in the meantime.


class LastPicture(LurkerEntity, ImageEntity):
    """The last picture, read from the media folder."""

    _attr_content_type = "image/jpeg"

    def __init__(
        self, hass: HomeAssistant, entry: LurkerConfigEntry, saved: datetime | None
    ) -> None:
        """Start with what is known."""
        LurkerEntity.__init__(self, entry, "last_picture")
        ImageEntity.__init__(self, hass)
        self._attr_image_last_updated = saved
        self._count = self.camera.pictures

    @override
    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.camera.listen(self._changed))

    @callback
    def _changed(self) -> None:
        if self._count != self.camera.pictures:
            self._count = self.camera.pictures
            self._attr_image_last_updated = dt_util.utcnow()
            self.async_write_ha_state()

    @override
    def image(self) -> bytes | None:
        try:
            return self.camera.last_picture.read_bytes()
        except (AttributeError, OSError):
            return None
