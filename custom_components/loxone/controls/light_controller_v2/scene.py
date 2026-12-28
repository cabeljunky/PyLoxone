"""LightControllerV2: the moods as Home Assistant scenes (Loxonelightscene)."""

from __future__ import annotations

from homeassistant.components.scene import Scene

from ...core.const import SENDDOMAIN


class Loxonelightscene(Scene):
    """Representation of a Loxone light scene (no device: the name is whole)."""

    _attr_has_entity_name = True

    def __init__(self, name, mood_id, uuid, light_controller_id):
        """Initialize the scene."""
        self.name = name
        self.mood_id = mood_id
        self.uuidAction = uuid
        self._light_controller_id = light_controller_id

    @property
    def unique_id(self) -> str:
        """Return a unique ID."""
        return f"{self._light_controller_id}-{self.mood_id}"

    async def async_activate(self, **kwargs):
        """Activate scene. Try to get entities into requested state."""
        self.hass.bus.async_fire(
            SENDDOMAIN,
            {"uuid": self.uuidAction, "value": f"changeTo/{self.mood_id}"},
        )
