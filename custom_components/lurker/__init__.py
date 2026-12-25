"""Lurker: alerts from a Mac that watches a room through its camera."""

from homeassistant.components import webhook
from homeassistant.const import CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant

from .camera import Camera, LurkerConfigEntry, store
from .const import DOMAIN
from .inbox import handler


async def async_setup_entry(hass: HomeAssistant, entry: LurkerConfigEntry) -> bool:
    """Set up one camera."""
    camera = entry.runtime_data = Camera(hass, entry)
    await camera.start()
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
    entry.async_on_unload(camera.stop)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LurkerConfigEntry) -> bool:
    """Stop listening to it."""
    return True


async def async_remove_entry(hass: HomeAssistant, entry: LurkerConfigEntry) -> None:
    """Forget it. The pictures stay."""
    await store(hass, entry).async_remove()
