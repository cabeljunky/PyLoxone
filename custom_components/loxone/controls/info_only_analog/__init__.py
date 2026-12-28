"""InfoOnlyAnalog: a virtual state (analog value), one sensor.
"""

from __future__ import annotations

from homeassistant.const import Platform

from ..base import ControlDef, SetupContext


def _info_only_analog(control: dict, ctx: SetupContext) -> list:
    from ...platforms.sensor import LoxoneSensor

    # The Miniserver's temperature unit, for a bare degree sign (%.1f°).
    ms_temp_unit = getattr(ctx.miniserver, "temp_unit", None)
    return [LoxoneSensor(**{**control, "type": "analog", "ms_temp_unit": ms_temp_unit, "model": control.get("type")})]


CONTROLS = (
    ControlDef(types=("InfoOnlyAnalog",), platform=Platform.SENSOR, factory=_info_only_analog),
)
