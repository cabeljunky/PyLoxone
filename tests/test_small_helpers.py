"""Edge cases of the small parsing helpers: values that are missing, of the
wrong kind or not numbers are skipped instead of failing."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from custom_components.loxone.controls.ac_control import names as ac_names
from custom_components.loxone.controls.ac_control import pause_reasons
from custom_components.loxone.controls.audio_zone import favourites
from custom_components.loxone.controls.central_objects.members import central_objects
from custom_components.loxone.controls.daytimer import _clock, entry_value_text, mode_name
from custom_components.loxone.controls.light_controller import parse_color, parse_scenes
from custom_components.loxone.controls.light_controller_v2 import mood_ids, mood_names
from custom_components.loxone.controls.light_controller_v2.scene_parsing import parse_hsv, scene_names
from custom_components.loxone.controls.pushbutton import _int
from custom_components.loxone.controls.ventilation.fan import ventilation_modes
from custom_components.loxone.controls.wallbox_manager import limit_reasons, parse_node_values
from custom_components.loxone.core.entry import entry_coordinator
from custom_components.loxone.core.helpers import lox2hass_mapped, parse_control_lock
from custom_components.loxone.miniserver import ConfigDataClass as LoxConfig


def test_light_levels_are_clamped():
    assert lox2hass_mapped(-5, 0, 100) == 0
    assert lox2hass_mapped(150, 0, 100) == 255
    assert lox2hass_mapped(50, 0, 100) == 127.5


def test_a_lock_given_as_a_number_in_text():
    assert parse_control_lock("1") == parse_control_lock(1)


def test_scene_and_colour_text():
    assert scene_names(None) == {}
    assert parse_hsv({"text": "hsv(10,20,30)"}) == (10.0, 20.0, 30.0)
    assert parse_hsv("hsv(1,2)") is None
    assert parse_scenes(None) == {}
    assert parse_color(None) is None
    assert parse_color("hsv(a,b,c)") is None


def test_lists_with_odd_items():
    assert mood_names(json.dumps([{"id": "x"}, {"id": 1, "name": "On"}, "y"])) == {1: "On"}
    assert mood_ids(json.dumps([1, "x", None])) == [1]
    assert ventilation_modes({"modes": [{"id": "x", "name": "Bad"}, {"id": 1, "name": "Ok"}, {"name": ""}]}) == {1: "Ok"}
    assert ac_names(json.dumps(["Low", {"id": 4, "name": "High"}])) == {1: "Low", 4: "High"}
    assert favourites("not json") == {}
    assert central_objects(None) == []
    assert _int("x") is None


def test_daytimer_texts():
    assert mode_name({}, "x") == "x"
    assert _clock("x") == "?"
    assert entry_value_text({"type": "Daytimer", "details": {"analog": True}}, "x") is None
    assert entry_value_text({"type": "Daytimer", "details": {"analog": True, "format": "%.1f°C"}}, 21) == "21 °C"
    assert entry_value_text({"type": "IRCDaytimer"}, 1)


def test_wallbox_manager_replies():
    assert limit_reasons(None) is None
    body = json.dumps({"LL": {"Code": "200", "value": json.dumps({"n1": {"used": 1}})}}).encode()
    assert "n1" in parse_node_values(body)
    with pytest.raises(ValueError, match="code 500"):
        parse_node_values(json.dumps({"LL": {"Code": "500"}}))
    with pytest.raises(ValueError, match="no node values"):
        parse_node_values(json.dumps({"LL": {"Code": "200", "value": [1]}}))


def test_pause_reasons():
    assert pause_reasons(None) is None
    assert pause_reasons(0) == "none"


def test_structure_file_access_before_it_is_read():
    config = LoxConfig()
    assert config.get("msInfo", 1) == 1
    assert "msInfo" not in config
    with pytest.raises(KeyError):
        config["msInfo"]


def test_coordinator_of_an_entry_of_another_integration():
    other = SimpleNamespace(domain="hue", runtime_data="x")
    hass = SimpleNamespace(config_entries=SimpleNamespace(async_get_entry=lambda entry_id: other))
    assert entry_coordinator(hass, "e") is None
