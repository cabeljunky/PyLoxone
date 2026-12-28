"""TimedSwitch: a stairwell or multifunction switch, one switch.
"""

from __future__ import annotations

from homeassistant.const import Platform

from ..base import ControlDef, SetupContext


def _timed_switch(control: dict, ctx: SetupContext) -> list:
    from ...switch import LoxoneTimedSwitch

    return [LoxoneTimedSwitch(control)]


CONTROLS = (
    ControlDef(types=("TimedSwitch",), platform=Platform.SWITCH, factory=_timed_switch),
)
