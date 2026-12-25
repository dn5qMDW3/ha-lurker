"""What the camera is doing, and when it was last heard."""

from datetime import timedelta
from typing import override

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .camera import OFF, SILENT, STATES, LurkerConfigEntry
from .entity import LurkerEntity

# Lurker checks in every 30 seconds. That would be a million rows a year.
OFTEN_ENOUGH = timedelta(minutes=5)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LurkerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add both."""
    async_add_entities([CameraState(entry), LastHeard(entry)])


class CameraState(LurkerEntity, SensorEntity):
    """Off, watching, person or silent."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(STATES)

    def __init__(self, entry: LurkerConfigEntry) -> None:
        """Start with what is known."""
        super().__init__(entry, "state")
        self._attr_native_value = self.camera.state

    @override
    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.camera.listen(self._changed))

    @callback
    def _changed(self) -> None:
        if self._attr_native_value != self.camera.state:
            self._attr_native_value = self.camera.state
            self.async_write_ha_state()


class LastHeard(LurkerEntity, SensorEntity):
    """Within 5 minutes while all is well, and exact once it is not."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: LurkerConfigEntry) -> None:
        """Start with what is known."""
        super().__init__(entry, "last_heard")
        self._attr_native_value = self.camera.last_heard

    @override
    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.camera.listen(self._changed))

    @callback
    def _changed(self) -> None:
        shown, heard = self._attr_native_value, self.camera.last_heard
        if heard is None or shown == heard:
            return
        if (
            shown is None
            or self.camera.state in (OFF, SILENT)
            or heard - shown >= OFTEN_ENOUGH
        ):
            self._attr_native_value = heard
            self.async_write_ha_state()
