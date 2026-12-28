"""IRoomControllerV2: the override switch (LoxoneRoomControllerOverride)."""

from __future__ import annotations

import json
from functools import cached_property

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory

from ...core.entity import LoxoneEntity
from ...core.const import SENDDOMAIN
from ...core.helpers import get_or_create_device


class LoxoneRoomControllerOverride(LoxoneEntity, SwitchEntity):
    """Switch to trigger/stop comfort override on IRoomControllerV2."""

    _attr_available = True
    _attr_is_on = False
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._override_uuid = self.states.get("overrideEntries")
        self._base_name = self._attr_name  # Original IRC name before modification
        self._attr_name = f"{self._attr_name} Comfort Override"
        self.type = "RoomControllerOverride"

        # Use uuidAction (not unique_id) so this groups with the climate entity
        self._attr_device_info = get_or_create_device(
            self.uuidAction, self._base_name, "IRoomControllerV2", self.room
        )

    @cached_property
    def unique_id(self) -> str:
        """Return unique ID based on override state UUID."""
        return f"{self.uuidAction}-override"

    def turn_on(self, **kwargs):
        """Trigger comfort override (mode 1)."""
        self.hass.bus.fire(
            SENDDOMAIN, dict(uuid=self.uuidAction, value="override/1")
        )
        self._attr_is_on = True
        self.schedule_update_ha_state()

    def turn_off(self, **kwargs):
        """Stop the active override."""
        self.hass.bus.fire(
            SENDDOMAIN, dict(uuid=self.uuidAction, value="stopOverride")
        )
        self._attr_is_on = False
        self.schedule_update_ha_state()

    async def event_handler(self, e):
        if self._override_uuid and self._override_uuid in e.data:
            raw = e.data[self._override_uuid]
            try:
                entries = json.loads(raw) if isinstance(raw, str) else raw
                self._attr_is_on = isinstance(entries, list) and len(entries) > 0
            except (json.JSONDecodeError, TypeError):
                self._attr_is_on = False
            self.async_schedule_update_ha_state()

    @property
    def extra_state_attributes(self):
        """Return device specific state attributes."""
        return {
            "uuid": self.uuidAction,
            "room": self.room,
            "device_type": self.type,
            "platform": "loxone",
        }
