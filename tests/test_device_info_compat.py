"""Device infos on both sides of Home Assistant 2026.12.

Until 2026.11 a ``DeviceInfo`` is a dict; from 2026.12 on it is a dataclass,
and reading or setting it like a dict, as well as ``via_device`` (the
parent's identifier), are deprecated. These tests need no Home Assistant
test harness, so ``scripts/test-ha-latest`` runs them against the newest
Home Assistant too, where its plugin fails the run on any deprecation report.
"""

from __future__ import annotations

from types import SimpleNamespace

from homeassistant.helpers.device_registry import DeviceInfo

from custom_components.loxone.core import helpers
from custom_components.loxone.core.const import DOMAIN
from custom_components.loxone.core.helpers import device_info_fields, get_or_create_device, with_parent_device

PARENT = "parent-0000-0000-ffff000000000001"
CHILD = "child-00000-0000-ffff000000000002"


def test_the_fields_of_a_device_info():
    info = DeviceInfo(identifiers={(DOMAIN, CHILD)}, name="Kitchen", manufacturer="Loxone")
    assert device_info_fields(info) == {"identifiers": {(DOMAIN, CHILD)}, "name": "Kitchen", "manufacturer": "Loxone"}
    assert device_info_fields({"name": "Hall"}) == {"name": "Hall"}
    assert device_info_fields(None) == {}


def test_a_sub_control_device_names_its_parent_only_by_registry_id(monkeypatch):
    monkeypatch.setattr(helpers, "device_registry", {})
    monkeypatch.setattr(helpers, "parent_devices", {})
    info = get_or_create_device(CHILD, "Circuit", "Dimmer", "Kitchen", via_device=PARENT)
    fields = device_info_fields(info)
    assert "via_device" not in fields and "via_device_id" not in fields

    parent = SimpleNamespace(id="registry-id-of-the-parent")
    lookups = []

    def device_by_identifier(identifier, entry_id):
        lookups.append((identifier, entry_id))
        return parent

    monkeypatch.setattr(helpers.dr, "async_get", lambda hass: SimpleNamespace(
        async_get_device_by_identifier=device_by_identifier))
    resolved = device_info_fields(with_parent_device(object(), "entry-1", info))
    assert resolved["via_device_id"] == "registry-id-of-the-parent"
    assert resolved["name"] == "Circuit" and "via_device" not in resolved
    assert lookups == [((DOMAIN, PARENT), "entry-1")]


def test_without_a_registered_parent_the_device_stays_as_it_is(monkeypatch):
    monkeypatch.setattr(helpers, "device_registry", {})
    monkeypatch.setattr(helpers, "parent_devices", {})
    info = get_or_create_device(CHILD, "Circuit", "Dimmer", "Kitchen", via_device=PARENT)
    monkeypatch.setattr(helpers.dr, "async_get", lambda hass: SimpleNamespace(
        async_get_device_by_identifier=lambda identifier, entry_id: None))
    assert with_parent_device(object(), "entry-1", info) is info
    plain = get_or_create_device(PARENT, "Controller", "LightControllerV2", "Kitchen")
    assert with_parent_device(object(), "entry-1", plain) is plain


def test_a_recreated_device_forgets_its_old_parent(monkeypatch):
    monkeypatch.setattr(helpers, "device_registry", {})
    monkeypatch.setattr(helpers, "parent_devices", {})
    get_or_create_device(CHILD, "Circuit", "Dimmer", "Kitchen", via_device=PARENT)
    helpers.device_registry.pop(CHILD)
    get_or_create_device(CHILD, "Circuit", "Dimmer", "Kitchen")
    assert CHILD not in helpers.parent_devices


def test_entity_names_read_the_device_name():
    from custom_components.loxone.controls.i_room_controller_v2.sensor import (
        LoxoneRoomControllerOverrideSensor,
        LoxoneRoomControllerTemperatureSensor,
    )

    info = DeviceInfo(identifiers={(DOMAIN, CHILD)}, name="Kitchen")
    assert LoxoneRoomControllerTemperatureSensor("Kitchen Temperature", "t", info, CHILD).name == "Temperature"
    assert LoxoneRoomControllerOverrideSensor("Kitchen Override", "o", info, CHILD).name == "Override"


def test_the_miniserver_device():
    from custom_components.loxone.miniserver import MiniServer

    structure = {"msInfo": {"serialNr": "504F94A00001", "msName": "Home", "miniserverType": 2, "swVersion": "16.1"}}
    info = MiniServer(None, structure, None, configuration_url="http://192.0.2.1").device_info
    fields = device_info_fields(info)
    assert fields["identifiers"] == {(DOMAIN, "504F94A00001")}
    assert fields["serial_number"] == "504F94A00001"
    assert fields["configuration_url"] == "http://192.0.2.1"
