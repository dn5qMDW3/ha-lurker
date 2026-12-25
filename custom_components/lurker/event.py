"""The last alert, for the owner's own automations."""

from typing import override

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .camera import SILENT, LurkerConfigEntry
from .entity import LurkerEntity
from .words import TITLES


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LurkerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add it."""
    async_add_entities([LastAlert(entry)])


class LastAlert(LurkerEntity, EventEntity):
    """Fires once per alert, also when no phone could be told."""

    _attr_event_types = [*TITLES, "notice", SILENT]

    def __init__(self, entry: LurkerConfigEntry) -> None:
        """Nothing happened yet."""
        super().__init__(entry, "last_alert")

    @override
    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.camera.listen_to_alerts(self._alert))

    @callback
    def _alert(self, kind: str, detail: str) -> None:
        self._trigger_event(kind, {"detail": detail})
        self.async_write_ha_state()
