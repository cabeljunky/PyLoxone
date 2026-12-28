"""AcControl climate: modes, fan speeds and air flows from the states, and their commands."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from homeassistant.components.climate import HVACMode

from custom_components.loxone.controls.ac_control.climate import LoxoneAcControl

FANS = json.dumps([{"id": 0, "name": "Auto"}, {"id": 2, "name": "High"}])
FLOWS = json.dumps([{"id": 0, "name": "Auto"}, {"id": 3, "name": "Swing"}])


def _ac(sent, **values):
    ac = LoxoneAcControl.__new__(LoxoneAcControl)
    ac.hass = SimpleNamespace(bus=SimpleNamespace(fire=lambda domain, data: sent.append(data["value"])))
    ac.uuidAction = "ac-1"
    names = ("status", "mode", "fan", "fanspeeds", "ventMode", "airflows")
    ac._stateAttribUuids = {name: f"u-{name}" for name in names}
    ac._stateAttribValues = {f"u-{name}": value for name, value in values.items()}
    return ac


@pytest.mark.parametrize(("status", "mode", "expected"), [
    (0, 2, HVACMode.OFF), (1, 2, HVACMode.HEAT), (1, 3, HVACMode.COOL), (1, 4, HVACMode.DRY),
    (1, 5, HVACMode.FAN_ONLY), (1, 1, HVACMode.AUTO),
])
def test_hvac_mode(status, mode, expected):
    assert _ac([], status=status, mode=mode).hvac_mode is expected


@pytest.mark.parametrize(("mode", "value"), [
    (HVACMode.HEAT, 2), (HVACMode.COOL, 3), (HVACMode.DRY, 4), (HVACMode.FAN_ONLY, 5), (HVACMode.AUTO, 1),
])
def test_set_hvac_mode(mode, value):
    sent = []
    _ac(sent).set_hvac_mode(mode)
    assert sent[-1].endswith(f"/{value}")


def test_fan_speeds_and_air_flows():
    sent = []
    ac = _ac(sent, fan=2, fanspeeds=FANS, ventMode=3, airflows=FLOWS)
    assert ac.fan_mode == "High"
    assert ac.fan_modes == ["Auto", "High"]
    assert ac.swing_mode == "Swing"
    assert ac.swing_modes == ["Auto", "Swing"]
    ac.set_fan_mode("High")
    ac.set_swing_mode("Swing")
    assert sent == ["setFan/2", "setAirDir/3"]

    unknown = _ac([], fan=9, fanspeeds=FANS, ventMode=9, airflows=FLOWS)
    assert (unknown.fan_mode, unknown.swing_mode) == ("Auto", "Auto")
    empty = _ac([])
    assert (empty.fan_mode, empty.fan_modes, empty.swing_mode, empty.swing_modes) == ("Auto", None, "Auto", None)


def test_set_temperature():
    sent = []
    ac = _ac(sent)
    ac.set_temperature()
    ac.set_temperature(temperature=22.5)
    assert sent == ["setTarget/22.5"]


async def test_state_values_follow_events():
    ac = _ac([])
    updates = []
    ac.schedule_update_ha_state = lambda: updates.append(1)
    await ac.event_handler(SimpleNamespace(data={"u-mode": 3, "other": 1}))
    await ac.event_handler(SimpleNamespace(data={"other": 1}))
    assert ac.get_state_value("mode") == 3
    assert updates == [1]
