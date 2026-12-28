"""
Loxone climate

For more details about this component, please refer to the documentation at
https://github.com/JoDehli/PyLoxone
"""

from functools import partial
import logging

from homeassistant.components.climate import PLATFORM_SCHEMA
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
import voluptuous as vol
from voluptuous import All, Optional, Range

from ..core.const import (CONF_HVAC_AUTO_MODE, SERVICE_SET_TEMPORARY_TEMPERATURE)
from ..controls import SetupContext, build_control_entities
from ..controls.i_room_controller_v2.actions import (ACTIONS as IRC_ACTIONS, async_handle_action)
from ..miniserver import get_miniserver_from_hass
from ..controls.i_room_controller_v2.climate import LoxoneRoomControllerV2
from ..controls.ac_control.climate import AC_RENAME_COMMANDS, LoxoneAcControl
from ..core.const import DOMAIN

# Values are pushed over the Miniserver's websocket and commands share that
# one connection, which pyloxone-api serialises: no limit is needed here.
PARALLEL_UPDATES = 0

_LOGGER = logging.getLogger(__name__)


# Structure file (IRoomControllerV2): ``override/{modeId}/[until]/[temp]``.
# modeId 3 is the manual mode, ``temp`` its target temperature and ``until``
# the end of the timer in seconds since 2009-01-01. Tested on a Miniserver:
# without ``until`` the controller stays in automatic mode and no override
# starts, so an end time is always sent.


PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        Optional(CONF_HVAC_AUTO_MODE, default=0): All(int, Range(min=0, max=2)),
    }
)


# noinspection PyUnusedLocal
async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    # value_template = config.get(CONF_VALUE_TEMPLATE)
    # auto_mode = 0 if config.get(CONF_HVAC_AUTO_MODE) is None else config.get(CONF_HVAC_AUTO_MODE)
    #
    # if value_template is not None:
    #     value_template.hass = hass
    # config = hass.data[DOMAIN]
    return True


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up LoxoneRoomControllerV2."""
    miniserver = get_miniserver_from_hass(hass, config_entry)
    loxconfig = miniserver.lox_config.json
    entities = []

    entities.extend(
        build_control_entities(
            Platform.CLIMATE,
            SetupContext(hass, config_entry, miniserver, loxconfig, async_add_entities),
        )
    )
    async_add_entities(entities)

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SET_TEMPORARY_TEMPERATURE,
        SET_TEMPORARY_TEMPERATURE_SCHEMA,
        _async_set_temporary_temperature,
    )
    for name, (schema, method) in IRC_ACTIONS.items():
        platform.async_register_entity_service(
            name,
            schema,
            partial(async_handle_action, method=method, fields=[str(key) for key in schema]),
        )
    for name, (schema, method) in AC_ACTIONS.items():
        platform.async_register_entity_service(
            name,
            schema,
            partial(_async_handle_ac_action, method=method, fields=[str(key) for key in schema]),
        )


_AC_ID = vol.All(vol.Coerce(int), vol.Range(min=0))
_AC_DURATION = vol.All(vol.Coerce(int), vol.Range(min=1))
AC_ACTIONS: dict[str, tuple[dict, str]] = {
    "ac_start_pause": ({vol.Required("duration"): _AC_DURATION}, "start_pause"),
    "ac_set_override": (
        {
            vol.Required("duration"): _AC_DURATION,
            vol.Optional("mode", default=0): _AC_ID,
            vol.Optional("fan_speed", default=0): _AC_ID,
            vol.Optional("airflow", default=0): _AC_ID,
            vol.Optional("temperature", default=0): vol.Coerce(float),
        },
        "set_override",
    ),
    "ac_rename": (
        {
            vol.Required("kind"): vol.In(list(AC_RENAME_COMMANDS)),
            vol.Required("id"): _AC_ID,
            vol.Required("name"): vol.All(str, vol.Length(min=1, max=64), vol.Match(r"^[^/\x00-\x1f]+$")),
        },
        "rename",
    ),
}


async def _async_handle_ac_action(entity, call, method: str, fields: list[str]) -> None:
    if not isinstance(entity, LoxoneAcControl):
        raise ServiceValidationError(
            f"{entity.entity_id} is not a Loxone AC control",
            translation_domain=DOMAIN,
            translation_key="not_loxone_ac_control",
            translation_placeholders={"entity_id": str(entity.entity_id)},
        )
    getattr(entity, method)(**{name: call.data[name] for name in fields if name in call.data})


ATTR_TEMPERATURE = "temperature"
ATTR_DURATION = "duration"

SET_TEMPORARY_TEMPERATURE_SCHEMA = {
    vol.Required(ATTR_TEMPERATURE): vol.Coerce(float),
    vol.Optional(ATTR_DURATION): cv.positive_time_period,
}


async def _async_set_temporary_temperature(entity, call: ServiceCall) -> None:
    """Service handler: fixed temperature for a period on an IRCv2.

    Registered for the whole climate platform, so legacy room controllers
    and AC controls are rejected with a clear error instead of failing on a
    missing method.
    """
    if not isinstance(entity, LoxoneRoomControllerV2):
        raise ServiceValidationError(
            f"{entity.entity_id} is not a Loxone Intelligent Room Controller V2; "
            "a temporary temperature is only supported there",
            translation_domain=DOMAIN,
            translation_key="not_loxone_intelligent_room_controller_v2_2",
            translation_placeholders={"entity_id": str(entity.entity_id)},
        )
    entity.set_temporary_temperature(
        call.data[ATTR_TEMPERATURE], call.data.get(ATTR_DURATION)
    )


