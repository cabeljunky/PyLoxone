"""IRoomControllerV2: the climate entity (LoxoneRoomControllerV2) and its operating modes. The actions are in actions.py."""

from __future__ import annotations

import json
from abc import ABC
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import ClimateEntityFeature, HVACAction, HVACMode
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from ...core.entity import LoxoneEntity
from ...core.const import (
    CLIMATE_DEMAND_KEY,
    CLIMATE_EVENT,
    CONF_HVAC_AUTO_MODE,
    CONF_IRC_OVERRIDE_HOURS,
    CONF_IRC_SETPOINT_MODE,
    DEFAULT_IRC_OVERRIDE_HOURS,
    DEFAULT_IRC_SETPOINT_MODE,
    IRC_SETPOINT_MANUAL_OVERRIDE,
    PRESET_PAUSED_WINDOW,
    PRESET_SCHEDULE,
    SENDDOMAIN,
)
from ...core.helpers import _celsius_to, get_or_create_device, temperature_unit_from_format
from .actions import IRC_OVERRIDE_MANUAL_MODE_ID, LOXONE_EPOCH, RoomControllerActionsMixin
from ...core.const import DOMAIN

OPMODETOLOXONE = {
    HVACMode.HEAT_COOL: 3,
    HVACMode.HEAT: 4,
    HVACMode.COOL: 5,
    HVACMode.OFF: -1,
}

class ActiveMode(Enum):
    ECONOMY = 0
    COMFORT = 1
    BUILDING_PROTECT = 2
    MANUAL = 3
    OFF = 4
    FIXED = 14
    FIXED_DYNAMIC = 112

@dataclass
class ActiveState:
    mode: ActiveMode
    value: float

    @classmethod
    def from_raw(cls, raw_value: float) -> ActiveState:
        base_value = raw_value if raw_value < 112 else ActiveMode.FIXED_DYNAMIC.value
        dynamic_value = 0 if raw_value < 112 else (raw_value - 112) / 2560.0
        mode = ActiveMode(base_value)
        return cls(mode=mode, value=dynamic_value)

class OperatingMode(Enum):
    OFF = (-1, HVACMode.OFF)
    AUTO_HEAT_COOL = (0, HVACMode.AUTO)
    AUTO_HEAT = (1, HVACMode.HEAT)
    AUTO_COOL = (2, HVACMode.COOL)
    MANUAL_HEAT_COOL = (3, HVACMode.HEAT_COOL)
    MANUAL_HEAT = (4, HVACMode.HEAT)
    MANUAL_COOL = (5, HVACMode.COOL)

    @classmethod
    def from_mode(cls, mode: float):
        """Returns the OperatingMode matching the given integer value."""
        for member in cls:
            if member.value[0] == mode:
                return member
        raise ValueError(f"{mode} is not a valid number for {cls.__name__}")

AUTO_OPERATING_MODES = (
    OperatingMode.AUTO_HEAT_COOL,
    OperatingMode.AUTO_HEAT,
    OperatingMode.AUTO_COOL,
)

def override_end_from_entries(raw) -> datetime | None:
    """Return the end (UTC, aware) of the running manual override timer.

    The state ``overrideEntries`` is a JSON list, e.g.
    ``[{"start": 565296777, "end": 565298575, "reason": 11, "isTimer": true}]``
    with seconds since 2009-01-01 UTC. Entries without a timer (``isTimer``
    false, end 0) are ignored. Returns None if there is no running timer.
    """
    if not isinstance(raw, str) or not raw:
        return None
    try:
        entries = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(entries, list):
        return None
    ends = [
        entry["end"]
        for entry in entries
        if isinstance(entry, dict)
        and entry.get("isTimer") is True
        and isinstance(entry.get("end"), (int, float))
        and entry["end"] > 0
    ]
    if not ends:
        return None
    return datetime(2009, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=max(ends))

# The Miniserver counts ``until`` in whole seconds; shorter overrides make no sense.
MIN_OVERRIDE_DURATION = timedelta(minutes=1)

# Longer holds are refused: the service is meant for short, deliberate overrides.
MAX_OVERRIDE_DURATION = timedelta(hours=24)

class LoxoneRoomControllerV2(RoomControllerActionsMixin, LoxoneEntity, ClimateEntity, ABC):
    """Loxone room controller V2 with demand tracking and dynamic capabilities."""

    # msInfo.tempUnit, used when the format string has no unit.
    ms_temp_unit: int | None = None

    _attr_translation_key = "room_controller_v2"
    _setpoint_mode = DEFAULT_IRC_SETPOINT_MODE
    _override_hours = DEFAULT_IRC_OVERRIDE_HOURS

    @property
    def min_temp(self) -> float:
        """Return the minimum temperature (5 °C in the entity's unit)."""
        return _celsius_to(5.0, self.temperature_unit)

    @property
    def max_temp(self) -> float:
        """Return the maximum temperature (40 °C in the entity's unit)."""
        return _celsius_to(40.0, self.temperature_unit)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.hass = kwargs["hass"]
        self._autoMode = kwargs[CONF_HVAC_AUTO_MODE]
        self._states = kwargs["states"]
        self._states_reversed = { value: key for key, value in self._states.items() }
        self._state_attr_values = {}
        self.operating_mode = OperatingMode.OFF
        self.active_state = ActiveState.from_raw(ActiveMode.OFF.value)
        self.type = "RoomControllerV2"
        self._single_comfort_temp = kwargs["details"].get("singleComfortTemperature", False)
        self._demand = 0
        self._setpoint_mode = kwargs.get(CONF_IRC_SETPOINT_MODE, DEFAULT_IRC_SETPOINT_MODE)
        self._override_hours = kwargs.get(CONF_IRC_OVERRIDE_HOURS, DEFAULT_IRC_OVERRIDE_HOURS)

        # Copy mode list to avoid mutating shared kwargs data
        self._modeList = list(kwargs["details"]["timerModes"])
        self._modeList.append({"id": "stop", "name": PRESET_SCHEDULE})

        # Determine heating/cooling capabilities from bitmask
        possible_capabilities = kwargs["details"].get("possibleCapabilities", 3)
        heat_possible = possible_capabilities & 1
        cool_possible = possible_capabilities & 2
        self._range_possible = bool(heat_possible and cool_possible)

        self._attr_device_info = get_or_create_device(
            self.unique_id, self._attr_name, kwargs.get("type") or self.type, self.room
        )

    async def async_added_to_hass(self):
        """Register event listener once entity is added to HA."""
        await super().async_added_to_hass()
        unsub = self.hass.bus.async_listen(CLIMATE_EVENT, self.climate_handler)
        self.async_on_remove(unsub)
        # The ClimateController fires only on change, so an event sent before
        # this listener existed is lost: pick up the last known demand.
        known = self.hass.data.get(CLIMATE_DEMAND_KEY, {}).get(self.uuidAction)
        if known is not None:
            self._demand = known

    @property
    def supported_features(self) -> ClimateEntityFeature:
        """Return supported features based on device capabilities."""
        op_mode = self.operating_mode
        if op_mode is OperatingMode.OFF:
            return ClimateEntityFeature.TURN_ON

        features = (
            ClimateEntityFeature.PRESET_MODE
            | ClimateEntityFeature.TARGET_TEMPERATURE
            | ClimateEntityFeature.TURN_OFF
            | ClimateEntityFeature.TURN_ON
        )

        active_mode = self.active_mode
        is_dual = op_mode in (OperatingMode.AUTO_HEAT_COOL, OperatingMode.MANUAL_HEAT_COOL)
        is_fixed = active_mode in (ActiveMode.FIXED_DYNAMIC, ActiveMode.FIXED)
        if not is_fixed and self._range_possible and not self._single_comfort_temp and is_dual:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE_RANGE

        return features

    def climate_handler(self, event):
        """Handle climate demand events from ClimateController."""
        if event.data.get("uuid") == self.uuidAction:
            demand = event.data.get("value", 0)
            if demand != getattr(self, "_demand", None):
                self._demand = demand
                self.schedule_update_ha_state()

    def get_mode_from_id(self, mode_id):
        for mode in self._modeList:
            if mode["id"] == mode_id:
                return mode["name"]

    async def event_handler(self, event):
        update = False

        for key in set(self._states.values()) & event.data.keys():
            val = event.data[key]
            self._state_attr_values[key] = val
            if self._states_reversed[key] == "operatingMode":
                self.operating_mode = OperatingMode.from_mode(val)
            elif self._states_reversed[key] == "activeMode":
                self.active_state = ActiveState.from_raw(val)
            update = True

        if update:
            self.schedule_update_ha_state()

    def get_state_value(self, name, default=None):
        uuid = self._states.get(name)
        if uuid is None:
            return default
        return self._state_attr_values.get(uuid, default)

    def _override_until_local(self) -> str | None:
        """Return the end of a running override timer in local time, or None."""
        end = override_end_from_entries(self.get_state_value("overrideEntries"))
        return dt_util.as_local(end).isoformat() if end else None

    @property
    def extra_state_attributes(self):
        """Return device specific state attributes."""
        # extra = {}
        # for key in set(self._states.keys()):
        #     extra[key] = self.get_state_value(key)
        attrs = {
            **self._attr_extra_state_attributes,
            "is_overridden": self.is_overridden,
            "override_until": self._override_until_local(),
            "demand": self._demand,
            "operating_mode": self.get_state_value("operatingMode"),
            "active_mode": self.get_state_value("activeMode"),
            "current_mode": self.get_state_value("currentMode"),
            "op_mode": self.operating_mode,
            "active_state": self.active_state,
            # "possible": self.details.get("possibleCapabilities", 3),
            # "single_comfort": self._single_comfort_temp,
            # "range_possible": self._range_possible,
            # "mode_list": self._modeList,
            # **extra,
        }
        # CO2 in ppm, only added if the controller delivers a valid value
        # (controllers without a CO2 sensor deliver no meaningful value).
        co2 = self._positive_value("co2", 10000)
        if co2 is not None:
            attrs["co2"] = co2
        co2_target = self._positive_value("co2Target", 10000)
        if co2_target is not None:
            attrs["co2_target"] = co2_target
        # The controller's temperature settings, read only. The offsets are
        # relative to the comfort temperatures (economy mode).
        for attribute, state in (
            ("comfort_temperature", "comfortTemperature"),
            ("comfort_temperature_cool", "comfortTemperatureCool"),
            ("absent_min_offset", "absentMinOffset"),
            ("absent_max_offset", "absentMaxOffset"),
            ("frost_protect_temperature", "frostProtectTemperature"),
            ("heat_protect_temperature", "heatProtectTemperature"),
            # Shading starts above these (set with shading_cooling /
            # shading_heating), the tolerance since 15.1 (comfort_tolerance).
            ("shading_cool_temperature", "shadingCoolTemp"),
            ("shading_heat_temperature", "shadingHeatTemp"),
            ("comfort_tolerance", "comfortTolerance"),
            # Offset to the planned target forced by a heating or cooling source.
            ("excess_energy_temp_offset", "excessEnergyTempOffset"),
        ):
            # Missing on some firmware, e.g. comfortTemperatureCool before 12.1.
            try:
                attrs[attribute] = float(self.get_state_value(state))
            except (TypeError, ValueError):
                pass
        # Spec: "Status of shading output".
        shading = self.get_state_value("shadingOut")
        if shading is not None:
            attrs["shading_out"] = bool(shading)
        return attrs

    def _positive_value(self, name, maximum):
        """Return a state as float, or None if missing, invalid, 0 or above maximum.

        A missing sensor input delivers no meaningful value (0 or nothing at all).
        Values above the maximum are no plausible room values but transmission errors.
        """
        value = self.get_state_value(name)
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return value if 0 < value <= maximum else None

    @property
    def is_overridden(self) -> bool:
        return self.get_state_value("overrideReason", 0) > 0

    @property
    def active_mode(self) -> ActiveMode:
        return self.active_state.mode

    @property
    def native_temperature_unit(self) -> str:
        """Return the unit of measurement used by the platform."""
        # The Loxone Config app allows the designer to set an arbitrary
        # format string for the room controller's input temperature sensor.
        # We assume that the format string contains the unit of temperature;
        # if not, the Miniserver's msInfo.tempUnit is used.
        return temperature_unit_from_format(
            self.details.get("format"), self.ms_temp_unit, self.hass
        )

    @property
    def native_current_temperature(self):
        """Return the current temperature."""
        return self.get_state_value("tempActual")

    @property
    def current_humidity(self) -> float | None:
        """Return the current humidity (state humidityActual)."""
        return self._positive_value("humidityActual", 100)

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

    @property
    def target_temperature_high(self):
        return self.native_target_temperature_high

    @property
    def target_temperature_low(self):
        return self.native_target_temperature_low

    def set_temperature(self, **kwargs):
        """Set new target temperature."""
        op_mode = self.operating_mode
        active_mode = self.active_mode
        is_fixed = active_mode in (ActiveMode.FIXED_DYNAMIC, ActiveMode.FIXED)

        if (
            self._setpoint_mode == IRC_SETPOINT_MANUAL_OVERRIDE
            and "temperature" in kwargs
            and op_mode in AUTO_OPERATING_MODES
            and not is_fixed
        ):
            # Option "manual override": start (or replace) the manual
            # override timer with the requested temperature, as the
            # Loxone app's fixed temperature and voice bridges do. Also
            # used while such an override is already running (activeMode
            # 3 in an automatic operating mode), so a new temperature
            # replaces it instead of changing the manual temperature
            # parameter.
            self.hass.bus.fire(
                SENDDOMAIN,
                dict(uuid=self.uuidAction, value=self._manual_override_command(kwargs["temperature"])),
            )
            self.schedule_update_ha_state()
            return

        if is_fixed or active_mode == ActiveMode.MANUAL or op_mode in (OperatingMode.MANUAL_COOL, OperatingMode.MANUAL_HEAT) or (op_mode is OperatingMode.MANUAL_HEAT_COOL and not self._range_possible):
            # Manual mode — set manual temperature directly
            if "temperature" in kwargs:
                self.hass.bus.fire(
                    SENDDOMAIN,
                    dict(
                        uuid=self.uuidAction,
                        value=f'setManualTemperature/{kwargs["temperature"]}',
                    ),
                )
        elif not is_fixed and self._range_possible and op_mode in (OperatingMode.AUTO_HEAT_COOL, OperatingMode.MANUAL_HEAT_COOL):
            active = self.active_mode
            if "target_temp_high" in kwargs:
                comfort_cool = self.get_state_value("comfortTemperatureCool")
                if comfort_cool is not None:
                    new_temp = kwargs["target_temp_high"]
                    if active == ActiveMode.ECONOMY:
                        new_temp = new_temp - comfort_cool
                        new_temp = new_temp if new_temp >= 0.5 else 0.5
                        absent = self.get_state_value("absentMaxOffset")
                        if new_temp != absent:
                            self.hass.bus.fire(
                                SENDDOMAIN,
                                dict(uuid=self.uuidAction, value=f"setAbsentMaxTemperature/{new_temp}"),
                            )
                    elif active == ActiveMode.COMFORT:
                        if new_temp != comfort_cool:
                            self.hass.bus.fire(
                                SENDDOMAIN,
                                dict(uuid=self.uuidAction, value=f"setComfortTemperatureCool/{new_temp}"),
                            )
                    elif active == ActiveMode.BUILDING_PROTECT:
                        # UNDOCUMENTED: setecoplusmaxtemperature is not in
                        # the structure file, but the Miniserver accepts
                        # it - see _send_building_protect_temperature.
                        self._send_building_protect_temperature(
                            "setecoplusmaxtemperature", "heatProtectTemperature", new_temp
                        )
            if "target_temp_low" in kwargs:
                comfort_heat = self.get_state_value("comfortTemperature")
                if comfort_heat is not None:
                    new_temp = kwargs["target_temp_low"]
                    if active == ActiveMode.ECONOMY:
                        new_temp = comfort_heat - new_temp
                        new_temp = new_temp if new_temp >= 0.5 else 0.5
                        absent = self.get_state_value("absentMinOffset")
                        if new_temp != absent:
                            self.hass.bus.fire(
                                SENDDOMAIN,
                                dict(uuid=self.uuidAction, value=f"setAbsentMinTemperature/{new_temp}"),
                            )
                    elif active == ActiveMode.COMFORT:
                        if new_temp != comfort_heat:
                            self.hass.bus.fire(
                                SENDDOMAIN,
                                dict(uuid=self.uuidAction, value=f"setComfortTemperature/{new_temp}"),
                            )
                    elif active == ActiveMode.BUILDING_PROTECT:
                        # UNDOCUMENTED: setecoplusmintemperature is not in
                        # the structure file, but the Miniserver accepts
                        # it - see _send_building_protect_temperature.
                        self._send_building_protect_temperature(
                            "setecoplusmintemperature", "frostProtectTemperature", new_temp
                        )
        else:
            # Auto/single target — temporarily adopt the comfort temperature
            if "temperature" in kwargs:
                if active_mode == ActiveMode.FIXED_DYNAMIC:
                    self.hass.bus.fire(
                        SENDDOMAIN,
                        dict(uuid=self.uuidAction, value=f"override/{(kwargs["temperature"] * 2560) + 112}//{kwargs["temperature"]}"),
                    )
                else:
                    # The Miniserver takes the argument of
                    # ``setComfortModeTemp`` as the new
                    # comfortTemperatureOffset, not as an absolute
                    # temperature: sending 24.5 with a comfort temperature
                    # of 24 °C results in a target of 48.5 °C (issue #544).
                    # So send the current offset shifted by the requested
                    # change of the target temperature.
                    new_offset = self._comfort_offset_for(kwargs["temperature"])
                    if new_offset is not None:
                        self.hass.bus.fire(
                            SENDDOMAIN,
                            dict(uuid=self.uuidAction, value=f"setComfortModeTemp/{new_offset}"),
                        )

        self.schedule_update_ha_state()

    def set_temporary_temperature(
        self, temperature: float, duration: timedelta | None = None
    ) -> None:
        """Hold ``temperature`` for ``duration``, then return to the schedule.

        Starts (or replaces) the Loxone manual override timer, as the Loxone
        app's fixed temperature does. When the timer ends, the Miniserver
        itself returns the controller to the mode its schedule asks for, so
        nothing has to run in Home Assistant at that time and a restart of
        Home Assistant does not leave the room stuck at the fixed value.
        Without ``duration`` the configured override length is used.

        The override timer only exists in the automatic operating modes; in
        a manual mode or with the controller off there is no schedule to
        return to, so the call is rejected.
        """
        if self.operating_mode not in AUTO_OPERATING_MODES:
            raise ServiceValidationError(
                f"{self.entity_id} is not in an automatic operating mode; a "
                "temporary temperature needs a schedule to return to",
                translation_domain=DOMAIN,
                translation_key="not_in_automatic_operating_mode_temporary",
                translation_placeholders={"entity_id": str(self.entity_id)},
            )
        if not self.min_temp <= temperature <= self.max_temp:
            raise ServiceValidationError(
                f"Temperature {temperature} is outside {self.min_temp}-{self.max_temp}",
                translation_domain=DOMAIN,
                translation_key="temperature_outside",
                translation_placeholders={"temperature": str(temperature), "min_temp": str(self.min_temp), "max_temp": str(self.max_temp)},
            )
        if duration is not None and duration < MIN_OVERRIDE_DURATION:
            raise ServiceValidationError(
                "Duration must be at least one minute",
                translation_domain=DOMAIN,
                translation_key="duration_must_be_at_least_one",
            )
        if duration is not None and duration > MAX_OVERRIDE_DURATION:
            raise ServiceValidationError(
                "Duration must be at most 24 hours",
                translation_domain=DOMAIN,
                translation_key="duration_must_be_at_most_24",
            )
        hours = duration.total_seconds() / 3600 if duration is not None else None
        self.hass.bus.fire(
            SENDDOMAIN,
            dict(
                uuid=self.uuidAction,
                value=self._manual_override_command(temperature, hours),
            ),
        )
        self.schedule_update_ha_state()

    def _manual_override_command(self, temperature, hours: float | None = None) -> str:
        """Return the command that starts a manual override at ``temperature``.

        ``override/3/{until}/{temp}`` with ``until`` the end of the override
        in seconds since 2009. The Miniserver ignores the override without an
        end time, so one is always sent (``hours`` if given, else the
        configured length, at least 0.5 h).

        ``until`` is counted from 2009-01-01 00:00 UTC, so it is computed from
        UTC and not from the local time. Checked on a Miniserver in
        Europe/Berlin (UTC+1): a local-time ``until`` ended the override one
        hour late, while the Miniserver's own clock was correct.
        """
        if hours is None:
            hours = float(self._override_hours or DEFAULT_IRC_OVERRIDE_HOURS)
        end = dt_util.utcnow().replace(tzinfo=None) + timedelta(hours=hours)
        until = int((end - LOXONE_EPOCH).total_seconds())
        return f"override/{IRC_OVERRIDE_MANUAL_MODE_ID}/{until}/{temperature}"

    def _send_building_protect_temperature(self, command: str, state_name: str, new_temp) -> None:
        """Set a building protection temperature with an undocumented command.

        UNDOCUMENTED BUT WORKING: ``setecoplusmintemperature`` and
        ``setecoplusmaxtemperature`` are not in the structure file
        (V17.0), which lists frostProtectTemperature and
        heatProtectTemperature as states only and names no command to
        set them. A live Miniserver accepts both commands with Code 200,
        while an unknown command gets Code 500 (checked 2026-11-13 on a
        room controller V2). Do not remove them as "not in the spec".

        Nothing is sent when the value already matches the state.
        """
        if new_temp != self.get_state_value(state_name):
            self.hass.bus.fire(
                SENDDOMAIN,
                dict(uuid=self.uuidAction, value=f"{command}/{new_temp}"),
            )

    def _comfort_offset_for(self, temperature) -> float | None:
        """Return the comfortTemperatureOffset that leads to the given target.

        The offset is relative to the comfort temperature, so the current
        offset is shifted by the difference between the requested and the
        current target temperature. This also holds while cooling or in
        economy mode, where the target is not comfortTemperature itself.
        Without a known target the comfort temperature is the reference.
        """
        current_offset = self.get_state_value("comfortTemperatureOffset") or 0
        current_target = self.get_state_value("tempTarget")
        if current_target is None:
            comfort = self.get_state_value("comfortTemperature")
            if comfort is None:
                return None
            current_target = comfort + current_offset
        return round(current_offset + temperature - current_target, 2)

    @property
    def native_target_temperature(self) -> float | None:
        """Return the temperature we try to reach."""

        mode = self.operating_mode
        active = self.active_state
        if active.mode is ActiveMode.FIXED_DYNAMIC:
            return active.value
        # Heating-only (or cooling-only) controllers report operating mode
        # 0/3 "heating and cooling" as well, but have no range: their
        # single target is tempTarget. Without this the target was unknown
        # (``temperature: null``) in every automatic mode.
        if (
            mode not in (OperatingMode.AUTO_HEAT_COOL, OperatingMode.MANUAL_HEAT_COOL)
            or not self._range_possible
        ):
            return self.get_state_value("tempTarget")
        if active.mode is ActiveMode.MANUAL:
            return self.get_state_value("tempTarget")

    @property
    def target_temperature_step(self) -> float | None:
        """Return the supported step of target temperature."""
        return 0.5

    @property
    def native_target_temperature_high(self) -> float | None:
        """Return the highbound target temperature we try to reach."""

        mode = self.operating_mode
        active = self.active_mode
        if mode in (OperatingMode.AUTO_HEAT_COOL, OperatingMode.MANUAL_HEAT_COOL):
            if active == ActiveMode.COMFORT:
                return self.get_state_value("comfortTemperatureCool")
            elif active == ActiveMode.ECONOMY:
                temp = self.get_state_value("comfortTemperatureCool")
                offset = self.get_state_value("absentMaxOffset")
                # comfortTemperatureCool exists since Miniserver 12.1, and
                # both states may not have arrived yet: unknown, not a
                # TypeError on every state write.
                if temp is None or offset is None:
                    return None
                return temp + offset
            elif active == ActiveMode.BUILDING_PROTECT:
                return self.get_state_value("heatProtectTemperature")
            elif active == ActiveMode.OFF:
                return None

    @property
    def native_target_temperature_low(self) -> float | None:
        """Return the lowbound target temperature we try to reach."""

        mode = self.operating_mode
        active = self.active_mode
        if mode in (OperatingMode.AUTO_HEAT_COOL, OperatingMode.MANUAL_HEAT_COOL):
            if active == ActiveMode.COMFORT:
                return self.get_state_value("comfortTemperature")
            elif active == ActiveMode.ECONOMY:
                temp = self.get_state_value("comfortTemperature")
                offset = self.get_state_value("absentMinOffset")
                if temp is None or offset is None:
                    return None
                return temp - offset
            elif active == ActiveMode.BUILDING_PROTECT:
                return self.get_state_value("frostProtectTemperature")
            elif active == ActiveMode.OFF:
                return None

    @property
    def hvac_action(self) -> HVACAction | None:
        """Return the current HVAC action (heating, cooling, idle)."""
        if self.get_state_value("openWindow"):
            return HVACAction.OFF
        if self.get_state_value("prepareState") == 1:
            return HVACAction.PREHEATING
        if self._demand == -1:
            return HVACAction.COOLING
        if self._demand == 1:
            return HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return hvac operation ie. heat, cool mode."""
        is_auto = self.operating_mode in (OperatingMode.AUTO_HEAT_COOL, OperatingMode.AUTO_COOL, OperatingMode.AUTO_HEAT)
        if is_auto and not self.is_overridden:
            return HVACMode.AUTO
        elif self.operating_mode is OperatingMode.AUTO_HEAT_COOL and self.is_overridden:
            return HVACMode.HEAT_COOL
        return self.operating_mode.value[1]

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Return the list of available hvac operation modes."""
        capabilities = self.get_state_value("capabilities", 3)
        modes = [HVACMode.AUTO, HVACMode.OFF]

        possible = int(capabilities)
        if possible & 1:
            modes.append(HVACMode.HEAT)
        if possible & 2:
            modes.append(HVACMode.COOL)

        if self._range_possible and possible & 3:
            modes.append(HVACMode.HEAT_COOL)

        return modes

    def set_hvac_mode(self, hvac_mode: HVACMode):
        """Set new target hvac mode."""

        target_mode = (
            self._autoMode if hvac_mode == HVACMode.AUTO else OPMODETOLOXONE[hvac_mode]
        )

        is_auto = self.operating_mode in (OperatingMode.AUTO_HEAT_COOL, OperatingMode.AUTO_HEAT, OperatingMode.AUTO_COOL, OperatingMode.MANUAL_HEAT_COOL)
        if is_auto and self.is_overridden:
            self.hass.bus.fire(
                SENDDOMAIN, dict(uuid=self.uuidAction, value="stopOverride")
            )

        self.hass.bus.fire(
            SENDDOMAIN,
            dict(uuid=self.uuidAction, value=f"setOperatingMode/{target_mode}"),
        )

        self.schedule_update_ha_state()

    @property
    def preset_mode(self):
        """Return the current preset mode."""
        if self.get_state_value("openWindow"):
            return PRESET_PAUSED_WINDOW
        return self.get_mode_from_id(self.active_mode.value)

    @property
    def preset_modes(self):
        """Return a list of available preset modes."""
        modes = [mode["name"] for mode in self._modeList]
        # Hide "Schedule" when not in auto mode and not overriden
        is_auto = self.operating_mode in (OperatingMode.AUTO_HEAT_COOL, OperatingMode.AUTO_HEAT, OperatingMode.AUTO_COOL, OperatingMode.MANUAL_HEAT_COOL)
        if not is_auto or (not self.is_overridden and is_auto):
            modes = [m for m in modes if m != PRESET_SCHEDULE]
        # Include the paused indicator when window is open
        if self.get_state_value("openWindow"):
            modes.append(PRESET_PAUSED_WINDOW)
        return modes

    def set_preset_mode(self, preset_mode: str):
        """Set new preset mode."""
        if preset_mode == PRESET_PAUSED_WINDOW:
            return  # Informational only — controlled by window sensor
        mode_id = next(
            (mode["id"] for mode in self._modeList if mode["name"] == preset_mode), None
        )
        if mode_id is not None:
            if mode_id == "stop" and self.is_overridden and self.operating_mode:
                self.hass.bus.fire(
                    SENDDOMAIN, dict(uuid=self.uuidAction, value="stopOverride")
                )
            elif mode_id == "stop":
                self.hass.bus.fire(
                    SENDDOMAIN, dict(uuid=self.uuidAction, value="setOperatingMode/0")
                )
            else:
                self.hass.bus.fire(
                    SENDDOMAIN, dict(uuid=self.uuidAction, value=f"override/{mode_id}")
                )
            self.schedule_update_ha_state()
