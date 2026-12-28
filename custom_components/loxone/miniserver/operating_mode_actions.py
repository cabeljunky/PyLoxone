"""Actions for the operating mode schedule of the Miniserver.

``loxone.get_operating_mode_schedule`` returns the entries,
``loxone.create_operating_mode_entry``, ``loxone.update_operating_mode_entry``
and ``loxone.delete_operating_mode_entry`` change them. The Miniserver
allows this to users with administrative rights only.
"""

from __future__ import annotations

from functools import partial

from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from pyloxone_api.exceptions import (LoxoneCommandError, LoxoneConnectionError,
                                     LoxoneTimeOutError)

from . import operating_modes as oms
from ..core.const import DOMAIN
from ..core.entry import loaded_coordinators

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_ENTRY_UUID = "entry_uuid"
ATTR_NAME = "name"
ATTR_OPERATING_MODE = "operating_mode"
ATTR_CALENDAR_MODE = "calendar_mode"
ATTR_ATTRIBUTES = "attributes"

ERRORS = (LoxoneCommandError, LoxoneConnectionError, LoxoneTimeOutError, ValueError)


def _coordinator(hass: HomeAssistant, call):
    """The Miniserver of ``config_entry_id``, or the only loaded one."""
    from ..core.coordinator import LoxoneCoordinator

    loaded = {
        entry_id: co
        for entry_id, co in ((co.config_entry.entry_id, co) for co in loaded_coordinators(hass))
        if isinstance(co, LoxoneCoordinator)
    }
    entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
    if entry_id:
        if entry_id not in loaded:
            raise HomeAssistantError(
                f"The Loxone entry '{entry_id}' is not loaded",
                translation_domain=DOMAIN,
                translation_key="loxone_entry_not_loaded_2",
                translation_placeholders={"entry_id": str(entry_id)},
            )
        return loaded[entry_id]
    if len(loaded) != 1:
        if not loaded:
            raise HomeAssistantError(
                "No Loxone Miniserver is loaded",
                translation_domain=DOMAIN,
                translation_key="no_miniserver_loaded",
            )
        raise HomeAssistantError(
            "Several Miniservers are loaded: give config_entry_id",
            translation_domain=DOMAIN,
            translation_key="several_miniservers_loaded",
        )
    return next(iter(loaded.values()))


def _operating_mode(value, names: dict[int, str]) -> int:
    """An operating mode by id or by its name in the structure file."""
    try:
        return int(value)
    except (TypeError, ValueError):
        pass
    for mode_id, name in names.items():
        if name.casefold() == str(value).strip().casefold():
            return mode_id
    raise HomeAssistantError(
        f"Unknown operating mode '{value}'",
        translation_domain=DOMAIN,
        translation_key="unknown_operating_mode_2",
        translation_placeholders={"value": str(value)},
    )


def _calendar_mode(value) -> int:
    """A calendar mode by number (0-5) or name (``yearly_date``, ...)."""
    try:
        return int(oms.CalendarMode(int(value)))
    except (TypeError, ValueError):
        pass
    try:
        return int(oms.CalendarMode[str(value).strip().upper()])
    except KeyError as err:
        raise HomeAssistantError(
            f"Unknown calendar mode '{value}'",
            translation_domain=DOMAIN,
            translation_key="unknown_calendar_mode",
            translation_placeholders={"value": str(value)},
        ) from err


def _entry_command(coordinator, call, uuid: str | None) -> str:
    names = oms.operating_mode_names(coordinator.api.structure_file)
    calendar_mode = _calendar_mode(call.data.get(ATTR_CALENDAR_MODE))
    try:
        attributes = oms.normalize_attributes(calendar_mode, call.data.get(ATTR_ATTRIBUTES))
    except ValueError as err:
        raise HomeAssistantError(
            f"Invalid attributes: {err}",
            translation_domain=DOMAIN,
            translation_key="invalid_attributes",
            translation_placeholders={"err": str(err)},
        ) from err
    return oms.entry_command(
        call.data.get(ATTR_NAME) or "",
        _operating_mode(call.data.get(ATTR_OPERATING_MODE), names),
        calendar_mode,
        attributes,
        uuid=uuid,
    )


async def _send(coordinator, command: str, what: str):
    try:
        return await oms.async_request(coordinator.api, command)
    except ERRORS as err:
        raise HomeAssistantError(
            f"Could not {what}: {err}",
            translation_domain=DOMAIN,
            translation_key="could_not_do",
            translation_placeholders={"what": str(what), "err": str(err)},
        ) from err


async def async_handle_get_schedule(hass: HomeAssistant, call) -> dict:
    """The entries of the schedule, with the names of the operating modes."""
    coordinator = _coordinator(hass, call)
    try:
        entries = await oms.async_get_entries(coordinator.api)
    except ERRORS as err:
        raise HomeAssistantError(
            f"Could not get the operating mode schedule: {err}",
            translation_domain=DOMAIN,
            translation_key="could_not_get_operating_mode_schedule",
            translation_placeholders={"err": str(err)},
        ) from err
    names = oms.operating_mode_names(coordinator.api.structure_file)
    result = []
    for entry in entries:
        entry = dict(entry)
        try:
            entry["operatingModeName"] = names.get(int(entry.get("operatingMode")))
        except (TypeError, ValueError):
            entry["operatingModeName"] = None
        result.append(entry)
    return {"entries": result, "operating_modes": {str(k): v for k, v in names.items()}}


async def async_handle_create_entry(hass: HomeAssistant, call) -> None:
    coordinator = _coordinator(hass, call)
    await _send(coordinator, _entry_command(coordinator, call, None), "create the entry")


async def async_handle_update_entry(hass: HomeAssistant, call) -> None:
    coordinator = _coordinator(hass, call)
    uuid = call.data.get(ATTR_ENTRY_UUID)
    if not uuid:
        raise HomeAssistantError(
            "entry_uuid is required",
            translation_domain=DOMAIN,
            translation_key="entry_uuid_required",
        )
    await _send(coordinator, _entry_command(coordinator, call, uuid), "update the entry")


async def async_handle_delete_entry(hass: HomeAssistant, call) -> None:
    coordinator = _coordinator(hass, call)
    uuid = call.data.get(ATTR_ENTRY_UUID)
    if not uuid:
        raise HomeAssistantError(
            "entry_uuid is required",
            translation_domain=DOMAIN,
            translation_key="entry_uuid_required",
        )
    await _send(coordinator, oms.delete_command(uuid), "delete the entry")


def async_register_schedule_actions(hass: HomeAssistant) -> None:
    for service, handler, response in (
        ("get_operating_mode_schedule", async_handle_get_schedule, SupportsResponse.ONLY),
        ("create_operating_mode_entry", async_handle_create_entry, SupportsResponse.NONE),
        ("update_operating_mode_entry", async_handle_update_entry, SupportsResponse.NONE),
        ("delete_operating_mode_entry", async_handle_delete_entry, SupportsResponse.NONE),
    ):
        if not hass.services.has_service(DOMAIN, service):
            hass.services.async_register(DOMAIN, service, partial(handler, hass), supports_response=response)
