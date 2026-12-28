"""IRoomController (Intelligent Room Controller, V1): the climate entity (class in climate.py).
"""

from __future__ import annotations

from homeassistant.const import Platform

from ...core.const import CONF_HVAC_AUTO_MODE
from ..base import ControlDef, SetupContext


def _irc_v1(control: dict, ctx: SetupContext) -> list:
    from .climate import LoxoneRoomController

    return [LoxoneRoomController(**{**control, "hass": ctx.hass, "ms_temp_unit": ctx.miniserver.temp_unit, CONF_HVAC_AUTO_MODE: 0})]


CONTROLS = (
    ControlDef(types=("IRoomController",), platform=Platform.CLIMATE, factory=_irc_v1),
)
