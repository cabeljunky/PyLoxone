"""Meter: the meter sensors (LoxoneMeterSensor, LoxoneMeterChargeSensor)."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfVolume
from homeassistant.helpers.entity import DeviceInfo

from ...core.const import DOMAIN
from ...platforms.sensor import LoxoneSensor

ENERGY_UNITS = frozenset(
    {UnitOfEnergy.WATT_HOUR, UnitOfEnergy.KILO_WATT_HOUR, UnitOfEnergy.MEGA_WATT_HOUR}
)

VOLUME_UNITS = frozenset({UnitOfVolume.LITERS, UnitOfVolume.CUBIC_METERS})

class LoxoneMeterSensor(LoxoneSensor, SensorEntity):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        device_info = kwargs.get("device_info")
        if device_info:
            self._attr_device_info = device_info
        if kwargs.get("enabled_default") is False:
            self._attr_entity_registry_enabled_default = False
        if kwargs.get("storage"):
            # Structure file, Meter: "storage" is the current fill level of a
            # storage meter (a battery, a tank). It goes up and down, so it is
            # a measurement and never a total (an energy "total_increasing"
            # would read every discharge as a meter reset).
            unit = self._attr_native_unit_of_measurement
            self._attr_state_class = SensorStateClass.MEASUREMENT
            if unit in ENERGY_UNITS:
                self._attr_device_class = SensorDeviceClass.ENERGY_STORAGE
            elif unit in VOLUME_UNITS:
                self._attr_device_class = SensorDeviceClass.VOLUME_STORAGE
            else:
                self._attr_device_class = None

    @staticmethod
    def create_device_info_from_sensor(sensor) -> DeviceInfo:
        # The device model is the structure file's type (not "Bidirectional
        # Meter"); the kind of meter stays in ``details.type``.
        model = sensor.get("type") or "Meter"
        return DeviceInfo(
            identifiers={(DOMAIN, sensor["uuidAction"])},
            name=sensor["name"],
            manufacturer="Loxone",
            model=model,
        )

class LoxoneMeterChargeSensor(LoxoneMeterSensor):
    """Fill level of a storage meter in percent: ``storage`` / ``storageMax``.

    Structure file, Meter: ``storageMax`` "equals 100% filled storage". For
    an energy storage (a battery) this is the state of charge.
    """

    def __init__(self, *, storage_max: float, **kwargs):
        super().__init__(**kwargs)
        energy = self._attr_native_unit_of_measurement in ENERGY_UNITS
        self._storage_max = storage_max
        self._attr_native_unit_of_measurement = PERCENTAGE
        self._attr_device_class = SensorDeviceClass.BATTERY if energy else None
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_suggested_display_precision = 0
        self._attr_icon = None if energy else "mdi:gauge"
        if not energy and self._attr_name.endswith(" State of charge"):
            self._attr_name = self._attr_name.removesuffix(" State of charge") + " Fill level"

    @property
    def unique_id(self) -> str:
        return f"{self.uuidAction}-charge"

    async def event_handler(self, e):
        if self.uuidAction in e.data:
            try:
                level = float(e.data[self.uuidAction]) / self._storage_max * 100
            except (TypeError, ValueError):
                return
            self._attr_native_value = round(max(0.0, min(level, 100.0)), 1)
            self.async_schedule_update_ha_state()
