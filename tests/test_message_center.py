"""The Message Center sensor: its entries become repairs (see site-docs/message-center.md)."""

from __future__ import annotations

import json
from types import SimpleNamespace

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

MESSAGE_CENTER = "4d536763-7474-6c63-ffff-4d536774746c6301"
CHANGED = "4d536763-6867-2020-ffff-4d53686720202001"
SENSOR = "63746c3a-0109-96d7-ffff-572617475726000009"  # InfoOnlyAnalog "Temperature Parlour"


def _entry(entry_uuid, severity, historic=False):
    return {"entryUuid": entry_uuid, "severity": severity, "isHistoric": historic, "affectedUuids": [SENSOR],
            "sourceUuid": SENSOR, "desc": "Battery low<br><br>Further details can be found under the following link.",
            "helpLink": "https://example.invalid/help", "title": "Battery", "eventId": 1,
            "affectedName": "Sensor", "timestamps": [1_700_000_000]}


async def test_message_center_entries_become_repairs(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    entity_id = er.async_get(hass).async_get_entity_id("sensor", "loxone", MESSAGE_CENTER)
    sensor = hass.data["sensor"].get_entity(entity_id)
    issues = ir.async_get(hass)
    ir.async_create_issue(hass, "loxone", "gone", is_fixable=False, severity=ir.IssueSeverity.WARNING,
                          translation_key="loxone_device_status")
    # Other repairs of the integration are not the Message Center's to remove.
    ir.async_create_issue(hass, "loxone", f"https_available_{mock_entry.entry_id}", is_fixable=False,
                          severity=ir.IssueSeverity.WARNING, translation_key="https_available")
    # Nor the entries of another Miniserver.
    ir.async_create_issue(hass, "loxone", "other-ms", is_fixable=False, severity=ir.IssueSeverity.WARNING,
                          translation_key="loxone_device_status", data={"config_entry_id": "another-entry"})

    # The Miniserver says its entries changed: the sensor asks for them.
    await sensor.event_handler(SimpleNamespace(data={CHANGED: 46_000_000.0}))
    await hass.async_block_till_done()
    assert {"uuid": MESSAGE_CENTER, "value": "getEntries/2", "code": None} in mock_connection.sent

    entries = {"entries": [_entry("e-1", 2), _entry("e-2", 4), _entry("e-3", 3), _entry("e-old", 2, historic=True)]}
    await sensor.event_handler(SimpleNamespace(data={"control": f"jdev/sps/io/{MESSAGE_CENTER}/getEntries/2",
                                                     "value": json.dumps(entries)}))
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state.state == "4"
    assert state.attributes["status"] == {2: 1, 4: 1, 3: 1}
    assert issues.async_get_issue("loxone", "e-2").severity is ir.IssueSeverity.CRITICAL
    assert issues.async_get_issue("loxone", "e-3").severity is ir.IssueSeverity.ERROR
    issue = issues.async_get_issue("loxone", "e-1")
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.learn_more_url == "https://example.invalid/help"
    assert "more-info-entity-id=sensor.parlour_temperature_parlour" in issue.translation_placeholders["description"]
    assert issue.translation_placeholders["entity_id"] == "sensor.parlour_temperature_parlour"
    assert issues.async_get_issue("loxone", "gone") is None
    assert issues.async_get_issue("loxone", f"https_available_{mock_entry.entry_id}") is not None
    assert issues.async_get_issue("loxone", "other-ms") is not None
    assert issue.data["config_entry_id"] == mock_entry.entry_id
    assert issues.async_get_issue("loxone", "e-old") is None

    # An older "changed" than the last update asks for nothing.
    mock_connection.sent.clear()
    await sensor.event_handler(SimpleNamespace(data={CHANGED: 1.0}))
    await hass.async_block_till_done()
    assert mock_connection.sent == []

    # A value of the sensor itself is kept as the active entries.
    await sensor.event_handler(SimpleNamespace(data={MESSAGE_CENTER: 2}))
    assert sensor._active_entries == 2
