"""What everything on the device page has in common."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .camera import LurkerConfigEntry
from .const import DOMAIN


class LurkerEntity(Entity):
    """Shows something about one camera. Nothing here can act."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: LurkerConfigEntry, key: str) -> None:
        """Belong to the camera's device."""
        self.camera = entry.runtime_data
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Lurker",
        )
