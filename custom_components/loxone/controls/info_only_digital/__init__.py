"""InfoOnlyDigital: a virtual state (digital value), one binary sensor.
"""

from __future__ import annotations

from homeassistant.const import Platform

from ..base import ControlDef, SetupContext


def _info_only_digital(control: dict, ctx: SetupContext) -> list:
    from ...platforms.binary_sensor import LoxoneDigitalSensor

    return [LoxoneDigitalSensor({**control, "type": "digital", "model": control.get("type")})]


CONTROLS = (
    ControlDef(types=("InfoOnlyDigital",), platform=Platform.BINARY_SENSOR, factory=_info_only_digital),
)
