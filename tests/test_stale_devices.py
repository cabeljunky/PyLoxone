"""Devices whose control is gone from the Loxone configuration (rule stale-devices).

At setup the entry leaves every device none of whose identifiers is in
the structure file; the user may delete such a device by hand, but not
one that is still there (it would come back at the next start).
"""

from __future__ import annotations

import pytest
from homeassistant.helpers import device_registry as dr

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.loxone import async_remove_config_entry_device
from custom_components.loxone.core.const import DOMAIN
from custom_components.loxone.core.devices import configuration_changed, is_current

# A control of tests/fixtures/LoxAPP3.json (the Entrance Alarm).
CURRENT = "63746c3a-019c-96d6-ffff-0416c61726d30001c1"
GONE = "0badc0de-0000-0000-ffff000000000001"


def test_identifier_forms():
    known = {CURRENT, "1f000048-0000-4000-ffff000000000048/AI2"}
    serials = {"TEST-SERIAL-0001"}
    assert is_current(CURRENT, known, serials)
    assert is_current(f"{CURRENT}/sensors", known, serials)
    assert is_current("1f000048-0000-4000-ffff000000000048/AI2", known, serials)
    assert is_current(f"TEST-SERIAL-0001_{CURRENT}", known, serials)
    assert is_current("TEST-SERIAL-0001", known, serials)
    assert not is_current(GONE, known, serials)
    assert not is_current(f"{GONE}/sensors", known, serials)
    # The serial alone does not keep an Intercom of a removed control.
    assert not is_current(f"TEST-SERIAL-0001_{GONE}", known, serials)


async def test_gone_devices_are_removed_at_setup(hass, mock_connection, mock_entry, setup_loxone_entry):
    mock_entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    gone = registry.async_get_or_create(config_entry_id=mock_entry.entry_id, identifiers={(DOMAIN, GONE)},
                                        name="Old blind")
    other = registry.async_get_or_create(config_entry_id=mock_entry.entry_id, identifiers={("other", GONE)},
                                         name="Not ours")

    await setup_loxone_entry(mock_entry)

    assert registry.async_get(gone.id) is None
    assert registry.async_get(other.id) is not None
    current = registry.async_get_device_by_identifier((DOMAIN, CURRENT), mock_entry.entry_id)
    assert current is not None
    assert current.config_entry_id == mock_entry.entry_id


async def test_only_gone_devices_may_be_deleted(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    registry = dr.async_get(hass)
    current = registry.async_get_device_by_identifier((DOMAIN, CURRENT), mock_entry.entry_id)
    assert await async_remove_config_entry_device(hass, mock_entry, current) is False

    gone = registry.async_get_or_create(config_entry_id=mock_entry.entry_id, identifiers={(DOMAIN, GONE)},
                                        name="Old blind")
    assert await async_remove_config_entry_device(hass, mock_entry, gone) is True


async def test_an_entry_without_unique_id_gets_the_serial(hass, mock_connection, mock_entry, setup_loxone_entry):
    """Entries made before the unique ID get the Miniserver's serial number at setup."""
    entry = MockConfigEntry(domain=DOMAIN, version=mock_entry.version, data=dict(mock_entry.data),
                            options=dict(mock_entry.options))
    assert entry.unique_id is None
    await setup_loxone_entry(entry)
    # The fixture's serial TEST-SERIAL-0001 without separators.
    assert entry.unique_id == "TESTSERIAL0001"


@pytest.mark.parametrize(
    ("old", "new", "changed"),
    [
        ({"lastModified": "2026-01-01 10:00:00"}, {"lastModified": "2026-01-01 10:00:00"}, False),
        ({"lastModified": "2026-01-01 10:00:00"}, {"lastModified": "2026-02-01 08:00:00"}, True),
        ({"controls": {"a": {"type": "Switch", "name": "Lamp"}}},
         {"controls": {"a": {"type": "Switch", "name": "Lamp"}}}, False),
        ({"controls": {"a": {"type": "Switch", "name": "Lamp"}}},
         {"controls": {"a": {"type": "Switch", "name": "Lamp"}, "b": {"type": "Dimmer", "name": "Spot"}}}, True),
        ({"controls": {"a": {"type": "Switch", "name": "Lamp"}}},
         {"controls": {"a": {"type": "Switch", "name": "Ceiling lamp"}}}, True),
        (None, {"controls": {}}, False),
    ],
)
def test_configuration_changed(old, new, changed):
    assert configuration_changed(old, new) is changed
