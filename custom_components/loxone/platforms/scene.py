"""
Loxone Scenes

For more details about this component, please refer to the documentation at
https://github.com/JoDehli/PyLoxone
"""

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from ..core.const import (CONF_SCENE_GEN, CONF_SCENE_GEN_DELAY, DEFAULT_DELAY_SCENE)
from ..controls.light_controller_v2.light import LoxoneLightControllerV2
from ..controls.light_controller_v2.scene import Loxonelightscene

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
    """Set up Scenes."""
    return True


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Scenes after all other platforms are loaded."""
    delay_scene = config_entry.options.get(CONF_SCENE_GEN_DELAY, DEFAULT_DELAY_SCENE)
    create_scene = config_entry.options.get(CONF_SCENE_GEN, False)

    if not create_scene:
        return True

    async def gen_scenes():
        """Generate scenes from light entities."""
        _LOGGER.debug("Loading scenes...")
        scenes = []

        # Wait for light platform to be ready
        if "light" not in hass.data:
            _LOGGER.warning("Light platform not ready, skipping scene generation")
            return

        entity_ids = hass.states.async_entity_ids("light")

        for entity_id in entity_ids:
            # Whether it is ours is decided by the entity's entry below, not
            # by a state attribute (the light controller has no ``platform``).
            entity = hass.data["light"].get_entity(entity_id)
            # The light controller itself: its colour pickers carry the type
            # "LightControllerV2" too, but have no moods.
            if not isinstance(entity, LoxoneLightControllerV2):
                continue

            # With several Miniservers every entry runs this generation:
            # only use the light controllers of this entry, otherwise each
            # entry would add the same scenes again ("does not generate
            # unique IDs ... already exists").
            if not _belongs_to_entry(entity, config_entry):
                continue

            for effect in entity.effect_list or []:
                mood_id = entity.get_id_by_moodname(effect)
                uuid = entity.uuidAction
                scenes.append(
                    Loxonelightscene(
                        # The whole name: ``name`` is the one on the device.
                        f"{entity.full_name}-{effect}",
                        mood_id,
                        uuid,
                        entity.unique_id,
                    )
                )

        if scenes:
            async_add_entities(scenes)
            _LOGGER.info(f"Generated {len(scenes)} scenes")
        else:
            # Issue #514: emitting WARNING for the common case of "no
            # LightControllerV2 entities present" spams the log on every
            # reconnect. Demote to DEBUG so users only see this when they
            # enable debug logging.
            _LOGGER.debug("No scenes generated")

    # Wait for platforms to be ready and then generate scenes
    hass.loop.call_later(delay_scene, lambda: hass.async_create_task(gen_scenes()))

    return True


def _belongs_to_entry(entity, config_entry: ConfigEntry) -> bool:
    """Return True if ``entity`` was added by ``config_entry``."""
    platform = getattr(entity, "platform", None)
    entry = getattr(platform, "config_entry", None)
    return entry is not None and entry.entry_id == config_entry.entry_id


