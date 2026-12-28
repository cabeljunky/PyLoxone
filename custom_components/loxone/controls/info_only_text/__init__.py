"""InfoOnlyText: a virtual text state, one sensor.
"""

from __future__ import annotations

from homeassistant.const import Platform

from ..base import ControlDef, SetupContext


def _info_only_text(control: dict, ctx: SetupContext) -> list:
    from ...platforms.sensor import LoxoneTextSensor

    return [LoxoneTextSensor(**control)]


CONTROLS = (
    ControlDef(types=("InfoOnlyText",), platform=Platform.SENSOR, factory=_info_only_text),
)
