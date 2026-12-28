"""Window: a cover (class in cover.py).
"""

from __future__ import annotations

from homeassistant.const import Platform

from ..base import ControlDef, SetupContext


def _cover(control: dict, ctx: SetupContext) -> list:
    from ...cover import LoxoneWindow

    return [LoxoneWindow(control, hass=ctx.hass)]


CONTROLS = (
    ControlDef(types=("Window",), platform=Platform.COVER, factory=_cover),
)
