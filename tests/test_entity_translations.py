"""Entity names from the code are translated (rule entity-translations).

An entity whose name on its device is one the integration gives itself
("Charging", "Online") gets a translation key: Home Assistant shows it in
the user's language. A new entity ID comes from the name in the language
Home Assistant uses for entity IDs (English, or the user's language when
Home Assistant allows it); an existing entity keeps its ID. Names from the
structure file are not translated.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.generated import languages
from homeassistant.util import slugify

WALLBOX = "5e1ec702-0001-4a7b-9c3d-1a2b3c4d5e71"
SNAPSHOTS = Path(__file__).parent / "snapshots"
TRANSLATIONS = Path(__file__).parents[1] / "custom_components" / "loxone" / "translations"


async def test_names_follow_the_language(hass, mock_connection, mock_entry, setup_loxone_entry):
    hass.config.language = "de"
    await setup_loxone_entry(mock_entry)
    registry = er.async_get(hass)

    entity_id = registry.async_get_entity_id("binary_sensor", "loxone", f"{WALLBOX}-charging")
    entry = registry.async_get(entity_id)
    assert entry.translation_key == "charging"
    assert hass.states.get(entity_id).attributes["friendly_name"] == "Wallbox Lädt"
    expected = "lädt" if "de" in languages.NATIVE_ENTITY_IDS else "charging"
    assert entity_id == f"binary_sensor.parlour_wallbox_{slugify(expected)}"

    # A name of the structure file (the control itself) stays as it is.
    assert hass.states.get("alarm_control_panel.hall_entrance_alarm").attributes["friendly_name"] == "Entrance Alarm"


async def test_an_existing_entity_keeps_its_id(hass, mock_connection, mock_entry, setup_loxone_entry):
    mock_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create("binary_sensor", "loxone", f"{WALLBOX}-charging", config_entry=mock_entry,
                                       suggested_object_id="parlour_wallbox_charging")
    hass.config.language = "de"
    await setup_loxone_entry(mock_entry)
    assert registry.async_get(old.entity_id).translation_key == "charging"
    assert old.entity_id == "binary_sensor.parlour_wallbox_charging"


@pytest.mark.parametrize("language", ["de", "nl"])
def test_every_entity_name_is_translated(language):
    english = json.loads((TRANSLATIONS / "en.json").read_text())["entity"]
    other = json.loads((TRANSLATIONS / f"{language}.json").read_text())["entity"]
    missing = [f"{platform}.{key}" for platform, keys in english.items() for key in keys
               if "name" in keys[key] and "name" not in other.get(platform, {}).get(key, {})]
    assert missing == []


def test_translated_entities_take_their_icon_from_icons_json():
    """Rule icon-translations: an entity with a translation key has no icon of its own in the code."""
    icons = json.loads((TRANSLATIONS.parent / "icons.json").read_text())["entity"]
    in_code = []
    for snapshot in SNAPSHOTS.glob("controls_*.json"):
        for entity in json.loads(snapshot.read_text()):
            if "registry" not in entity:
                continue
            key = entity["registry"]["translation_key"]
            if key and entity["registry"]["original_icon"] and key in icons.get(entity["domain"], {}):
                in_code.append(f"{snapshot.stem}: {entity['entity_id']}")
    assert in_code == []
