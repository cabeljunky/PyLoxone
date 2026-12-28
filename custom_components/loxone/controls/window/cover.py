"""Window: the cover (LoxoneWindow)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import ATTR_POSITION, CoverDeviceClass, CoverEntity, CoverEntityFeature
from homeassistant.core import HomeAssistant

from ...core.const import SENDDOMAIN, SUPPORT_SLIGHTLY_OPEN
from ..base import ControlEntity

# Structure File, Window, state "type" (since Miniserver 15.3):
# window type for the visualisation.
WINDOW_TYPES = {
    0: "tilt_top",
    1: "tilt_bottom",
    2: "tilt_left",
    3: "tilt_right",
    4: "sliding_left",
    5: "sliding_right",
}

def _window_type(raw: object) -> str | None:
    """Map a raw Loxone window type (state or details.type) to its name."""
    try:
        return WINDOW_TYPES.get(int(float(raw)))
    except (TypeError, ValueError):
        return None

class LoxoneWindow(ControlEntity, CoverEntity):
    # pylint: disable=no-self-use
    def __init__(self, control: dict, hass: HomeAssistant):
        super().__init__(control)
        self.hass = hass
        self.states = control.get("states") or {}
        self._position = None
        self._target_position = None
        # Unknown until the first position event arrives.
        self._closed = None
        self._direction = 0
        self._locked_reason = None
        # Real structures often carry the type only in details.type, without
        # the "type" state; the state (when present) overrides it.
        self._window_type = _window_type((getattr(self, "details", None) or {}).get("type"))

    async def event_handler(self, e):
        position_uuid = self.states.get("position")
        direction_uuid = self.states.get("direction")
        # Optional since Miniserver 11.3 - pre-11.3 structures omit it:
        target_uuid = self.states.get("targetPosition")
        # Text state: name of the input connected to "WP" while blocked.
        locked_uuid = self.states.get("lockedReason")
        # Optional since Miniserver 15.3:
        type_uuid = self.states.get("type")
        if any(
            uuid and uuid in e.data
            for uuid in (
                position_uuid,
                direction_uuid,
                target_uuid,
                locked_uuid,
                type_uuid,
            )
        ):
            if position_uuid and position_uuid in e.data:
                self._position = float(e.data[position_uuid]) * 100.0
                self._closed = self._position == 0

            if direction_uuid and direction_uuid in e.data:
                self._direction = e.data[direction_uuid]

            if target_uuid and target_uuid in e.data:
                target_position_loxone = float(e.data[target_uuid]) * 100.0
                self._target_position = target_position_loxone

            if locked_uuid and locked_uuid in e.data:
                reason = e.data[locked_uuid]
                self._locked_reason = str(reason) if reason else None

            if type_uuid and type_uuid in e.data:
                self._window_type = _window_type(e.data[type_uuid])

            self.schedule_update_ha_state()

    @property
    def supported_features(self):
        """Flag supported features.

        Spec (Structure File, Window): fullopen, fullclose, moveToPosition
        and slightlyOpen are unversioned; stop exists since 11.3 and has a
        fallback for older structures (see stop_cover).
        """
        return (
            CoverEntityFeature.OPEN
            | CoverEntityFeature.CLOSE
            | CoverEntityFeature.STOP
            | CoverEntityFeature.SET_POSITION
            | SUPPORT_SLIGHTLY_OPEN
        )

    @property
    def current_cover_position(self):
        """Return current position of cover.

        None is unknown, 0 is closed, 100 is fully open.
        """
        return self._position

    @property
    def target_position(self):
        return self._target_position

    @property
    def locked_reason(self):
        """Why the window is blocked (input on "WP"), None if not blocked."""
        return self._locked_reason

    @property
    def window_type(self):
        """Window type for the visualisation (MS >= 15.3), None if unknown."""
        return self._window_type

    @property
    def extra_state_attributes(self):
        """
        Return device specific state attributes.
        Implemented by platform classes.
        """
        device_att = {
            **self._attr_extra_state_attributes,
            "device_type": self.type,
            "target_position": self.target_position,
            "locked": self._locked_reason is not None,
            "locked_reason": self._locked_reason,
            "window_type": self._window_type,
        }
        return device_att

    @property
    def device_class(self):
        """Return the class of this device, from component DEVICE_CLASSES."""
        return CoverDeviceClass.WINDOW

    @property
    def is_closing(self):
        """Return if the cover is closing."""
        if self._direction == -1:
            return True
        return False

    @property
    def is_opening(self):
        """Return if the cover is opening."""
        if self._direction == 1:
            return True
        return False

    @property
    def is_closed(self):
        return self._closed

    def open_cover(self, **kwargs: Any) -> None:
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="fullopen"))

    def close_cover(self, **kwargs: Any) -> None:
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="fullclose"))

    def stop_cover(self, **kwargs):
        """Stop the cover movement.

        Spec (Structure File, Window): an explicit `stop` command exists
        since Miniserver 11.3. Every structure carrying a `targetPosition`
        state is treated as >= 11.3 and gets the real stop; older
        structures keep the previous fullopen/fullclose heuristic, which
        was the only behaviour before.
        """
        if self.states.get("targetPosition") is not None or getattr(
            self, "_target_position", None
        ) is not None:
            # targetPosition exists -> MS >= 11.3 -> 'stop' is available
            self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="stop"))
            self.schedule_update_ha_state()
            return
        # Fallback (MS < 11.3, no targetPosition state): old heuristic
        if self.is_closing:
            self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="fullopen"))
        elif self.is_opening:
            self.hass.bus.fire(
                SENDDOMAIN, dict(uuid=self.uuidAction, value="fullclose")
            )

    def set_cover_position(self, **kwargs):
        """Return the current tilt position of the cover."""
        position = kwargs.get(ATTR_POSITION)
        self.hass.bus.fire(
            SENDDOMAIN,
            dict(uuid=self.uuidAction, value="moveToPosition/{}".format(position)),
        )

    def step(self, direction: str, action: str = "pulse") -> None:
        """A tap starts and stops at once."""
        states = {"pulse": ("on", "off"), "start": ("on",), "stop": ("off",)}[action]
        for state in states:
            self.hass.bus.fire(
                SENDDOMAIN, dict(uuid=self.uuidAction, value=f"{direction}/{state}")
            )

    def slightly_open(self, **kwargs: Any) -> None:
        """Move the window to its partially open position (spec: slightlyOpen/)."""
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="slightlyOpen/"))
