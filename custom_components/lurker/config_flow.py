"""Adding a camera, and changing it later."""

from collections.abc import Iterable
from typing import Any, override

import probatio

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_NAME, CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)

from .const import CONF_PHONES, DOMAIN
from .setup_code import setup_code

PHONE = "mobile_app_"


def _phones(hass: HomeAssistant, chosen: Iterable[str] = ()) -> list[SelectOptionDict]:
    """Phones with the Home Assistant app. One that is away now stays chosen."""
    known = {
        name
        for name in hass.services.async_services_for_domain("notify")
        if name.startswith(PHONE)
    }
    return [
        SelectOptionDict(value=name, label=name.removeprefix(PHONE).replace("_", " "))
        for name in sorted(known.union(chosen))
    ]


def _address(hass: HomeAssistant) -> str | None:
    """Return where Lurker finds this server from anywhere."""
    try:
        return get_url(
            hass,
            require_ssl=True,
            allow_internal=False,
            allow_cloud=False,
            prefer_external=True,
        )
    except NoURLAvailableError:
        return None


class LurkerConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry is one camera."""

    VERSION = 1

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Name the camera and choose the phones, then show the code."""
        if (address := _address(self.hass)) is None:
            return self.async_abort(reason="no_external_url")
        if not (phones := _phones(self.hass)):
            return self.async_abort(reason="no_phones")
        errors: dict[str, str] = {}
        if user_input and not (errors := _errors(user_input)):
            webhook_id = webhook.async_generate_id()
            return self.async_create_entry(
                title=user_input[CONF_NAME].strip(),
                data={
                    CONF_WEBHOOK_ID: webhook_id,
                    CONF_PHONES: user_input[CONF_PHONES],
                },
                description="code",
                description_placeholders={"code": setup_code(address, webhook_id)},
            )
        return self._form("user", phones, user_input or {}, errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask what to change."""
        return self.async_show_menu(
            step_id="reconfigure", menu_options=["settings", "show_code", "new_code"]
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the name and the phones."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input and not (errors := _errors(user_input)):
            return self.async_update_reload_and_abort(
                entry,
                title=user_input[CONF_NAME].strip(),
                data_updates={CONF_PHONES: user_input[CONF_PHONES]},
                reason="done",
            )
        now = {CONF_NAME: entry.title, CONF_PHONES: entry.data[CONF_PHONES]}
        phones = _phones(self.hass, entry.data[CONF_PHONES])
        return self._form("settings", phones, user_input or now, errors)

    async def async_step_show_code(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the code again."""
        if user_input is not None:
            return self.async_abort(reason="done")
        if (address := _address(self.hass)) is None:
            return self.async_abort(reason="no_external_url")
        webhook_id = self._get_reconfigure_entry().data[CONF_WEBHOOK_ID]
        return self.async_show_form(
            step_id="show_code",
            description_placeholders={"code": setup_code(address, webhook_id)},
        )

    async def async_step_new_code(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Make the old code worthless."""
        if user_input is None:
            return self.async_show_form(step_id="new_code")
        if _address(self.hass) is None:
            return self.async_abort(reason="no_external_url")
        entry = self._get_reconfigure_entry()
        self.hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_WEBHOOK_ID: webhook.async_generate_id()},
        )
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return await self.async_step_show_code()

    def _form(
        self,
        step: str,
        phones: list[SelectOptionDict],
        values: dict[str, Any],
        errors: dict[str, str],
    ) -> ConfigFlowResult:
        every = [phone["value"] for phone in phones]
        return self.async_show_form(
            step_id=step,
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_NAME, default=values.get(CONF_NAME, "Lurker")
                    ): TextSelector(),
                    probatio.Required(
                        CONF_PHONES, default=values.get(CONF_PHONES, every)
                    ): SelectSelector(
                        SelectSelectorConfig(options=phones, multiple=True)
                    ),
                }
            ),
            errors=errors,
        )


def _errors(given: dict[str, Any]) -> dict[str, str]:
    """Say what is missing."""
    errors = {}
    if not given[CONF_NAME].strip():
        errors[CONF_NAME] = "name_missing"
    if not given[CONF_PHONES]:
        errors[CONF_PHONES] = "phones_missing"
    return errors
