"""
Loxone Cover

For more details about this component, please refer to the documentation at
https://github.com/JoDehli/PyLoxone
"""

import logging

from homeassistant.components.cover import (CoverEntityFeature)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_platform
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from homeassistant.const import Platform
import voluptuous as vol
from homeassistant.exceptions import ServiceValidationError
from ..core.const import (SERVICE_DISABLE_SUN_AUTOMATION,
                    SERVICE_ENABLE_SUN_AUTOMATION, SERVICE_QUICK_SHADE,
                    SERVICE_WINDOW_SLIGHTLY_OPEN, SUPPORT_SLIGHTLY_OPEN)
from ..controls import SetupContext, build_control_entities
from ..miniserver import get_miniserver_from_hass
from ..core.const import DOMAIN

# Values are pushed over the Miniserver's websocket and commands share that
# one connection, which pyloxone-api serialises: no limit is needed here.
PARALLEL_UPDATES = 0

_LOGGER = logging.getLogger(__name__)

NEW_COVERS = "covers"


async def _async_step_cover(entity, call) -> None:
    """Like the "up" and "down" buttons of the Loxone web interface.

    A tap sends "pulse"; holding the button sends "start" and, on release, "stop".
    """
    if not hasattr(entity, "step"):
        raise ServiceValidationError(
            f"{entity.entity_id} cannot be moved step by step",
            translation_domain=DOMAIN,
            translation_key="cannot_be_moved_step_by_step",
            translation_placeholders={"entity_id": str(entity.entity_id)},
        )
    entity.step(call.data["direction"], call.data.get("action", "pulse"))


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up the Loxone covers."""
    return True


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set Loxone covers."""
    miniserver = get_miniserver_from_hass(hass, config_entry)
    loxconfig = miniserver.lox_config.json
    entities = []

    @callback
    def async_add_covers(_):
        async_add_entities(_)

    miniserver.listeners.append(
        async_dispatcher_connect(
            hass, miniserver.async_signal_new_device(NEW_COVERS), async_add_entities
        )
    )
    entities.extend(
        build_control_entities(
            Platform.COVER,
            SetupContext(hass, config_entry, miniserver, loxconfig, async_add_entities),
        )
    )
    async_add_entities(entities)

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_ENABLE_SUN_AUTOMATION, {}, "enable_sun_automation"
    )

    platform.async_register_entity_service(
        SERVICE_DISABLE_SUN_AUTOMATION,
        {},
        "disable_sun_automation",
    )

    platform.async_register_entity_service(
        SERVICE_QUICK_SHADE,
        {},
        "quick_shade",
    )

    platform.async_register_entity_service(
        "step_cover",
        {
            vol.Required("direction"): vol.In(["open", "close"]),
            vol.Optional("action", default="pulse"): vol.In(["pulse", "start", "stop"]),
        },
        _async_step_cover,
    )

    # Blinds with slats: position and slats in one command (manualPosBlind).
    platform.async_register_entity_service(
        "set_position_and_tilt",
        {
            vol.Required("position"): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
            vol.Required("tilt_position"): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
        },
        "set_position_and_tilt",
        [CoverEntityFeature.SET_TILT_POSITION],
    )

    # Only Window entities advertise SUPPORT_SLIGHTLY_OPEN, so the service
    # rejects Gates and Jalousies instead of failing on a missing method.
    platform.async_register_entity_service(
        SERVICE_WINDOW_SLIGHTLY_OPEN,
        {},
        "slightly_open",
        [SUPPORT_SLIGHTLY_OPEN],
    )


