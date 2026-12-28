"""Switch: a switch, and the diagnostic binary sensor Locked on.
"""

from __future__ import annotations

from homeassistant.const import EntityCategory, Platform

from ..base import ControlDef, SetupContext
from ..spec import BinarySpec, spec_controls


def _switch(control: dict, ctx: SetupContext) -> list:
    from ...switch import LoxoneSwitch

    return [LoxoneSwitch(control)]


CONTROLS = (
    ControlDef(types=("Switch",), platform=Platform.SWITCH, factory=_switch),
    # Spec (Switch): "lockedOn" is active when the switch can't be deactivated
    # because of a constant on by logic. Also the switch's attribute locked_on.
    *spec_controls(("Switch",), binary_sensors=(
        BinarySpec(key="locked-on", state="lockedOn", name="Locked on", icon="mdi:lock-check",
                   category=EntityCategory.DIAGNOSTIC),
    )),
)
