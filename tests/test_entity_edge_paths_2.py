"""More edge cases: Radio, climate controller summary, pulse times, the AC
action on another entity and the legacy YAML platform stubs."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
from homeassistant.exceptions import ServiceValidationError

from tests.test_entity_edge_paths import _control, _quiet


def test_a_radio_without_outputs_or_with_odd_details_is_skipped():
    from custom_components.loxone.controls.radio.select import radio_entities

    assert radio_entities(_control("Radio", {}, details={"outputs": {}})) == []
    assert radio_entities(_control("Radio", {}, details="odd")) == []


async def test_an_unknown_radio_option_sends_nothing():
    from custom_components.loxone.controls.radio.select import radio_entities

    (select,) = radio_entities(_control("Radio", {"activeOutput": "ao"}, details={"outputs": {"1": "Fan"}}))
    sent = _quiet(select)
    await select.async_select_option("Nothing")
    assert sent == []


async def test_climate_controller_summary():
    from custom_components.loxone.controls.climate_controller.sensor import LoxoneClimateController

    sensor = LoxoneClimateController(name="Climate", uuidAction="cc", room="", cat="", type="ClimateController",
                                     states={"controls": "c"}, details={},
                                     hass=SimpleNamespace(data={}, bus=SimpleNamespace(async_fire=lambda *a: None)))
    sensor.schedule_update_ha_state = lambda: None
    await sensor.event_handler(SimpleNamespace(data={"c": '[{"uuid": "r1", "demand": 1}]'}))
    assert sensor.native_value == "Heating (1)"
    await sensor.event_handler(SimpleNamespace(data={"c": '[{"uuid": "r1", "demand": -1}]'}))
    assert sensor.native_value == "Cooling (1)"
    await sensor.event_handler(SimpleNamespace(data={"c": "[not json"}))
    assert sensor.native_value == "Cooling (1)"


async def test_one_time_pulse():
    from custom_components.loxone.controls.pulse_at import PulseOneTime, _PulseAtEntity

    entity = PulseOneTime(_control("PulseAt", {"oneTimePulseDate": "o"}))
    sent = _quiet(entity)
    future = (dt.datetime.now(dt.UTC) + dt.timedelta(days=1)).replace(tzinfo=None, microsecond=0)
    await entity.async_set_value(future)
    assert sent[0].startswith("setOneTimePulse/")
    await entity.event_handler(SimpleNamespace(data={"o": 500_000_000}))
    assert entity.native_value is not None
    with pytest.raises(NotImplementedError):
        _PulseAtEntity._convert(entity, 1)


async def test_the_ac_action_needs_an_ac_control():
    from custom_components.loxone.platforms.climate import _async_handle_ac_action

    with pytest.raises(ServiceValidationError):
        await _async_handle_ac_action(SimpleNamespace(entity_id="climate.other"), SimpleNamespace(data={}),
                                      "rename", [])


@pytest.mark.parametrize("platform", ["climate", "select", "number"])
async def test_the_yaml_platform_stubs_do_nothing(platform):
    import importlib

    module = importlib.import_module(f"custom_components.loxone.platforms.{platform}")
    assert await module.async_setup_platform(None, {}, None) is True


def _room_controller(**states):
    from custom_components.loxone.controls.i_room_controller.climate import LoxoneRoomController
    from custom_components.loxone.core.const import CONF_HVAC_AUTO_MODE

    sent = []
    hass = SimpleNamespace(data={}, bus=SimpleNamespace(fire=lambda domain, data: sent.append(data["value"])))
    controller = LoxoneRoomController(name="Room", room="Kitchen", uuidAction="rc", cat="", type="IRoomController",
                                      details={}, hass=hass, states=states, **{CONF_HVAC_AUTO_MODE: 0})
    return controller, sent


@pytest.mark.parametrize(("values", "action"), [({"vh": 50}, "heating"), ({"vc": 20}, "cooling"),
                                                ({"p": 1}, "preheating"), ({}, "idle")])
def test_room_controller_action(values, action):
    controller, _ = _room_controller(valveHeat="vh", valveCool="vc", isPreparing="p", temperatures=["t1", "t2"])
    controller._stateAttribValues = values
    assert controller.hvac_action == action
    assert {"t1", "t2"} <= controller._all_uuids


def test_room_controller_ignores_a_missing_temperature_and_an_unknown_mode():
    controller, sent = _room_controller(temperatures=["t1"])
    controller._stateAttribValues = {"t1": 21}
    assert controller.get_state_value("temperatures") == [21]
    controller.set_temperature()
    controller.set_hvac_mode("dry")
    assert sent == []


async def test_ventilation_modes_and_turning_off():
    from tests.test_fan_alarm_media import _fan

    fan = _fan(details={"format": "", "modes": [{"id": 1, "name": "Party"}]})
    sent = _quiet(fan)
    fan.set_preset_mode("Unknown")
    assert sent == []
    fan.set_preset_mode("Party")
    assert sent[-1].startswith("setTimer/")

    plain = _fan()
    sent = _quiet(plain)
    plain._stateAttribValues = {plain._stateAttribUuids["speed"]: 40}
    plain.set_preset_mode = lambda mode: sent.append(f"preset {mode}")
    plain.set_percentage = lambda percentage: sent.append(f"speed {percentage}")
    await plain.async_turn_on(percentage=40, preset_mode="Auto")
    await plain.async_turn_off()
    assert sent == ["preset Auto", "speed 40", "preset Auto", "speed 0"]


async def test_energy_load_and_irrigation_zone_refuse_unknown_options():
    from custom_components.loxone.controls.energy_manager2 import EnergyLoadSelect
    from custom_components.loxone.controls.irrigation import ZoneSelect

    load = EnergyLoadSelect(_control("EnergyManager2", {"loads": "l"}), {"uuid": "load-1", "name": "Boiler"})
    sent = _quiet(load)
    await load.event_handler(SimpleNamespace(data={"other": 1}))
    with pytest.raises(ServiceValidationError):
        await load.async_select_option("Turbo")
    zone = ZoneSelect(_control("Irrigation", {"zones": "z", "currentZone": "c"}))
    _quiet(zone, sent)
    with pytest.raises(ValueError):
        await zone.async_select_option("Lawn")
    assert sent == []


def test_no_heating_period_without_a_serial_and_no_coordinator_without_hass():
    from custom_components.loxone.core.entry import entry_coordinator
    from custom_components.loxone.miniserver.heating_period import heating_period_entities

    assert heating_period_entities(None, None, SimpleNamespace(serial=None, miniserver_id=None)) == []
    assert entry_coordinator(None, "entry") is None


async def test_number_range_errors_and_long_values():
    from custom_components.loxone.platforms.number import LoxoneNumber

    selector = LoxoneNumber(_control("ValueSelector", {"value": "v", "min": "lo", "max": "hi", "step": "st"},
                                     details={"format": "%.0f%%"}))
    _quiet(selector)
    await selector.event_handler(SimpleNamespace(data={"lo": 5, "hi": 50, "st": 5, "v": ["x"] * 100}))
    assert (selector.native_min_value, selector.native_max_value, selector.native_step) == (5, 50, 5)
    assert len(selector.native_value) == 255
    await selector.event_handler(SimpleNamespace(data={"v": {"a": 1}}))
    assert selector.native_value == "{'a': 1}"
    assert selector.native_unit_of_measurement == "%"

    analog = LoxoneNumber(_control("UpDownAnalog", {"value": "v", "error": "e"}))
    _quiet(analog)
    await analog.event_handler(SimpleNamespace(data={"e": 1, "v": 3}))
    assert analog.native_value == "unknown"
