"""TextState: a status text, one sensor.
"""

from __future__ import annotations

from homeassistant.const import Platform

from ..base import ControlDef, SetupContext


def _text_state(control: dict, ctx: SetupContext) -> list:
    from ...sensor import LoxoneTextStateSensor

    return [LoxoneTextStateSensor(**control)]


CONTROLS = (
    ControlDef(types=("TextState",), platform=Platform.SENSOR, factory=_text_state),
)
