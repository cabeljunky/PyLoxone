"""AcControl: the climate entity (LoxoneAcControl). The actions are registered in climate.py."""

from __future__ import annotations

import json
import logging
from abc import ABC

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import ClimateEntityFeature, HVACMode

from ...core.entity import LoxoneEntity
from ...core.const import SENDDOMAIN
from ...core.helpers import get_or_create_device, temperature_unit_from_format

_LOGGER = logging.getLogger(__name__)


# AC control actions: name -> (schema, method of LoxoneAcControl).
AC_RENAME_COMMANDS = {"mode": "setmodename", "fan_speed": "setfanspeedname", "airflow": "setairflowname"}

# ------------------ AC CONTROL --------------------------------------------------------
class LoxoneAcControl(LoxoneEntity, ClimateEntity, ABC):
    """Representation of a ACControl Loxone device."""

    # msInfo.tempUnit, used when the format string has no unit.
    ms_temp_unit: int | None = None

    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.SWING_MODE
        | ClimateEntityFeature.TURN_OFF
        | ClimateEntityFeature.TURN_ON
    )

    def __init__(self, **kwargs):
        _LOGGER.debug(f"Input AcControl: {kwargs}")
        super().__init__(**kwargs)
        self.hass = kwargs["hass"]

        self._stateAttribUuids = kwargs["states"]
        self._stateAttribValues = {}
        self.type = "AcControl"
        self._attr_device_info = get_or_create_device(
            self.unique_id, self._attr_name, kwargs.get("type") or self.type, self.room
        )

    async def event_handler(self, event):
        # _LOGGER.debug(f"Climate Event data: {event.data}")
        update = False

        for key in set(self._stateAttribUuids.values()) & event.data.keys():
            self._stateAttribValues[key] = event.data[key]
            update = True

        if update:
            self.schedule_update_ha_state()

        # _LOGGER.debug(f"State attribs after event handling: {self._stateAttribValues}")

    def get_state_value(self, name):
        uuid = self._stateAttribUuids[name]
        return (
            self._stateAttribValues[uuid] if uuid in self._stateAttribValues else None
        )

    @property
    def extra_state_attributes(self):
        """Return device specific state attributes.

        Implemented by platform classes.
        """
        return {
            **self._attr_extra_state_attributes,
            "device_type": self.type,
        }

    @property
    def native_current_temperature(self):
        """Return the current temperature."""
        return self.get_state_value("temperature")

    # Compatibility aliases for Home Assistant < 2026.11, which has no native_* API.
    # HA 2026.11+ ignores these when native_* is present, so no deprecation warning.
    # Remove them once the minimum supported HA version is 2026.11 or newer
    # (see the supported-version statement in README.md).
    @property
    def temperature_unit(self):
        return self.native_temperature_unit

    @property
    def current_temperature(self):
        return self.native_current_temperature

    @property
    def target_temperature(self):
        return self.native_target_temperature

    def _send_ac(self, command: str) -> None:
        self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value=command))

    def start_pause(self, duration: int) -> None:
        """``startpause/{seconds}``."""
        self._send_ac(f"startpause/{duration}")

    def set_override(self, duration: int, mode: int = 0, fan_speed: int = 0, airflow: int = 0,
                     temperature: float = 0) -> None:
        """``setoverride/{s}/{mode}/{fanspeed}/{airflow}/{target}`` (15.1); 0 keeps a value."""
        self._send_ac(f"setoverride/{duration}/{mode}/{fan_speed}/{airflow}/{temperature:g}")

    def rename(self, kind: str, id: int, name: str) -> None:  # noqa: A002
        """``setmodename`` / ``setfanspeedname`` / ``setairflowname``: ``/{id}/{name}``."""
        self._send_ac(f"{AC_RENAME_COMMANDS[kind]}/{id}/{name.strip()}")

    def set_temperature(self, **kwargs):
        """Set new target temperature"""
        temp = kwargs.get("temperature")
        if temp is None:
            return
        self.hass.bus.fire(
            SENDDOMAIN,
            dict(
                uuid=self.uuidAction,
                value=f"setTarget/{temp}",
            ),
        )

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return hvac operation ie. heat, cool mode.

        Need to be one of HVAC_MODE_*.
        """
        if self.get_state_value("status"):
            if self.get_state_value("mode") == 2:
                return HVACMode.HEAT
            elif self.get_state_value("mode") == 3:
                return HVACMode.COOL
            elif self.get_state_value("mode") == 4:
                return HVACMode.DRY
            elif self.get_state_value("mode") == 5:
                return HVACMode.FAN_ONLY
            else:
                return HVACMode.AUTO
        return HVACMode.OFF

    def set_hvac_mode(self, hvac_mode):
        """Set new target hvac mode."""

        mode = 1
        match hvac_mode:
            case HVACMode.HEAT:
                mode = 2
            case HVACMode.COOL:
                mode = 3
            case HVACMode.DRY:
                mode = 4
            case HVACMode.FAN_ONLY:
                mode = 5

        self.hass.bus.fire(
            SENDDOMAIN,
            dict(
                uuid=self.uuidAction,
                value="off" if hvac_mode == HVACMode.OFF else "on",
            ),
        )

        self.hass.bus.fire(
            SENDDOMAIN,
            dict(
                uuid=self.uuidAction,
                value=f"setMode/{mode}",
            ),
        )

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Return the list of available hvac operation modes.

        Need to be a subset of HVAC_MODES.
        """
        return [
            HVACMode.OFF,
            HVACMode.HEAT,
            HVACMode.COOL,
            HVACMode.DRY,
            HVACMode.FAN_ONLY,
            HVACMode.AUTO,
        ]

    @property
    def native_temperature_unit(self) -> str:
        """Return the unit of measurement used by the platform."""
        # Was ``format.find("°")``, an index that is truthy for "%.1f°F"
        # too, so Fahrenheit controls were reported as Celsius.
        return temperature_unit_from_format(
            self.details.get("format"), self.ms_temp_unit, self.hass
        )

    @property
    def native_target_temperature(self) -> float | None:
        """Return the temperature we try to reach."""

        return self.get_state_value("targetTemperature")

    @property
    def target_temperature_step(self) -> float | None:
        """Return the supported step of target temperature."""
        return 0.5

    @property
    def fan_mode(self) -> str | None:
        """Return current fan mode."""

        if self.get_state_value("fanspeeds") is not None:
            modes = json.loads(self.get_state_value("fanspeeds"))

            for mode in modes:
                if self.get_state_value("fan") == mode["id"]:
                    return mode["name"]

        return "Auto"

    def set_fan_mode(self, fan_mode):
        """Set new target fan mode."""
        self.hass.bus.fire(
            SENDDOMAIN,
            dict(
                uuid=self.uuidAction,
                value=f'setFan/{next((o["id"] for o in json.loads(self.get_state_value("fanspeeds")) if o["name"] == fan_mode), None)}',
            ),
        )

    @property
    def fan_modes(self) -> list[str]:
        """Return the list of available hvac operation modes."""

        if self.get_state_value("fanspeeds") is not None:
            return [o["name"] for o in json.loads(self.get_state_value("fanspeeds"))]
        else:
            return None

    @property
    def swing_mode(self) -> str | None:
        """Return current swing mode."""

        if self.get_state_value("airflows") is not None:
            modes = json.loads(self.get_state_value("airflows"))

            for mode in modes:
                if self.get_state_value("ventMode") == mode["id"]:
                    return mode["name"]

        return "Auto"

    def set_swing_mode(self, swing_mode):
        """Set new target swing mode."""

        self.hass.bus.fire(
            SENDDOMAIN,
            dict(
                uuid=self.uuidAction,
                value=f'setAirDir/{next((o["id"] for o in json.loads(self.get_state_value("airflows")) if o["name"] == swing_mode), None)}',
            ),
        )

    @property
    def swing_modes(self) -> list[str]:
        """Return the list of available swing modes."""

        if self.get_state_value("airflows") is not None:
            return [o["name"] for o in json.loads(self.get_state_value("airflows"))]
        else:
            return None
