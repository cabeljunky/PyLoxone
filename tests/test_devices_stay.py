"""Every device the integration makes is still current for the stale-device
removal, so that a restart never removes and recreates a device.

A device that is removed at every start gets a new device id each time,
and the automations, scripts and dashboards that use the old id break
("Unknown device"). Checked over every structure file of the tests; needs
the pytest_homeassistant_custom_component harness (through ``real_entry``).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.helpers import device_registry as dr

from custom_components.loxone.core.devices import device_is_current
from tests.test_real_structure_shapes import real_entry  # noqa: F401 (fixture)

FIXTURES = Path(__file__).parent / "fixtures"
STRUCTURES = ["LoxAPP3_harness.json", "LoxAPP3_real_shapes.json", "LoxAPP3_real_shapes_2.json",
              "LoxAPP3_spec_types.json"]


@pytest.fixture(params=STRUCTURES)
def loxapp3(request) -> dict:
    return json.loads((FIXTURES / request.param).read_text(encoding="utf-8"))


async def test_no_device_of_the_setup_counts_as_gone(hass, real_entry, loxapp3):  # noqa: F811
    serials = {(loxapp3.get("msInfo") or {}).get("serialNr")} - {None}
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), real_entry.entry_id)
    assert devices
    gone = sorted((device.name, sorted(device.identifiers)) for device in devices
                  if not device_is_current(device, loxapp3, serials))
    assert gone == []
