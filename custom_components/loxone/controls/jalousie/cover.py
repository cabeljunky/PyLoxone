"""Jalousie: the cover (LoxoneJalousie)."""

from __future__ import annotations

import random
from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    ATTR_TILT_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant

from ...core.const import SENDDOMAIN, SUPPORT_QUICK_SHADE, SUPPORT_SUN_AUTOMATION
from ...core.helpers import map_range
from ..base import ControlEntity
from . import ROOF_SHADE_TYPE, open_direction
from . import animation as jalousie_animation


class LoxoneJalousie(ControlEntity, CoverEntity):
    """Loxone Jalousie"""

    # Lock (output QI) and safety shutdown; infoText says what caused them.
    _locked: bool | None = None
    _safety_active: bool | None = None

    @property
    def _locked_uuid(self) -> str | None:
        return self.states.get("locked")

    @property
    def _safety_uuid(self) -> str | None:
        return self.states.get("safetyActive")

    # pylint: disable=no-self-use
    def __init__(self, control: dict, hass: HomeAssistant):
        super().__init__(control)
        self.hass = hass
        self.states = control.get("states") or {}

        # Automatic (sun automation) states per the structure file spec:
        # "autoActive" and "infoText". The previously read "autoState" /
        # "autoInfoText" are not in the spec and only kept as fallback, so
        # the sun automation no longer shows "off" for every blind.
        self._auto_state_uuid = self.states.get("autoActive") or self.states.get(
            "autoState"
        )
        self._auto_text_uuid = self.states.get("infoText") or self.states.get(
            "autoInfoText"
        )
        # Unknown until the first position event arrives.
        self._position = None
        self._position_loxone = -1
        self._tilt_position_loxone = 1
        self._target_position = None
        self._set_position = None
        self._set_tilt_position = None
        self._tilt_position = None
        self._requested_closing = True
        self._unsub_listener_cover = None
        self._unsub_listener_cover_tilt = None
        self._is_opening = False
        self._is_closing = False
        self._animation = 0
        self._is_automatic = False
        self._auto_text = ""
        self._auto_state = 0

        if "isAutomatic" in self.details:
            self._is_automatic = self.details["isAutomatic"]
        if "animation" in self.details:
            self._animation = self.details["animation"]

        self._closed = None

    @property
    def supported_features(self):
        """Flag supported features."""
        # SET_POSITION does not depend on a received position: HomeKit picks
        # the accessory type from the features it sees at startup.
        supported_features = (
            CoverEntityFeature.OPEN
            | CoverEntityFeature.CLOSE
            | CoverEntityFeature.STOP
            | CoverEntityFeature.SET_POSITION
        )

        if (
            self.current_cover_tilt_position is not None
            and self.device_class == CoverDeviceClass.BLIND
        ):
            supported_features |= (
                CoverEntityFeature.OPEN_TILT
                | CoverEntityFeature.CLOSE_TILT
                | CoverEntityFeature.SET_TILT_POSITION
                | SUPPORT_QUICK_SHADE
            )

        if self._is_automatic:
            supported_features |= SUPPORT_SUN_AUTOMATION

        return supported_features

    async def event_handler(self, e):
        position_uuid = self.states.get("position")
        shade_uuid = self.states.get("shadePosition")
        up_uuid = self.states.get("up")
        down_uuid = self.states.get("down")
        # targetPosition only exists for automatic-capable Jalousies:
        target_uuid = self.states.get("targetPosition")
        if (
            (position_uuid and position_uuid in e.data)
            or (shade_uuid and shade_uuid in e.data)
            or (up_uuid and up_uuid in e.data)
            or (down_uuid and down_uuid in e.data)
            or self._auto_text_uuid in e.data
            or self._auto_state_uuid in e.data
            or (self._is_automatic and target_uuid and target_uuid in e.data)
            or (self._locked_uuid and self._locked_uuid in e.data)
            or (self._safety_uuid and self._safety_uuid in e.data)
        ):
            if self._locked_uuid and self._locked_uuid in e.data:
                self._locked = bool(e.data[self._locked_uuid])
            if self._safety_uuid and self._safety_uuid in e.data:
                self._safety_active = bool(e.data[self._safety_uuid])

            if position_uuid and position_uuid in e.data:
                self._position_loxone = float(e.data[position_uuid]) * 100.0
                self._position = map_range(self._position_loxone, 0, 100, 100, 0)

                if self._position == 0:
                    self._closed = True
                else:
                    self._closed = False

            if shade_uuid and shade_uuid in e.data:
                self._tilt_position_loxone = (
                    float(e.data[shade_uuid]) * 100.0
                )
                self._tilt_position = map_range(
                    self._tilt_position_loxone, 0, 100, 100, 0
                )
            if self._is_automatic and target_uuid and target_uuid in e.data:
                target_position_loxone = (
                    float(e.data[target_uuid]) * 100.0
                )
                self._target_position = map_range(
                    target_position_loxone, 0, 100, 100, 0
                )

            if up_uuid and up_uuid in e.data:
                self._is_opening = e.data[up_uuid]

            if down_uuid and down_uuid in e.data:
                self._is_closing = e.data[down_uuid]

            if self._auto_text_uuid in e.data:
                self._auto_text = e.data[self._auto_text_uuid]

            if self._auto_state_uuid in e.data:
                self._auto_state = e.data[self._auto_state_uuid]

            self.schedule_update_ha_state()

    @property
    def should_poll(self):
        """No polling needed for a demo cover."""
        return False

    @property
    def current_cover_position(self):
        """Return the current position of the cover."""
        return self._position

    @property
    def current_cover_tilt_position(self):
        """Return the current tilt position of the cover."""
        if self.device_class == CoverDeviceClass.BLIND:
            return self._tilt_position
        return None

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

    @property
    def target_position(self):
        return self._target_position

    @property
    def device_class(self) -> CoverDeviceClass | None:
        """Return the class of this device, from component DEVICE_CLASSES."""
        if self.details.get("type") == ROOF_SHADE_TYPE:
            # Roof window shading (structure file: type 502).
            return CoverDeviceClass.SHADE
        if self.animation == 0:
            return CoverDeviceClass.BLIND
        if self.animation == 1:
            return CoverDeviceClass.SHUTTER
        elif self.animation in [2, 4, 5]:
            return CoverDeviceClass.CURTAIN
        elif self.animation == 3:
            return (
                CoverDeviceClass.SHUTTER
            )  # not supported in newer versions (Schlotterer Retrolux)
        elif self.animation == 6:
            return CoverDeviceClass.AWNING
        return None

    @property
    def animation(self):
        # Missing in some structure files: then no animation (None).
        return jalousie_animation(self.control)

    @property
    def is_automatic(self):
        return self._is_automatic

    @property
    def auto(self):
        if self._is_automatic and self._auto_state:
            return STATE_ON
        else:
            return STATE_OFF

    @property
    def is_sun_automation_enabled(self) -> bool | None:
        """Return if sun automation is enabled"""
        return self.auto

    @property
    def shade_postion_as_text(self):
        """Returns shade postionn as text"""
        if (
            self.current_cover_tilt_position == 100
            and self.current_cover_position is not None
            and self.current_cover_position < 10
        ):
            return "shading on"
        else:
            return " "

    @property
    def extra_state_attributes(self):
        """
        Return device specific state attributes.
        Implemented by platform classes.
        """
        device_att = {
            **self._attr_extra_state_attributes,
            "device_type": self.type,
            "current_position": self.current_cover_position,
            "current_shade_mode": self.shade_postion_as_text,
            "current_position_loxone_style": round(self._position_loxone, 0),
            # up (blinds, shutters), left / right (a curtain on one side), both_sides.
            "open_direction": open_direction(self.control),
        }
        if self._locked_uuid:
            device_att["locked"] = self._locked
        if self._safety_uuid:
            device_att["safety_active"] = self._safety_active
        if self._auto_text_uuid and (self._locked or self._safety_active):
            device_att["locked_reason"] = self._auto_text or None

        if self._is_automatic:
            device_att.update(
                {
                    "automatic_text": self._auto_text,
                    "auto_state": self.auto,
                    "is_sun_automation_enabled": self.is_sun_automation_enabled,
                    "target_position": self.target_position,
                }
            )

        return device_att

    def close_cover(self, **kwargs):
        """Close the cover."""
        if self._position == 0:
            return

        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="FullDown"))
        self.schedule_update_ha_state()

    def open_cover(self, **kwargs):
        """Open the cover."""
        if self._position == 100.0:
            return
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="FullUp"))
        self.schedule_update_ha_state()

    def stop_cover(self, **kwargs):
        """Stop the cover."""
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="stop"))

    def set_cover_position(self, **kwargs):
        """Return the current tilt position of the cover."""
        position = kwargs.get(ATTR_POSITION)
        mapped_pos = map_range(position, 0, 100, 100, 0)
        self.hass.bus.fire(
            SENDDOMAIN, dict(uuid=self.uuidAction, value=f"manualPosition/{mapped_pos}")
        )

    def open_cover_tilt(self, **kwargs):
        """Close the cover tilt."""
        position = 0.0 + random.uniform(0.000000001, 0.00900000)
        self.hass.bus.fire(
            SENDDOMAIN, dict(uuid=self.uuidAction, value=f"manualLamelle/{position}")
        )

    def stop_cover_tilt(self, **kwargs):
        """Stop the cover."""
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="stop"))

    def close_cover_tilt(self, **kwargs):
        """Close the cover tilt."""
        position = 100.0 + random.uniform(0.000000001, 0.00900000)
        self.hass.bus.fire(
            SENDDOMAIN, dict(uuid=self.uuidAction, value=f"manualLamelle/{position}")
        )

    def set_position_and_tilt(self, position: float, tilt_position: float) -> None:
        """``manualPosBlind/{position}/{slats}``: both at once (Home Assistant 100 = open / horizontal)."""
        pos = round(map_range(position, 0, 100, 100, 0), 1)
        slats = round(map_range(tilt_position, 0, 100, 100, 0), 1)
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value=f"manualPosBlind/{pos:g}/{slats:g}"))

    def set_cover_tilt_position(self, **kwargs):
        """Move the cover tilt to a specific position."""
        tilt_position = kwargs.get(ATTR_TILT_POSITION)
        mapped_pos = map_range(tilt_position, 0, 100, 100, 0)
        position = mapped_pos + random.uniform(0.000000001, 0.00900000)
        self.hass.bus.fire(
            SENDDOMAIN, dict(uuid=self.uuidAction, value=f"manualLamelle/{position}")
        )

    def enable_sun_automation(self, **kwargs):
        """Set sun automation."""
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="auto"))

    def disable_sun_automation(self, **kwargs):
        """Set sun automation."""
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="NoAuto"))

    def step(self, direction: str, action: str = "pulse") -> None:
        """The "up" (open) or "down" (close) input: pulse, on or off."""
        way = "up" if direction == "open" else "down"
        off = "UpOff" if way == "up" else "DownOff"
        command = {"pulse": f"{way}/pulse", "start": way, "stop": off}[action]
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value=command))

    def quick_shade(self, **kwargs: Any) -> None:
        """Set sun automation."""
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value="shade"))
