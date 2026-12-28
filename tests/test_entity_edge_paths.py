"""Values and commands of entities, built straight from a control: colour
pickers, gate, alarm and the Audio zone (V1)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.components.alarm_control_panel import AlarmControlPanelState
from homeassistant.components.cover import CoverDeviceClass
from homeassistant.components.light import ColorMode
from homeassistant.components.media_player import MediaPlayerState


def _control(kind, states, **extra):
    return {"name": "Test", "type": kind, "uuidAction": "c-1", "room": "", "cat": "", "states": states,
            "async_add_devices": lambda *args: None, **extra}


def _quiet(entity, sent=None):
    sent = [] if sent is None else sent
    fire = lambda domain, data: sent.append(data["value"])  # noqa: E731
    entity.hass = SimpleNamespace(bus=SimpleNamespace(fire=fire, async_fire=fire))
    entity.schedule_update_ha_state = lambda *a, **k: None
    entity.async_schedule_update_ha_state = lambda *a, **k: None
    entity.async_write_ha_state = lambda *a, **k: None
    return sent


async def test_colour_pickers_follow_temperature_and_hsv():
    from custom_components.loxone.controls.color_picker_v2.light import LumiTech, RGBColorPicker, TunableWhiteLight

    white = TunableWhiteLight(_control("ColorPickerV2", {"color": "col"}))
    _quiet(white)
    await white.event_handler(SimpleNamespace(data={"col": "temp(50,3000)"}))
    assert (white.color_mode, white.color_temp_kelvin, white.brightness) == (ColorMode.COLOR_TEMP, 3000, 128)
    await white.event_handler(SimpleNamespace(data={"col": "hsv(0,0,0)"}))
    assert white.brightness == 0
    await white.event_handler(SimpleNamespace(data={"col": "hsv(1,2,3)"}))
    await white.event_handler(SimpleNamespace(data={"col": "temp(x)"}))
    await white.event_handler(SimpleNamespace(data={"col": "xyz"}))

    rgb = RGBColorPicker(_control("ColorPickerV2", {"color": "col"}))
    _quiet(rgb)
    await rgb.event_handler(SimpleNamespace(data={"col": "temp(100,4000)"}))
    assert (rgb.color_mode, rgb.color_temp_kelvin, rgb.hs_color) == (ColorMode.COLOR_TEMP, 4000, None)
    await rgb.event_handler(SimpleNamespace(data={"col": "temp(bad)"}))
    await rgb.event_handler(SimpleNamespace(data={"col": "hsv(bad)"}))
    await rgb.event_handler(SimpleNamespace(data={"col": "other"}))
    assert rgb.color_temp_kelvin == 4000

    assert LumiTech(_control("ColorPickerV2", {"color": "col"})).type == "LumiTech"


@pytest.mark.parametrize(("animation", "device_class"), [(0, CoverDeviceClass.GARAGE), (2, CoverDeviceClass.GATE),
                                                         (4, CoverDeviceClass.DOOR), (9, "Gate")])
def test_gate_device_class(animation, device_class):
    from custom_components.loxone.controls.gate.cover import LoxoneGate

    gate = LoxoneGate(_control("Gate", {"position": "pos", "active": "act"}, details={"animation": animation}), None)
    assert gate.device_class == device_class


async def test_gate_end_positions_and_movement():
    from custom_components.loxone.controls.gate.cover import LoxoneGate

    gate = LoxoneGate(_control("Gate", {"position": "pos", "active": "act"}), None)
    sent = _quiet(gate)
    await gate.event_handler(SimpleNamespace(data={"pos": 0.0, gate._state_uuid: -1}))
    assert gate.is_closed and gate.is_closing
    gate.close_cover()
    await gate.event_handler(SimpleNamespace(data={"pos": 1.0}))
    gate.open_cover()
    assert sent == []


async def test_alarm_states_and_disarm():
    from custom_components.loxone.controls.alarm.alarm_control_panel import LoxoneAlarm

    alarm = LoxoneAlarm(name="Alarm", uuidAction="a-1", room="", cat="", states={}, isSecured=False, type="Alarm")
    sent = _quiet(alarm)
    alarm._armed_delay = 10
    assert alarm.alarm_state is AlarmControlPanelState.ARMING
    alarm._armed_delay = 0
    alarm._state, alarm._disabled_move = 1, 1
    assert alarm.alarm_state is AlarmControlPanelState.ARMED_HOME
    alarm._disabled_move = 0
    assert alarm.alarm_state is AlarmControlPanelState.ARMED_AWAY
    assert (alarm.armed_at, alarm.next_level_at, alarm.armed_delay, alarm.armed_delay_total_delay,
            alarm.disabled_move, alarm.level) == (0, 0, 0, 0.0, 0, 0.0)
    await alarm.async_alarm_disarm()
    assert sent == ["off"]


async def test_audio_zone_v1_state_and_commands():
    from custom_components.loxone.controls.audio_zone import AudioZoneV1

    zone = AudioZoneV1(_control("AudioZone", {"playState": "ps", "power": "pw"}))
    sent = _quiet(zone)
    assert zone.state is None
    await zone.event_handler(SimpleNamespace(data={"ps": 1, "unknown": 2}))
    assert zone.state is MediaPlayerState.PAUSED
    await zone.event_handler(SimpleNamespace(data={"ps": 0}))
    assert zone.state is MediaPlayerState.IDLE
    for command in ("async_media_pause", "async_media_stop", "async_media_next_track", "async_media_previous_track",
                    "async_turn_on", "async_volume_up"):
        await getattr(zone, command)()
    assert sent == ["pause", "pause", "next", "prev", "on", "volstep/5"]
    with pytest.raises(ValueError):
        await zone.async_select_source("Nothing")
