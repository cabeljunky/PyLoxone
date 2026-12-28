"""Switch: the switch entity (LoxoneSwitch), also the base of the switches of sub-controls."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_UNKNOWN

from ...core.const import SENDDOMAIN
from ..base import ControlEntity


class LoxoneSwitch(ControlEntity, SwitchEntity):
    """Representation of a loxone switch"""

    _attr_available = False
    _attr_is_on: bool | None = None
    _attr_state: None = None
    _attr_assumed_state: None = None
    _locked_on: bool | None = None

    def __init__(self, control: dict, *, model: str = "Switch"):
        super().__init__(control, model=model)
        self.states = control.get("states") or {}
        self._attr_state = STATE_UNKNOWN
        self._attr_is_on = STATE_UNKNOWN

        """Initialize the Loxone switch."""
        self._icon = None
        self._assumed = False

        self.type = "Switch"

    @property
    def should_poll(self):
        """No polling needed for a demo switch."""
        return False

    @property
    def icon(self):
        """Return the icon to use for device if any."""
        return self._icon

    def turn_on(self, **kwargs):
        """Turn the switch on."""
        if not self._attr_is_on:
            self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="On"))
            self._attr_is_on = True
            self.schedule_update_ha_state()

    def turn_off(self, **kwargs):
        """Turn the device off."""
        if self._attr_is_on:
            self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="Off"))
            self._attr_is_on = False
            self.schedule_update_ha_state()

    async def event_handler(self, event):
        active_uuid = self.states.get("active")
        # Spec (Switch): "lockedOn" is active when the switch can't be
        # deactivated because of a constant on by logic.
        locked_uuid = self.states.get("lockedOn")
        if locked_uuid and locked_uuid in event.data:
            self._locked_on = bool(event.data[locked_uuid])
            self.async_schedule_update_ha_state()
        if self.uuidAction in event.data or (active_uuid and active_uuid in event.data):
            if not self._attr_available:
                self.async_schedule_update_ha_state()
            if active_uuid and active_uuid in event.data:
                self._attr_is_on = event.data[active_uuid]

            if not self._attr_available:
                self._attr_available = True
            self.async_schedule_update_ha_state()

    @property
    def extra_state_attributes(self):
        """Return device specific state attributes.

        Implemented by platform classes.
        """
        attrs = {
            "uuid": self.uuidAction,
            "state_uuid": self.states.get("active", None),
            "room": self.room,
            "category": self.cat,
            "device_type": self.type,
            "platform": "loxone",
        }
        if self._locked_on is not None:
            attrs["locked_on"] = self._locked_on
        return attrs
