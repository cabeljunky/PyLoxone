"""UpDownLeftRight digital (UpDownDigital, LeftRightDigital): no states; commands
``PulseUp`` / ``PulseDown`` (impulse on the up/right and down/left output),
``UpOn``/``UpOff``, ``DownOn``/``DownOff``. Two buttons send the pulses.
"""

from __future__ import annotations

from homeassistant.const import Platform

from ..base import SetupContext
from ..spec import ButtonSpec, SpecButton, build_spec_entities, spec_controls


DIGITAL = ("UpDownDigital", "LeftRightDigital")

def _buttons(control: dict, ctx: SetupContext) -> list:
    left_right = control.get("type", "").startswith("LeftRight")
    up, down = ("Right", "Left") if left_right else ("Up", "Down")
    icons = ("mdi:arrow-right", "mdi:arrow-left") if left_right else ("mdi:arrow-up", "mdi:arrow-down")
    specs = (
        ButtonSpec(key="up", command="PulseUp", name=up, icon=icons[0]),
        ButtonSpec(key="down", command="PulseDown", name=down, icon=icons[1]),
    )
    return build_spec_entities(control, specs, SpecButton)


CONTROLS = spec_controls(DIGITAL, extra={Platform.BUTTON: _buttons})
