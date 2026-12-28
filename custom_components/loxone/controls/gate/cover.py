"""Entity classes, moved from cover.py."""

from __future__ import annotations

from homeassistant.components.cover import CoverDeviceClass, CoverEntity, CoverEntityFeature
from homeassistant.core import HomeAssistant
from ...const import SENDDOMAIN
from ..base import ControlEntity


class LoxoneGate(ControlEntity, CoverEntity):
    """Loxone Gate"""

    def __init__(self, control: dict, hass: HomeAssistant):
        super().__init__(control)
        self.hass = hass
        self.states = control.get("states") or {}
        self._position_uuid = self.states.get("position")
        self._state_uuid = self.states.get("active")
        self._position = None
        self._is_opening = False
        self._is_closing = False

        # Unknown until the first position event arrives.
        self._closed = None

    @property
    def supported_features(self):
        """Flag supported features."""
        return (
            CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
        )

    @property
    def should_poll(self):
        """No polling needed for a demo cover."""
        return False

    @property
    def device_class(self):
        """Return the class of this device, from component DEVICE_CLASSES."""
        if self.animation == 0:
            return CoverDeviceClass.GARAGE
        elif self.animation in [1, 2, 3]:
            return CoverDeviceClass.GATE
        elif self.animation in [4, 5]:
            return CoverDeviceClass.DOOR
        return self.type

    @property
    def animation(self):
        return self.details["animation"]

    @property
    def current_cover_position(self):
        """Return the current position of the cover."""
        return self._position

    @property
    def is_closed(self):
        """Return if the cover is closed."""
        return self._closed

    @property
    def is_closing(self):
        """Return if the cover is closing."""
        return self._is_closing

    @property
    def is_opening(self):
        """Return if the cover is opening."""
        return self._is_opening

    def open_cover(self, **kwargs):
        """Open the cover."""
        if self._position == 100.0:
            return
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="open"))
        self.schedule_update_ha_state()

    def close_cover(self, **kwargs):
        """Close the cover."""
        if self._position == 0:
            return
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="close"))
        self.schedule_update_ha_state()

    def stop_cover(self, **kwargs):
        """Stop the cover.

        Spec (Structure File, Gate): the unversioned `stop` command stops a
        moving gate. The previous heuristic sent `open`/`close` depending on
        the movement direction, which parked the gate at the opposite end
        position instead of stopping in between.
        """
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="stop"))
        self.schedule_update_ha_state()

    async def event_handler(self, event):
        position_uuid = self.states.get("position")
        if (
            (position_uuid and position_uuid in event.data)
            or self._state_uuid in event.data
        ):
            if position_uuid and position_uuid in event.data:
                self._position = float(event.data[position_uuid]) * 100.0
                if self._position == 0:
                    self._closed = True
                else:
                    self._closed = False

            if self._state_uuid in event.data:
                self._is_closing = False
                self._is_opening = False

                if event.data[self._state_uuid] == -1:
                    self._is_closing = True
                elif event.data[self._state_uuid] == 1:
                    self._is_opening = True
            self.schedule_update_ha_state()

    @property
    def extra_state_attributes(self):
        """Return device specific state attributes.

        Implemented by platform classes.
        """
        return {
            **self._attr_extra_state_attributes,
            "device_type": self.type,
        }
