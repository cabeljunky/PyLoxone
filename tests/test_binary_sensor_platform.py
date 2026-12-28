"""Values of the digital sensor and the YAML binary sensor."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.loxone.platforms import binary_sensor as platform


def _quiet(entity):
    entity.updates = 0

    def update(*args, **kwargs):
        entity.updates += 1

    entity.async_schedule_update_ha_state = update
    return entity


def _digital(kind="InfoOnlyDigital", states=None):
    return _quiet(platform.LoxoneDigitalSensor({
        "type": kind, "name": "Contact", "uuidAction": "d-1", "room": "", "cat": "",
        "states": states if states is not None else {"active": "d-s"},
    }))


@pytest.mark.parametrize(("value", "on"), [
    (True, True), (False, False), (2, True), (0.0, False), ("on", True), ("off", False), ("", False), (None, False),
])
async def test_digital_sensor_values(value, on):
    entity = _digital()
    assert entity.is_on is None
    await entity.event_handler(SimpleNamespace(data={"d-s": value}))
    assert entity.is_on is on
    assert entity.available


async def test_smoke_alarm_level_and_causes():
    entity = _digital("smoke", {"level": "lvl", "alarmCause": "cause"})
    await entity.event_handler(SimpleNamespace(data={"cause": 1}))
    assert entity.updates == 1
    assert entity.extra_state_attributes["alarm_causes"]
    await entity.event_handler(SimpleNamespace(data={"lvl": "bad"}))
    assert entity.extra_state_attributes["alarm_level"] is None
    await entity.event_handler(SimpleNamespace(data={"lvl": 2}))
    assert entity.is_on is True


async def test_yaml_binary_sensor(hass):
    added = []
    assert await platform.async_setup_platform(hass, {"name": "Door", "uuidAction": "y-1"}, added.extend) is True
    assert await platform.async_setup_platform(hass, {}, added.extend) is True
    (entity,) = added
    _quiet(entity)
    assert entity.is_on is None
    await entity.event_handler(SimpleNamespace(data={"y-1": 1.0}))
    assert entity.is_on is True
    await entity.event_handler(SimpleNamespace(data={"y-1": 0.0}))
    assert entity.is_on is False
    assert platform.LoxoneCustomBinarySensor(name="No uuid").uuidAction == ""
