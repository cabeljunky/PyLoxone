"""
Loxone Switches

For more details about this component, please refer to the documentation at
https://github.com/JoDehli/PyLoxone
"""

import logging

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from homeassistant.const import Platform
from ..controls import SetupContext, build_control_entities
from ..miniserver import get_miniserver_from_hass

# Values are pushed over the Miniserver's websocket and commands share that
# one connection, which pyloxone-api serialises: no limit is needed here.
PARALLEL_UPDATES = 0

_LOGGER = logging.getLogger(__name__)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up Loxone Switch."""
    return True


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up entry."""
    miniserver = get_miniserver_from_hass(hass, config_entry)
    loxconfig = miniserver.lox_config.json
    entities = []
    diagnostics = getattr(config_entry.runtime_data, "audio_diagnostics", None)
    if diagnostics is not None:
        entities.append(AudioDiagnosticsSwitch(config_entry, diagnostics))

    entities.extend(
        build_control_entities(
            Platform.SWITCH,
            SetupContext(hass, config_entry, miniserver, loxconfig, async_add_entities),
        )
    )
    async_add_entities(entities)


class AudioDiagnosticsSwitch(SwitchEntity):
    """Explicit local collection preference; never a household control."""

    _attr_has_entity_name = True
    _relative_name = False
    _attr_name = "Audio diagnostics"
    _attr_translation_key = "audio_diagnostics"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_visible_default = False
    _attr_should_poll = False
    _attr_icon = "mdi:bug-outline"

    def __init__(self, entry, diagnostics):
        self._attr_unique_id = entry.entry_id + "_audio_diagnostics"
        self.diagnostics = diagnostics

    @property
    def is_on(self):
        return self.diagnostics.enabled

    @property
    def available(self):
        return not self.diagnostics.closed

    @property
    def extra_state_attributes(self):
        return {"retention_hours":24, "collection_status":self.diagnostics.status,
                "dropped_queue":self.diagnostics.dropped_queue,
                "pending_preference":self.diagnostics.pending_preference,
                "preference_restart_risk":self.diagnostics.preference_restart_risk,
                "storage_failures":self.diagnostics.storage_failures}

    async def async_added_to_hass(self):
        self.diagnostics.on_change = self.async_write_ha_state

    async def async_will_remove_from_hass(self):
        self.diagnostics.on_change = None

    async def async_turn_on(self, **kwargs):
        await self.diagnostics.async_set_enabled(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        await self.diagnostics.async_set_enabled(False)
        self.async_write_ha_state()


