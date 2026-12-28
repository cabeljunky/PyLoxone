"""Parts of the sensor platform outside the control types: the Miniserver's
diagnostic sensors, the YAML sensor and the device class rules."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import STATE_UNKNOWN

from custom_components.loxone.platforms import sensor as platform

MINISERVER = SimpleNamespace(device_info={"identifiers": {("loxone", "504F94A00001")}, "name": "Miniserver"})


def _quiet(entity):
    entity.async_schedule_update_ha_state = lambda *args, **kwargs: None
    entity.schedule_update_ha_state = lambda *args, **kwargs: None
    return entity


def test_state_class_follows_what_home_assistant_allows(monkeypatch):
    assert platform._state_class_for(SensorDeviceClass.TEMPERATURE) is SensorStateClass.MEASUREMENT
    assert platform._state_class_for(SensorDeviceClass.DATE) is None
    monkeypatch.delitem(platform.DEVICE_CLASS_STATE_CLASSES, SensorDeviceClass.TEMPERATURE)
    assert platform._state_class_for(SensorDeviceClass.TEMPERATURE) is SensorStateClass.MEASUREMENT


def test_a_keyword_rule_for_a_device_class_without_units_is_skipped():
    assert platform.build_custom_descriptions([("status", "enum")]) == ()
    (description,) = platform.build_custom_descriptions([("feuchte", "humidity")])
    assert description.device_class is SensorDeviceClass.HUMIDITY


async def test_keep_alive_is_written_at_most_once_a_minute():
    entity = _quiet(platform.LoxoneKeepAliveSensor("504F94A00001", MINISERVER))
    assert entity.unique_id == "504F94A00001-loxone_keep_alive_sensor_uuid"
    await entity.event_handler(SimpleNamespace(data={"keep_alive": "received"}))
    first = entity.native_value
    await entity.event_handler(SimpleNamespace(data={"keep_alive": "received"}))
    assert entity.native_value == first
    entity._attr_native_value = first - timedelta(minutes=2)
    await entity.event_handler(SimpleNamespace(data={"keep_alive": "received"}))
    assert entity.native_value > first - timedelta(seconds=1)
    await entity.event_handler(SimpleNamespace(data={"other": 1}))


def test_version_sensor():
    assert platform.LoxoneVersionSensor("s", [17, 3, 1, 2], MINISERVER).native_value == "17.3.1.2"
    assert platform.LoxoneVersionSensor("s", None, MINISERVER).native_value == STATE_UNKNOWN


async def test_notifications_sensor_shows_the_last_notification():
    entity = _quiet(platform.LoxoneNotificationsSensor("s", "n-1", MINISERVER))
    assert entity.native_value == STATE_UNKNOWN
    await entity.event_handler(SimpleNamespace(data={"n-1": "Door open"}))
    assert entity.native_value == "Door open"
    assert entity.unique_id == "s-loxone_notifications"


async def test_yaml_sensor_values_and_unit():
    entity = _quiet(platform.LoxoneCustomSensor(name="Custom", uuidAction="u-1", unit_of_measurement="none"))
    assert entity.unique_id == "u-1-Custom"
    assert entity.native_unit_of_measurement is None
    await entity.event_handler(SimpleNamespace(data={"u-1": 21.5}))
    assert entity.native_value == 21.5
    await entity.event_handler(SimpleNamespace(data={"u-1": ["a", "b"]}))
    assert entity.native_value == "['a', 'b']"
    await entity.event_handler(SimpleNamespace(data={"u-1": ["x" * 300]}))
    assert len(entity.native_value) == 255
    assert entity.extra_state_attributes["uuid"] == "u-1"
    assert platform.LoxoneCustomSensor(name="C", uuidAction="u", unit_of_measurement="°C").native_unit_of_measurement == "°C"


async def test_yaml_sensor_setup(hass):
    added = []
    await platform.async_setup_platform(hass, {"name": "Custom", "uuidAction": "u-1"},
                                        lambda entities, update_before_add=False: added.extend(entities))
    assert [entity.unique_id for entity in added] == ["u-1-Custom"]
    await platform.async_setup_platform(hass, {}, added.extend)
    assert len(added) == 1


async def test_setup_without_a_structure_file_adds_nothing(monkeypatch):
    monkeypatch.setattr(platform, "get_miniserver_from_hass",
                        lambda hass, entry: SimpleNamespace(lox_config=SimpleNamespace(json=None)))
    added = []
    assert await platform.async_setup_entry(None, None, added.extend) is None
    assert added == []


async def test_text_sensor_value():
    entity = _quiet(platform.LoxoneTextSensor(name="Text", uuidAction="t-1", states={"text": "t-s"}))
    await entity.event_handler(SimpleNamespace(data={"t-s": 12}))
    assert entity.native_value == "12"


def test_a_value_that_is_no_number_stays_as_it_is():
    entity = SimpleNamespace(_format="%.1f")
    assert platform.LoxoneSensor._get_lox_rounded_value(entity, "21.25") == 21.2
    assert platform.LoxoneSensor._get_lox_rounded_value(entity, "n/a") == "n/a"
