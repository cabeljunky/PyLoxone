"""The moods of a LightControllerV2 become scenes (option "Generate scenes")."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

LIGHT = "light.parlour_living_light_controller"


async def _generate(hass, mock_entry: MockConfigEntry, setup_loxone_entry, moods=None, **options):
    entry = MockConfigEntry(domain=mock_entry.domain, version=mock_entry.version, data={},
                            options={**mock_entry.options, "generate_scenes": True, **options},
                            unique_id=mock_entry.unique_id)
    await setup_loxone_entry(entry)
    controller = hass.data["light"].get_entity(LIGHT)
    if moods is not None:
        controller._moodlist = moods
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=entry.options["generate_scenes_delay"] + 1))
    await hass.async_block_till_done()
    return controller


async def test_every_mood_becomes_a_scene(hass, mock_connection, mock_entry, setup_loxone_entry):
    controller = await _generate(hass, mock_entry, setup_loxone_entry,
                                 [{"id": 1, "name": "Bright"}, {"id": 778, "name": "Off"}])

    scenes = {s.attributes["friendly_name"]: s.entity_id for s in hass.states.async_all("scene")}
    assert set(scenes) == {"Living Light Controller-Bright", "Living Light Controller-Off"}

    events = []
    hass.bus.async_listen("loxone_send", lambda event: events.append(event.data))
    await hass.services.async_call("scene", "turn_on", {"entity_id": scenes["Living Light Controller-Bright"]},
                                   blocking=True)
    await hass.async_block_till_done()
    assert events == [{"uuid": controller.uuidAction, "value": "changeTo/1"}]


async def test_colour_pickers_of_the_controller_make_no_scenes(hass, mock_connection, mock_entry, setup_loxone_entry,
                                                              caplog):
    """Its colour pickers carry the type "LightControllerV2" too, but have no moods."""
    await _generate(hass, mock_entry, setup_loxone_entry, [{"id": 1, "name": "Bright"}],
                    generate_lightcontroller_subcontrols=True)
    pickers = [entity for entity in hass.data["light"].entities
               if getattr(entity, "type", None) == "LightControllerV2" and entity.effect_list is None]
    assert pickers  # the case of the error
    assert {s.attributes["friendly_name"] for s in hass.states.async_all("scene")} == {"Living Light Controller-Bright"}
    assert "Error doing job" not in caplog.text and "NoneType" not in caplog.text


async def test_no_moods_no_scenes(hass, mock_connection, mock_entry, setup_loxone_entry):
    await _generate(hass, mock_entry, setup_loxone_entry, [])
    assert hass.states.async_all("scene") == []


async def test_scenes_are_off_by_default(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=10))
    await hass.async_block_till_done()
    assert hass.states.async_all("scene") == []


async def test_without_the_light_platform_nothing_is_generated():
    from types import SimpleNamespace

    from custom_components.loxone.platforms import scene

    assert await scene.async_setup_platform(None, {}, None) is True
    scheduled, added = [], []
    hass = SimpleNamespace(data={}, loop=SimpleNamespace(call_later=lambda delay, cb: scheduled.append(cb)),
                           async_create_task=lambda coro: coro)
    entry = SimpleNamespace(options={"generate_scenes": True, "generate_scenes_delay": 0})
    await scene.async_setup_entry(hass, entry, added.extend)
    await scheduled[0]()
    assert added == []


def test_a_controller_of_another_entry_is_not_used():
    from types import SimpleNamespace

    from custom_components.loxone.platforms.scene import _belongs_to_entry

    entity = SimpleNamespace(platform=SimpleNamespace(config_entry=SimpleNamespace(entry_id="other")))
    assert not _belongs_to_entry(entity, SimpleNamespace(entry_id="this"))
    assert not _belongs_to_entry(SimpleNamespace(), SimpleNamespace(entry_id="this"))
