"""TextInput: a text entity to set the text, and a sensor of the text.
"""

from __future__ import annotations

from homeassistant.const import Platform

from ..base import ControlDef, SetupContext


def _text_sensor(control: dict, ctx: SetupContext) -> list:
    from ...platforms.sensor import LoxoneTextSensor

    return [LoxoneTextSensor(**control)]

def _text(control: dict, ctx: SetupContext) -> list:
    from ...platforms.text import LoxoneText

    return [LoxoneText(control)]


CONTROLS = (
    ControlDef(types=("TextInput",), platform=Platform.SENSOR, factory=_text_sensor),
    ControlDef(types=("TextInput",), platform=Platform.TEXT, factory=_text),
)
