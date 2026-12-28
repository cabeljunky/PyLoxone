"""The end position adjustment of a Jalousie: mode keep-alive, outputs that
repeat while held, and the limits that end both."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.loxone.controls import jalousie
from custom_components.loxone.controls.jalousie import EndPositionAdjuster, end_position_outputs

HASS = SimpleNamespace(async_create_background_task=lambda coro, name: asyncio.ensure_future(coro))


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(jalousie, "KEEPALIVE", 0.01)
    monkeypatch.setattr(jalousie, "REPEAT", 0.01)
    monkeypatch.setattr(jalousie, "MODE_LIMIT", 0.05)
    monkeypatch.setattr(jalousie, "OUTPUT_LIMIT", 0.03)


def _adjuster():
    sent = []
    adjuster = EndPositionAdjuster(sent.append)
    written = []
    adjuster.entities.append(SimpleNamespace(hass=object(), entity_id="switch.x",
                                             async_write_ha_state=lambda: written.append(adjuster.bits)))
    adjuster.entities.append(SimpleNamespace(hass=None, entity_id=None))
    return adjuster, sent, written


@pytest.mark.parametrize(("value", "expected"), [(None, None), ("x", None), (0, "off"), (1, "down"), (2, "up"),
                                                 (3, "both"), (7, "both")])
def test_end_position_outputs(value, expected):
    assert end_position_outputs(value) == expected


async def test_an_output_needs_the_adjustment_mode():
    adjuster, sent, _ = _adjuster()
    with pytest.raises(HomeAssistantError):
        await adjuster.output(HASS, jalousie.DOWN_BIT, True)
    assert sent == []


async def test_outputs_repeat_while_held_and_stop_at_their_limit():
    adjuster, sent, written = _adjuster()
    await adjuster.start(HASS)
    await adjuster.output(HASS, jalousie.DOWN_BIT, True)
    await asyncio.sleep(0.08)
    assert sent.count(f"endPosAdjustment/{jalousie.DOWN_BIT}") >= 2
    assert "endPosAdjustment/0" in sent  # the output limit
    assert adjuster.bits == 0
    assert written


async def test_the_mode_ends_by_itself_and_on_stop():
    adjuster, sent, _ = _adjuster()
    await adjuster.start(HASS)
    await asyncio.sleep(0.1)
    assert sent.count("setAdjustingEndPos/1") >= 2
    assert sent[-1] == "setAdjustingEndPos/0"
    assert not adjuster.active

    sent.clear()
    await adjuster.start(HASS)
    await adjuster.output(HASS, jalousie.UP_BIT, True)
    await adjuster.output(HASS, jalousie.UP_BIT, False)
    await adjuster.stop()
    assert sent[-2:] == ["endPosAdjustment/0", "setAdjustingEndPos/0"]
    await asyncio.sleep(0.02)
