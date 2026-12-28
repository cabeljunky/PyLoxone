"""Intercom (V1): the switches of its sub-controls (LoxoneIntercomSubControl)."""

from __future__ import annotations

from ...core.const import SENDDOMAIN
from ..switch.switch import LoxoneSwitch


class LoxoneIntercomSubControl(LoxoneSwitch):
    """An output of an Intercom (V1). Its device has the output's own type
    and sits below the Intercom's device (structure file "Intercom",
    Sub-Controls: outputs of type Pushbutton)."""

    def __init__(self, control: dict):
        super().__init__(control, model=control.get("type") or "IntercomSubControl")

        self.type = "IntercomSubControl"

    def turn_on(self, **kwargs):
        """Turn the switch on."""
        if not self._attr_is_on:
            self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="on"))
            self._attr_is_on = True
            self.schedule_update_ha_state()

    @property
    def extra_state_attributes(self):
        """Return device specific state attributes.

        Implemented by platform classes.
        """
        return {
            "uuid": self.uuidAction,
            "state_uuid": self.states.get("active"),
            "room": self.room,
            "category": self.cat,
            "device_type": self.type,
            "platform": "loxone",
        }
