"""IRoomController (V1): the climate entity (LoxoneRoomController)."""

from __future__ import annotations

import logging
from abc import ABC

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import ClimateEntityFeature, HVACAction, HVACMode

from ...core.entity import LoxoneEntity
from ...core.const import CONF_HVAC_AUTO_MODE, SENDDOMAIN
from ...core.helpers import _celsius_to, get_or_create_device, temperature_unit_from_format

_LOGGER = logging.getLogger(__name__)


# IRoomController v1 ``manualMode``: what overrides the schedule.
IRC_MANUAL_MODES = {0: "off", 1: "comfort", 2: "economy", 3: "timer", 4: "presence"}

# IRoomController (legacy, V1) per the structure file spec. "mode" state and
# command: 0 = automatic (by heating/cooling period), 1/2 = automatic,
# currently heating/cooling (state only, not selectable), 3/4 = automatic
# heating/cooling, 5/6 = manual heating/cooling. There is no "off" mode:
# service mode 1 switches heating and cooling off.
IRC_MODE_TO_HVAC = {
    0: HVACMode.AUTO,
    1: HVACMode.AUTO,
    2: HVACMode.AUTO,
    3: HVACMode.HEAT,
    4: HVACMode.COOL,
    5: HVACMode.HEAT,
    6: HVACMode.COOL,
}

IRC_HVAC_TO_MODE = {HVACMode.AUTO: 0, HVACMode.HEAT: 3, HVACMode.COOL: 4}

IRC_COOLING_MODES = (2, 4, 6)

# Structure file (IRoomController): command ``service/{0-4}`` and state
# ``serviceMode`` 0 = off, 1 = heating and cooling off. ``service/0`` therefore
# turns the service mode off, i.e. back to normal automatic operation.
IRC_SERVICE_NORMAL = 0

IRC_SERVICE_HEATING_COOLING_OFF = 1

# details.restrictedToMode: 1 = cooling only, 2 = heating only
IRC_RESTRICTED_COOLING_ONLY = 1

IRC_RESTRICTED_HEATING_ONLY = 2

def _irc_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None

class LoxoneRoomController(LoxoneEntity, ClimateEntity, ABC):
    """Loxone room controller (legacy, non-V2)"""

    # msInfo.tempUnit, used when the format string has no unit.
    ms_temp_unit: int | None = None

    def __init__(self, **kwargs):
        # Add room name to entity name for better identification in HomeKit
        if "room" in kwargs and kwargs["room"]:
            kwargs["name"] = f"{kwargs['room']} Climate"

        super().__init__(**kwargs)
        self.hass = kwargs["hass"]
        self._autoMode = kwargs[CONF_HVAC_AUTO_MODE]
        self._stateAttribUuids = kwargs["states"]
        self._stateAttribValues = {}
        self.type = "RoomController"

        # Set supported features
        self._attr_supported_features = (
            ClimateEntityFeature.TARGET_TEMPERATURE
            | ClimateEntityFeature.TURN_OFF
            | ClimateEntityFeature.TURN_ON
        )

        # Flatten UUID values - some might be lists (e.g., "temperatures")
        self._all_uuids = set()
        for value in self._stateAttribUuids.values():
            if isinstance(value, list):
                self._all_uuids.update(value)
            else:
                self._all_uuids.add(value)

        # Device model: the structure file type (IRoomController).
        self._attr_device_info = get_or_create_device(
            self.unique_id, self._attr_name, kwargs.get("type") or "IRoomController", self.room
        )

    async def event_handler(self, event):
        update = False

        for key in self._all_uuids & event.data.keys():
            self._stateAttribValues[key] = event.data[key]
            update = True

        if update:
            self.async_write_ha_state()

    def get_state_value(self, name):
        uuid = self._stateAttribUuids.get(name)
        if isinstance(uuid, list):
            # For "temperatures" which is a list of UUIDs
            return [
                self._stateAttribValues.get(u)
                for u in uuid
                if u in self._stateAttribValues
            ]
        return (
            self._stateAttribValues[uuid]
            if uuid and uuid in self._stateAttribValues
            else None
        )

    @property
    def extra_state_attributes(self):
        """Return device specific state attributes."""
        return {
            **self._attr_extra_state_attributes,
            "mode": self.get_state_value("mode"),
            "override": self.get_state_value("override"),
            "open_window": self.get_state_value("openWindow"),
            "curr_heat_temp_ix": self.get_state_value("currHeatTempIx"),
            "curr_cool_temp_ix": self.get_state_value("currCoolTempIx"),
            # The other v1 states of the spec, as they come.
            "override_total": self.get_state_value("overrideTotal"),
            "manual_mode": IRC_MANUAL_MODES.get(_irc_int(self.get_state_value("manualMode"))),
            "error": self.get_state_value("error"),
            "outputs_stopped": self.get_state_value("stop"),
            "temperatures": self.get_state_value("temperatures"),
        }

    @property
    def native_current_temperature(self):
        """Return the current temperature."""
        return self.get_state_value("tempActual")

    @property
    def native_target_temperature(self) -> float | None:
        """Return the temperature we try to reach."""
        return self.get_state_value("tempTarget")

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

    def set_temperature(self, **kwargs):
        """Set new target temperature"""
        temp = kwargs.get("temperature")
        if temp is None:
            return

        # ``settemp/{temperature id}/{value}`` changes the temperature the
        # controller currently uses: the cooling index in the cooling modes
        # (2, 4, 6), otherwise the heating index.
        mode = _irc_int(self.get_state_value("mode"))

        temp_idx = self.get_state_value("currHeatTempIx")
        if mode in IRC_COOLING_MODES:
            cool_idx = self.get_state_value("currCoolTempIx")
            if cool_idx is not None:
                temp_idx = cool_idx

        if temp_idx is not None:
            self.hass.bus.fire(
                SENDDOMAIN,
                dict(
                    uuid=self.uuidAction,
                    value=f"settemp/{int(temp_idx)}/{temp}",
                ),
            )
            self.schedule_update_ha_state()

    @property
    def hvac_action(self) -> HVACAction | None:
        """Return the current HVAC action (heating, cooling)."""
        valve_heat = self.get_state_value("valveHeat")
        valve_cool = self.get_state_value("valveCool")

        if valve_heat and valve_heat > 0:
            return HVACAction.HEATING
        elif valve_cool and valve_cool > 0:
            return HVACAction.COOLING

        if self.get_state_value("isPreparing") == 1:
            return HVACAction.PREHEATING

        return HVACAction.IDLE

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return hvac operation mode (see ``IRC_MODE_TO_HVAC``)."""
        if (
            _irc_int(self.get_state_value("serviceMode"))
            == IRC_SERVICE_HEATING_COOLING_OFF
        ):
            return HVACMode.OFF
        return IRC_MODE_TO_HVAC.get(_irc_int(self.get_state_value("mode")))

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Return the list of available hvac operation modes."""
        restricted = _irc_int(self.details.get("restrictedToMode"))
        modes = [HVACMode.OFF, HVACMode.AUTO]
        if restricted != IRC_RESTRICTED_COOLING_ONLY:
            modes.append(HVACMode.HEAT)
        if restricted != IRC_RESTRICTED_HEATING_ONLY:
            modes.append(HVACMode.COOL)
        return modes

    @property
    def native_temperature_unit(self) -> str:
        """Return the unit of measurement used by the platform."""
        return temperature_unit_from_format(
            self.details.get("format"), self.ms_temp_unit, self.hass
        )

    @property
    def target_temperature_step(self) -> float | None:
        """Return the supported step of target temperature."""
        return 0.5

    @property
    def min_temp(self) -> float:
        """Return the minimum temperature (7 °C in the entity's unit)."""
        return _celsius_to(7.0, self.temperature_unit)

    @property
    def max_temp(self) -> float:
        """Return the maximum temperature (35 °C in the entity's unit)."""
        return _celsius_to(35.0, self.temperature_unit)

    def set_hvac_mode(self, hvac_mode: str):
        """Set new target hvac mode.

        OFF switches heating and cooling off with service mode 1 (the
        controller has no "off" mode); any other mode leaves that service
        mode first and then selects ``mode/{n}``.
        """
        def send(value: str) -> None:
            self.hass.bus.fire(SENDDOMAIN, dict(uuid=self.uuidAction, value=value))

        if hvac_mode == HVACMode.OFF:
            send(f"service/{IRC_SERVICE_HEATING_COOLING_OFF}")
        else:
            target_mode = IRC_HVAC_TO_MODE.get(hvac_mode)
            if target_mode is None:
                _LOGGER.warning("%s: unsupported hvac mode %s", self._attr_name, hvac_mode)
                return
            if (
                _irc_int(self.get_state_value("serviceMode"))
                == IRC_SERVICE_HEATING_COOLING_OFF
            ):
                send(f"service/{IRC_SERVICE_NORMAL}")
            send(f"mode/{target_mode}")

        self.schedule_update_ha_state()
