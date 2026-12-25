"""Adding a camera, and changing it later."""

import base64
import json
from pathlib import Path
from typing import Any

from conftest import ADDRESS, Phones, Start, add_camera
import pytest

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData


def read(code: str) -> dict[str, str]:
    version, _, rest = code.partition("_")
    assert version == "lurker1"
    return json.loads(base64.urlsafe_b64decode(rest + "=" * (-len(rest) % 4)))


async def begin(hass: HomeAssistant) -> dict[str, Any]:
    return await hass.config_entries.flow.async_init(
        "lurker", context={"source": "user"}
    )


async def change(hass: HomeAssistant, entry: ConfigEntry, step: str) -> dict[str, Any]:
    menu = await hass.config_entries.flow.async_init(
        "lurker", context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    assert menu["type"] is FlowResultType.MENU
    return await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": step}
    )


async def test_adding_a_camera_shows_its_code(hass: HomeAssistant) -> None:
    entry, code = await add_camera(hass)
    assert entry.title == "Flat"
    assert entry.data["phones"] == ["mobile_app_one", "mobile_app_two"]
    assert read(code) == {"url": ADDRESS, "id": entry.data["webhook_id"]}
    assert len(entry.data["webhook_id"]) == 64
    assert "=" not in code


async def test_only_phones_are_offered(hass: HomeAssistant, phones: Phones) -> None:
    phones.add(hass, "matrix")
    phones.add(hass, "mobile_app")
    schema = (await begin(hass))["data_schema"].schema
    options = schema["phones"].config["options"]
    assert [option["value"] for option in options] == [
        "mobile_app_one",
        "mobile_app_two",
    ]


async def test_without_a_phone_it_says_so(start: Start) -> None:
    result = await begin(await start(()))
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "no_phones")


@pytest.mark.parametrize("address", [None, "http://ha.example.com"])
async def test_without_a_safe_external_address_it_says_so(
    hass: HomeAssistant, address: str | None
) -> None:
    await hass.config.async_update(external_url=address)
    result = await begin(hass)
    assert (result["type"], result["reason"]) == (
        FlowResultType.ABORT,
        "no_external_url",
    )


@pytest.mark.parametrize(
    ("given", "field"),
    [
        ({"name": "Flat", "phones": []}, "phones"),
        ({"name": "  ", "phones": ["mobile_app_one"]}, "name"),
    ],
)
async def test_a_name_and_a_phone_are_needed(
    hass: HomeAssistant, given: dict[str, Any], field: str
) -> None:
    flow = await begin(hass)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], given)
    assert result["type"] is FlowResultType.FORM
    assert list(result["errors"]) == [field]


async def test_something_else_than_a_phone_is_refused(hass: HomeAssistant) -> None:
    flow = await begin(hass)
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"name": "Flat", "phones": ["persistent_notification"]}
        )


async def test_two_cameras_have_their_own_codes(hass: HomeAssistant) -> None:
    first = read((await add_camera(hass, "Flat"))[1])
    second = read((await add_camera(hass, "Cellar"))[1])
    assert first["id"] != second["id"]


async def test_name_and_phones_can_be_changed(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    old = entry.data["webhook_id"]
    form = await change(hass, entry, "settings")
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"name": "Cellar", "phones": ["mobile_app_two"]}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert entry.title == "Cellar"
    assert entry.data == {"webhook_id": old, "phones": ["mobile_app_two"]}


async def test_a_phone_that_is_away_stays_chosen(start: Start) -> None:
    entry, _ = await add_camera(await start())
    hass = await start(("one",))
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    form = await change(hass, entry, "settings")
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"],
        {"name": "Flat", "phones": ["mobile_app_one", "mobile_app_two"]},
    )
    assert result["type"] is FlowResultType.ABORT


async def test_the_code_can_be_shown_again(hass: HomeAssistant) -> None:
    entry, code = await add_camera(hass)
    form = await change(hass, entry, "show_code")
    assert form["description_placeholders"]["code"] == code
    result = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert entry.data["webhook_id"] == read(code)["id"]


async def test_a_new_code_replaces_the_old_one(hass: HomeAssistant) -> None:
    entry, code = await add_camera(hass)
    form = await change(hass, entry, "new_code")
    assert entry.data["webhook_id"] == read(code)["id"], "only after a yes"
    shown = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    await hass.async_block_till_done()
    fresh = read(shown["description_placeholders"]["code"])
    assert fresh["id"] == entry.data["webhook_id"] != read(code)["id"]


async def test_every_text_exists(hass: HomeAssistant) -> None:
    """A missing text would show its key instead."""
    raw = (await hass.async_add_executor_job(_texts))["config"]
    assert set(raw["abort"]) >= {"no_phones", "no_external_url", "done"}
    assert "{code}" in raw["create_entry"]["code"]
    assert "{code}" in raw["step"]["show_code"]["description"]
    assert set(raw["step"]["reconfigure"]["menu_options"]) == {
        "settings",
        "show_code",
        "new_code",
    }
    assert "[%key:" not in json.dumps(raw)


def _texts() -> dict[str, Any]:
    file = Path("/src/custom_components/lurker/translations/en.json")
    return json.loads(file.read_text())
