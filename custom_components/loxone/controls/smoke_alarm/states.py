"""SmokeAlarm: the device class and the alarm level and causes from its states."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass

# Structure file, SmokeAlarm ("Fire/water alarm"), details availableAlarms:
# bitmask of what the block monitors.
SMOKE_ALARM_CLASSES: dict[int, BinarySensorDeviceClass] = {
    0x01: BinarySensorDeviceClass.SMOKE,
    0x02: BinarySensorDeviceClass.MOISTURE,
    0x04: BinarySensorDeviceClass.HEAT,
    0x08: BinarySensorDeviceClass.SAFETY,  # arc fault (electrical wiring)
}

def smoke_alarm_device_class(details: object) -> BinarySensorDeviceClass:
    """Device class of a SmokeAlarm from ``availableAlarms``.

    One kind of alarm: smoke, moisture (water), heat (temperature) or
    safety (arc fault). Several kinds: safety. Without the detail: smoke.
    """
    try:
        available = int((details or {}).get("availableAlarms") or 0) if isinstance(details, dict) else 0
    except (TypeError, ValueError):
        available = 0
    kinds = [device_class for bit, device_class in SMOKE_ALARM_CLASSES.items() if available & bit]
    if not kinds:
        return BinarySensorDeviceClass.SMOKE
    return kinds[0] if len(kinds) == 1 else BinarySensorDeviceClass.SAFETY

# Structure file, SmokeAlarm: state "level" (0 none, 1 pre-alarm, 2 main
# alarm) and the bitmask "alarmCause".
SMOKE_ALARM_LEVELS = {0: "none", 1: "pre_alarm", 2: "main_alarm"}

SMOKE_ALARM_CAUSES = ((0x01, "smoke"), (0x02, "water"), (0x04, "temperature"), (0x08, "arc_fault"))

def smoke_alarm_causes(value: object) -> list[str] | None:
    """The causes in an ``alarmCause`` bitmask, ``None`` for a non-number."""
    try:
        bits = int(float(value))
    except (TypeError, ValueError):
        return None
    return [name for bit, name in SMOKE_ALARM_CAUSES if bits & bit]
