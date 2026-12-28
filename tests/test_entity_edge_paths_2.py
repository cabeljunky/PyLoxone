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
