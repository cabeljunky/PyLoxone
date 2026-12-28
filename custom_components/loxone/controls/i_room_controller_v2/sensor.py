"""IRoomControllerV2: the sensors Override Reason and Comfort Temperature (Cool)."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.helpers.entity import DeviceInfo

from ...core.const import EVENT
from ...core.helpers import device_info_fields, temperature_unit_from_format
from ...core.entity import name_on_device

# IRoomControllerV2 overrideReason (structure file spec: overrideEntries.reason).
OVERRIDE_REASONS = {
    0: "None",
    1: "Presence",
    2: "Window Open",
    3: "Comfort Override",
    4: "Eco Override",
    5: "Eco+ Override",
    6: "Prepare State Heat Up",
    7: "Prepare State Cool Down",
    8: "Overridden by source",
    9: "Cooling Forbidden",
    10: "Heating Forbidden",
    11: "Manual",
    12: "No Cooling Available",
    13: "No Heating Available",
    14: "Low request",
    15: "Pause timer",
    16: "Different mode",
    17: "Load shedding",
    18: "Locked",
    19: "Device offline",
    20: "Different mode than central",
}

class LoxoneRoomControllerTemperatureSensor(SensorEntity):
    """Sensor for IRoomControllerV2 comfort temperature states."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        name: str,
        uuid: str,
        device_info: DeviceInfo,
        parent_uuid: str,
        format_str: str | None = None,
        ms_temp_unit: int | None = None,
    ):
        self._format = format_str
        self._ms_temp_unit = ms_temp_unit
        self._attr_name = name_on_device(name, device_info_fields(device_info).get("name"))
        self._uuid = uuid
        self._attr_unique_id = uuid
        self._attr_device_info = device_info
        self._attr_native_value = None
        self._parent_uuid = parent_uuid

    async def async_added_to_hass(self):
        """Subscribe to Loxone events."""
        self.async_on_remove(
            self.hass.bus.async_listen(EVENT, self.event_handler)
        )

    @property
    def native_unit_of_measurement(self) -> str:
        """Same unit as the room controller: the Miniserver sends its own unit."""
        return temperature_unit_from_format(
            self._format, self._ms_temp_unit, self.hass
        )

    async def event_handler(self, e):
        if self._uuid in e.data:
            self._attr_native_value = e.data[self._uuid]
            self.async_schedule_update_ha_state()

class LoxoneRoomControllerOverrideSensor(SensorEntity):
    """Sensor for IRoomControllerV2 override reason."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, name: str, uuid: str, device_info: DeviceInfo, parent_uuid: str):
        self._attr_name = name_on_device(name, device_info_fields(device_info).get("name"))
        self._uuid = uuid
        self._attr_unique_id = uuid
        self._attr_device_info = device_info
        # Unknown until the Miniserver sends the reason ("None" is reason 0).
        self._attr_native_value = None
        self._attr_options = list(OVERRIDE_REASONS.values())
        self._parent_uuid = parent_uuid

    async def async_added_to_hass(self):
        """Subscribe to Loxone events."""
        self.async_on_remove(
            self.hass.bus.async_listen(EVENT, self.event_handler)
        )

    async def event_handler(self, e):
        if self._uuid in e.data:
            # No clamping: reasons above 14 used to be reported as 14.
            reason_code = int(e.data[self._uuid])
            self._attr_native_value = OVERRIDE_REASONS.get(reason_code, f"Unknown ({reason_code})")
            if self._attr_native_value.startswith("Unknown") and self._attr_native_value not in self._attr_options:
                self._attr_options.append(self._attr_native_value)
            self.async_schedule_update_ha_state()
