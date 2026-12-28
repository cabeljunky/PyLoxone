"""Support for Loxone Audio zone media player."""

from __future__ import annotations

import logging


from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from homeassistant.const import Platform
from ..controls import SetupContext, build_control_entities
from ..miniserver import get_miniserver_from_hass
from ..controls.audio_zone_v2.spotify_continuity import async_restore_dispatch_fences

_LOGGER = logging.getLogger(__name__)

# Values are pushed over the Miniserver's websocket and commands share that
# one connection, which pyloxone-api serialises: no limit is needed here.
PARALLEL_UPDATES = 0
DEFAULT_FORCE_UPDATE = False


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up Loxone Audio zones."""


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Load Loxone Audio zones based on a config entry."""
    miniserver = get_miniserver_from_hass(hass, config_entry)
    loxconfig = miniserver.lox_config.json
    coordinator = config_entry.runtime_data
    # Set up with the entry (audio.setup_audioservers), before the platforms.
    servers = getattr(coordinator, "audio_servers", None) or {}
    if servers:
        # Old uncertain dispatches stay fenced before any zone gets controls.
        await async_restore_dispatch_fences(hass)
    entities = []

    entities.extend(
        build_control_entities(
            Platform.MEDIA_PLAYER,
            SetupContext(hass, config_entry, miniserver, loxconfig, async_add_entities),
        )
    )
    async_add_entities(entities)
    # One listener per Audioserver (zones of one host share it).
    for audio_metadata in {id(pair[0]): pair[0] for pair in servers.values()}.values():
        audio_metadata.async_start(hass, config_entry)


