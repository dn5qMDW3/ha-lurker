"""Lurker: alerts from a Mac that watches a room through its camera."""

from homeassistant.components import webhook
from homeassistant.const import CONF_WEBHOOK_ID, Platform
from homeassistant.core import HomeAssistant

from .camera import Camera, LurkerConfigEntry, store
from .const import DOMAIN
from .inbox import handler

PLATFORMS = [Platform.EVENT, Platform.IMAGE, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: LurkerConfigEntry) -> bool:
    """Set up one camera."""
    camera = entry.runtime_data = Camera(hass, entry)
    # First, because it must also end when something below fails.
    entry.async_on_unload(camera.stop)
    await camera.start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Kept, because the entry already has the new ID when its code was changed.
    webhook_id = entry.data[CONF_WEBHOOK_ID]
    webhook.async_register(
        hass,
        DOMAIN,
        entry.title,
        webhook_id,
        handler(camera),
        allowed_methods=webhook.SUPPORTED_METHODS,
    )
    entry.async_on_unload(lambda: webhook.async_unregister(hass, webhook_id))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LurkerConfigEntry) -> bool:
    """Stop listening to it."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    # Requests that are still arriving are refused from now on. Lurker sends them again.
    await entry.runtime_data.hand_over()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: LurkerConfigEntry) -> None:
    """Forget it. The pictures stay."""
    await store(hass, entry).async_remove()
