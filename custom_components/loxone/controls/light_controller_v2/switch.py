"""LightControllerV2: the presence detection switch (LoxoneLightPresenceSwitch)."""

from __future__ import annotations

from functools import cached_property
from typing import Any

from homeassistant.const import EntityCategory

from ...core.const import SENDDOMAIN
from ..switch.switch import LoxoneSwitch


class LoxoneLightPresenceSwitch(LoxoneSwitch):
    """Representation of a light controller presence detection switch."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, control: dict):
        self._presence_id = control["states"]["presence"]
        super().__init__(control, model="LightControllerV2")
        self.name = f"{self._attr_name} Presence Detection"

    @cached_property
    def unique_id(self) -> str:
        """Return a unique ID."""
        return self._presence_id

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.hass.bus.async_fire(SENDDOMAIN, dict(uuid=self.uuidAction + "/presence", value="on"))
        self.async_schedule_update_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.hass.bus.async_fire(SENDDOMAIN, dict(uuid=self.uuidAction + "/presence", value="off"))
        self.async_schedule_update_ha_state()

    async def event_handler(self, event):
        request_update = False
        if self._presence_id in event.data:
            active = event.data[self._presence_id]
            new_state = True if int(active) & 2 else False
            if new_state != self._attr_is_on:
                self._attr_is_on = new_state
                request_update = True
            if not self._attr_available:
                self._attr_available = True

        if request_update:
            self.async_schedule_update_ha_state()
