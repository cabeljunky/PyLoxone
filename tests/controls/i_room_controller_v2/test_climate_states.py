"""IRoomControllerV2: features, targets per mode, action, presets and the range commands."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.components.climate import ClimateEntityFeature, HVACAction, HVACMode

from custom_components.loxone.controls.i_room_controller_v2.climate import (ActiveMode, ActiveState,
                                                                             LoxoneRoomControllerV2, OperatingMode)
from custom_components.loxone.core.const import PRESET_PAUSED_WINDOW, PRESET_SCHEDULE


def _rc(sent, operating_mode=OperatingMode.AUTO_HEAT_COOL, active_mode=ActiveMode.COMFORT, value=0, **states):
    rc = LoxoneRoomControllerV2.__new__(LoxoneRoomControllerV2)
    rc.hass = SimpleNamespace(bus=SimpleNamespace(fire=lambda domain, data: sent.append(data["value"])))
    rc.uuidAction = "rc"
    rc.operating_mode = operating_mode
    rc.active_state = ActiveState(mode=active_mode, value=value)
    rc._range_possible = True
    rc._single_comfort_temp = False
    rc._demand = 0
    rc._autoMode = 0
    rc._modeList = [{"id": "stop", "name": PRESET_SCHEDULE}, {"id": 1, "name": "Eco"}, {"id": 2, "name": "Comfort"}]
    rc._states = {name: f"u-{name}" for name in states}
    rc._state_attr_values = {f"u-{name}": value for name, value in states.items()}
    rc.schedule_update_ha_state = lambda: None
    return rc


def test_supported_features():
    assert _rc([], OperatingMode.OFF).supported_features == ClimateEntityFeature.TURN_ON
    assert _rc([]).supported_features & ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
    assert not _rc([], active_mode=ActiveMode.FIXED).supported_features & ClimateEntityFeature.TARGET_TEMPERATURE_RANGE


def test_demand_from_the_climate_controller():
    rc = _rc([])
    rc.climate_handler(SimpleNamespace(data={"uuid": "rc", "value": -1}))
    assert rc.hvac_action is HVACAction.COOLING
    rc.climate_handler(SimpleNamespace(data={"uuid": "rc", "value": 1}))
    assert rc.hvac_action is HVACAction.HEATING
    rc.climate_handler(SimpleNamespace(data={"uuid": "other", "value": 0}))
    assert rc.hvac_action is HVACAction.HEATING
    assert _rc([], openWindow=1).hvac_action is HVACAction.OFF
    assert _rc([], prepareState=1).hvac_action is HVACAction.PREHEATING
    assert _rc([]).hvac_action is HVACAction.IDLE


@pytest.mark.parametrize(("active", "states", "high", "low"), [
    (ActiveMode.COMFORT, {"comfortTemperatureCool": 24, "comfortTemperature": 21}, 24, 21),
    (ActiveMode.ECONOMY, {"comfortTemperatureCool": 24, "absentMaxOffset": 2, "comfortTemperature": 21,
                          "absentMinOffset": 3}, 26, 18),
    (ActiveMode.ECONOMY, {}, None, None),
    (ActiveMode.BUILDING_PROTECT, {"heatProtectTemperature": 35, "frostProtectTemperature": 5}, 35, 5),
    (ActiveMode.OFF, {}, None, None),
])
def test_range_targets(active, states, high, low):
    rc = _rc([], active_mode=active, **states)
    assert rc.target_temperature_high == high
    assert rc.target_temperature_low == low


def test_single_targets():
    assert _rc([], active_mode=ActiveMode.FIXED_DYNAMIC, value=23).target_temperature == 23
    assert _rc([], OperatingMode.AUTO_HEAT, tempTarget=20).target_temperature == 20
    assert _rc([], OperatingMode.MANUAL_HEAT_COOL, ActiveMode.MANUAL, tempTarget=22).target_temperature == 22


def test_positive_values_only():
    assert _rc([], co2=500)._positive_value("co2", 10000) == 500
    assert _rc([], co2="x")._positive_value("co2", 10000) is None
    assert _rc([], co2=0)._positive_value("co2", 10000) is None


def test_presets():
    rc = _rc([], openWindow=1)
    assert rc.preset_mode == PRESET_PAUSED_WINDOW
    assert rc.preset_modes == ["Eco", "Comfort", PRESET_PAUSED_WINDOW]
    assert PRESET_SCHEDULE in _rc([], overrideReason=1).preset_modes

    sent = []
    _rc(sent).set_preset_mode(PRESET_PAUSED_WINDOW)
    _rc(sent, overrideReason=1).set_preset_mode(PRESET_SCHEDULE)
    _rc(sent).set_preset_mode(PRESET_SCHEDULE)
    _rc(sent).set_preset_mode("Eco")
    _rc(sent).set_preset_mode("Unknown")
    assert sent == ["stopOverride", "setOperatingMode/0", "override/1"]


def test_hvac_mode_change_ends_an_override():
    sent = []
    _rc(sent, overrideReason=1).set_hvac_mode(HVACMode.HEAT)
    assert sent[0] == "stopOverride"
    assert sent[-1].startswith("setOperatingMode/")
    assert _rc([], overrideReason=1).hvac_mode is HVACMode.HEAT_COOL


@pytest.mark.parametrize(("active", "kwargs", "states", "expected"), [
    (ActiveMode.ECONOMY, {"target_temp_high": 27}, {"comfortTemperatureCool": 24, "absentMaxOffset": 1},
     ["setAbsentMaxTemperature/3"]),
    (ActiveMode.ECONOMY, {"target_temp_high": 24}, {"comfortTemperatureCool": 24, "absentMaxOffset": 1},
     ["setAbsentMaxTemperature/0.5"]),
    (ActiveMode.COMFORT, {"target_temp_high": 25}, {"comfortTemperatureCool": 24}, ["setComfortTemperatureCool/25"]),
    (ActiveMode.COMFORT, {"target_temp_high": 24}, {"comfortTemperatureCool": 24}, []),
    (ActiveMode.ECONOMY, {"target_temp_low": 17}, {"comfortTemperature": 21, "absentMinOffset": 1},
     ["setAbsentMinTemperature/4"]),
])
def test_range_commands(active, kwargs, states, expected):
    sent = []
    _rc(sent, active_mode=active, **states).set_temperature(**kwargs)
    assert sent == expected
