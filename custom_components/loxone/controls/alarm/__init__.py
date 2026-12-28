"""Alarm (burglar alarm): the alarm control panel (class in alarm_control_panel.py).

Also, on its device: sensors Next alarm level (``nextLevel``: silent ... remote),
Next level at (``nextLevelAt``, unix time), Next level delay total
(``nextLevelDelayTotal`` s) and Alarm started (``startTime``), and the switch
Motion detection (``disabledMove`` off = on; ``dismv/1`` enables, ``dismv/0``
disables the motion sensors).
"""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import EntityCategory, Platform, UnitOfTime

from ..base import ControlDef, SetupContext
from ..smoke_alarm import NEXT_LEVELS, alarm_time
from ..spec import SensorSpec, SwitchSpec, flag, mapped, spec_controls, unix_time


def _alarm(control: dict, ctx: SetupContext) -> list:
    from ...alarm_control_panel import LoxoneAlarm

    return [LoxoneAlarm(hass=ctx.hass, **control)]

_DIAG = {"category": EntityCategory.DIAGNOSTIC}

ALARM_SENSORS = (
    SensorSpec(key="next-level", state="nextLevel", name="Next alarm level", device_class=SensorDeviceClass.ENUM,
               options=tuple(NEXT_LEVELS.values()), value=mapped(NEXT_LEVELS), icon="mdi:stairs-up"),
    SensorSpec(key="next-level-at", state="nextLevelAt", name="Next level at", device_class=SensorDeviceClass.TIMESTAMP,
               value=unix_time),
    SensorSpec(key="next-level-delay-total", state="nextLevelDelayTotal", name="Next level delay total",
               device_class=SensorDeviceClass.DURATION, unit=UnitOfTime.SECONDS, **_DIAG),
    SensorSpec(key="start-time", state="startTime", name="Alarm started", device_class=SensorDeviceClass.TIMESTAMP,
               value=alarm_time),
)

ALARM_SWITCHES = (
    SwitchSpec(key="motion", state="disabledMove", name="Motion detection", on="dismv/1", off="dismv/0",
               is_on=lambda v: None if flag(v) is None else not flag(v), icon="mdi:motion-sensor",
               category=EntityCategory.CONFIG),
)


CONTROLS = spec_controls(("Alarm",), sensors=ALARM_SENSORS, switches=ALARM_SWITCHES) + (
    ControlDef(types=("Alarm",), platform=Platform.ALARM_CONTROL_PANEL, factory=_alarm),
)
