"""Setup errors, the integration-wide actions, unload, removal, the command
events on the bus and the groups of a Gen 1 Miniserver (__init__.py)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
import websockets
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from pyloxone_api.connection import LoxoneConnection
from pyloxone_api.exceptions import (LoxoneConnectionClosedOk, LoxoneConnectionError,
                                     LoxoneOutOfServiceException, LoxoneServiceUnAvailableError,
                                     LoxoneTwoStepError, LoxoneUnauthorisedError)
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.loxone as integration

SWITCH = "light.parlour_living_light_controller"


def _reloads(entry):
    return [t for t in entry._background_tasks if t.get_name().startswith("loxone reload")]


# --- setup errors -------------------------------------------------------------

@pytest.mark.parametrize(("error", "state"), [
    (LoxoneServiceUnAvailableError("restarting"), ConfigEntryState.SETUP_RETRY),
    (LoxoneTwoStepError("code", code=460, methods=["totp"], length=6), ConfigEntryState.SETUP_ERROR),
    (LoxoneUnauthorisedError("wrong"), ConfigEntryState.SETUP_ERROR),
    (OSError("unreachable"), ConfigEntryState.SETUP_RETRY),
    (LoxoneConnectionError("refused"), ConfigEntryState.SETUP_RETRY),
    (RuntimeError("odd"), ConfigEntryState.SETUP_RETRY),
])
async def test_setup_errors(hass, mock_connection, mock_entry, setup_loxone_entry, monkeypatch, error, state):
    async def _open(self, session=None, **kwargs):
        raise error

    monkeypatch.setattr(LoxoneConnection, "open", _open)
    entry = await setup_loxone_entry(mock_entry)
    assert entry.state is state
    if isinstance(error, LoxoneUnauthorisedError):
        assert any(flow["context"]["source"] == "reauth" for flow in hass.config_entries.flow.async_progress())


async def test_an_entry_without_options_gets_the_defaults(hass, mock_connection, setup_loxone_entry):
    entry = MockConfigEntry(domain="loxone", version=5, data={"token": "t"}, options={}, unique_id="TEST-SERIAL-0001")
    entry.add_to_hass(hass)
    await integration.async_set_options(hass, entry)
    assert entry.options["port"] == 8080
    assert entry.options["verify_ssl"] is True


# --- listening task -------------------------------------------------------------

@pytest.mark.parametrize("error", [
    LoxoneOutOfServiceException("service"), LoxoneConnectionError("gone"), LoxoneConnectionClosedOk("closed"),
    websockets.exceptions.ConnectionClosedOK(None, None), RuntimeError("odd"),
])
async def test_a_failed_connection_reloads_the_entry(hass, mock_connection, mock_entry, setup_loxone_entry,
                                                     monkeypatch, error):
    async def _run(self, on_state=None, callback=None, **kwargs):
        on_state("connected")
        raise error

    monkeypatch.setattr(LoxoneConnection, "run", _run)
    entry = await setup_loxone_entry(mock_entry)
    await hass.async_block_till_done()
    assert len(_reloads(entry)) == 1
    for task in _reloads(entry):
        task.cancel()


async def test_a_cancelled_connection_is_not_reloaded(hass, mock_connection, mock_entry, setup_loxone_entry,
                                                     monkeypatch):
    async def _run(self, on_state=None, callback=None, **kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(LoxoneConnection, "run", _run)
    entry = await setup_loxone_entry(mock_entry)
    await hass.async_block_till_done()
    assert _reloads(entry) == []


# --- actions ----------------------------------------------------------------------

async def test_refresh_token_failure_is_an_error(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)

    async def fail():
        raise LoxoneConnectionError("no answer")

    mock_entry.runtime_data.api.async_refresh_token = fail
    with pytest.raises(HomeAssistantError, match="Token refresh failed"):
        await hass.services.async_call("loxone", "refresh_token", {"config_entry_id": mock_entry.entry_id},
                                       blocking=True)


async def test_secured_command_to_an_entity(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    entry = er.async_get(hass).async_get(SWITCH)
    await hass.services.async_call("loxone", "event_secured_websocket_command",
                                   {"device": SWITCH, "value": "on", "code": "1234"}, blocking=True)
    assert {"uuid": entry.unique_id, "value": "on", "code": "1234"} in mock_connection.sent


async def test_commands_to_unknown_or_unloaded_entities_fail(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    with pytest.raises(HomeAssistantError, match="Unknown entity"):
        await hass.services.async_call("loxone", "event_websocket_command",
                                       {"device": "switch.nothing", "value": "on"}, blocking=True)
    other = MockConfigEntry(domain="loxone", unique_id="OTHER")
    other.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("switch", "loxone", "orphan", config_entry=other,
                                           suggested_object_id="orphan")
    with pytest.raises(HomeAssistantError, match="not loaded"):
        await hass.services.async_call("loxone", "event_websocket_command",
                                       {"device": "switch.orphan", "value": "on"}, blocking=True)


def test_control_notes_of_a_sub_control():
    structure = {"controls": {"a": {"subControls": {"a/b": {"hasControlNotes": True}}}}}
    assert integration._has_control_notes(structure, "a/b") is True
    assert integration._has_control_notes(structure, "x") is False


async def test_sync_areas_assigns_the_loxone_rooms(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    registry, areas = er.async_get(hass), ar.async_get(hass)

    for entry in list(registry.entities.values()):
        if entry.platform == "loxone" and entry.area_id:
            registry.async_update_entity(entry.entity_id, area_id=None)
    for area in list(areas.areas.values()):
        areas.async_delete(area.id)

    await hass.services.async_call("loxone", "sync_areas", {"create_areas": False}, blocking=True)
    assert areas.async_get_area_by_name("Parlour") is None

    await hass.services.async_call("loxone", "sync_areas", {"create_areas": True}, blocking=True)
    parlour = areas.async_get_area_by_name("Parlour")
    assert parlour is not None
    assert any(entry.area_id == parlour.id for entry in registry.entities.values() if entry.platform == "loxone")


async def test_the_reload_action_reloads_every_entry(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    first = mock_entry.runtime_data
    await hass.services.async_call("loxone", "reload", {}, blocking=True)
    assert mock_entry.state is ConfigEntryState.LOADED
    assert mock_entry.runtime_data is not first


# --- unload and removal -----------------------------------------------------------

async def test_unload_survives_a_failing_connection_task_and_cleanup(hass, mock_connection, mock_entry,
                                                                    setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    coordinator = mock_entry.runtime_data

    async def fails():
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            raise RuntimeError("cleanup went wrong") from None

    async def cleanup():
        raise RuntimeError("close failed")

    coordinator._listening_task = hass.async_create_task(fails())
    await asyncio.sleep(0)
    coordinator.async_cleanup = cleanup
    assert await hass.config_entries.async_unload(mock_entry.entry_id)


@pytest.mark.parametrize(("connected", "fails"), [(True, False), (False, False), (True, True)])
async def test_removal_invalidates_the_token_while_connected(hass, monkeypatch, connected, fails):
    killed = []

    async def kill():
        killed.append(True)
        if fails:
            raise LoxoneConnectionError("gone")

    api = SimpleNamespace(is_connected=connected, kill_token=kill)
    monkeypatch.setattr(integration, "entry_coordinator", lambda hass, entry_id: SimpleNamespace(api=api))

    def broken(hass, entry):
        raise RuntimeError("registry")

    monkeypatch.setattr(integration, "delete_all_issues", broken)
    await integration.async_remove_entry(hass, SimpleNamespace(entry_id="e"))
    assert killed == ([True] if connected else [])


# --- command events ----------------------------------------------------------------

async def test_command_events_on_the_bus(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    uuid = er.async_get(hass).async_get(SWITCH).unique_id
    hass.bus.async_fire("loxone_send", {"uuid": uuid, "value": None})
    hass.bus.async_fire("loxone_send_secured", {"uuid": uuid, "value": "on", "code": None})
    await hass.async_block_till_done()
    assert {"uuid": uuid, "value": "", "code": None} in mock_connection.sent
    assert {"uuid": uuid, "value": "on", "code": ""} in mock_connection.sent


async def test_a_failed_send_is_logged(hass, mock_connection, mock_entry, setup_loxone_entry, caplog):
    await setup_loxone_entry(mock_entry)
    uuid = er.async_get(hass).async_get(SWITCH).unique_id

    async def fail(*args):
        raise LoxoneConnectionError("closed")

    mock_entry.runtime_data.api.send_websocket_command = fail
    hass.bus.async_fire("loxone_send", {"uuid": uuid, "value": "on"})
    await hass.async_block_till_done(wait_background_tasks=False)
    await asyncio.sleep(0)
    await hass.async_block_till_done()
    assert "Could not send command" in caplog.text


# --- groups (Gen 1) ----------------------------------------------------------------

def _loxone_of_type(hass, *types):
    return sorted(state.entity_id for state in hass.states.async_all()
                  if state.attributes.get("platform") == "loxone" and state.attributes.get("device_type") in types)


async def _groups_settled(hass):
    await hass.async_block_till_done()
    await asyncio.sleep(0.2)
    await hass.async_block_till_done()


async def test_groups_of_a_gen1_miniserver(hass, mock_connection, mock_entry, setup_loxone_entry, loxapp3,
                                          monkeypatch):
    """Set up while Home Assistant runs (a new entry or a reload): the groups follow at once."""
    monkeypatch.setitem(loxapp3, "msInfo", {**loxapp3["msInfo"], "miniserverType": 0})
    await setup_loxone_entry(mock_entry)
    await _groups_settled(hass)

    assert hass.states.get("group.loxone_lights").attributes["entity_id"] == tuple(
        _loxone_of_type(hass, "LightControllerV2"))
    # The dimmer group has the dimmers, not the light controllers.
    dimmers = hass.states.get("group.loxone_dimmers")
    assert dimmers.attributes.get("entity_id", ()) == tuple(_loxone_of_type(hass, "Dimmer"))
    assert hass.states.get("group.loxone_group") is not None


async def test_groups_wait_until_home_assistant_has_started(hass, mock_connection, mock_entry, setup_loxone_entry,
                                                            loxapp3, monkeypatch):
    """Set up during startup: the groups are made once Home Assistant has started (the event has no data)."""
    from homeassistant.core import CoreState

    monkeypatch.setitem(loxapp3, "msInfo", {**loxapp3["msInfo"], "miniserverType": 1})
    hass.set_state(CoreState.starting)
    await setup_loxone_entry(mock_entry)
    await _groups_settled(hass)
    assert hass.states.get("group.loxone_group") is None
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await _groups_settled(hass)
    assert hass.states.get("group.loxone_group") is not None


@pytest.mark.parametrize("miniserver_type", [2, None])
async def test_no_groups_for_a_gen2_miniserver(hass, mock_connection, mock_entry, setup_loxone_entry, loxapp3,
                                               monkeypatch, miniserver_type):
    monkeypatch.setitem(loxapp3, "msInfo", {**loxapp3["msInfo"], "miniserverType": miniserver_type})
    await setup_loxone_entry(mock_entry)
    await _groups_settled(hass)
    assert hass.states.get("group.loxone_group") is None


async def test_without_token_and_password_the_credentials_are_asked(hass, mock_connection, setup_loxone_entry):
    entry = MockConfigEntry(domain="loxone", version=5, data={},
                            options={"host": "miniserver.test", "port": 8080, "username": "admin"},
                            unique_id="TEST-SERIAL-0001")
    await setup_loxone_entry(entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert any(flow["context"]["source"] == "reauth" for flow in hass.config_entries.flow.async_progress())


async def test_sync_areas_treats_an_odd_create_value_as_no(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    areas = ar.async_get(hass)
    for area in list(areas.areas.values()):
        areas.async_delete(area.id)
    await integration._async_sync_areas_with_loxone(hass, {"create_areas": "yes"})
    assert areas.async_get_area_by_name("Parlour") is None


async def test_messages_reach_the_audio_diagnostics_but_cannot_break_them(hass, mock_connection, mock_entry,
                                                                         setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    seen = []

    def feedback(message):
        seen.append(message)
        raise RuntimeError("collector broke")

    mock_entry.runtime_data.audio_diagnostics = SimpleNamespace(enabled=True, miniserver_feedback=feedback)
    uuid = er.async_get(hass).async_get(SWITCH).unique_id
    await mock_connection.callback({uuid: 1.0})
    assert seen == [{uuid: 1.0}]
