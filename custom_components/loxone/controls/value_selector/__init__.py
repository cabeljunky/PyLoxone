"""ValueSelector: a number.
"""

from __future__ import annotations

from homeassistant.const import Platform

from ..base import ControlDef, SetupContext


def _number(control: dict, ctx: SetupContext) -> list:
    from ...platforms.number import LoxoneNumber

    return [LoxoneNumber(control)]


CONTROLS = (
    ControlDef(types=("ValueSelector",), platform=Platform.NUMBER, factory=_number),
)
