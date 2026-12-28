"""loxone.import_statistics: the Miniserver's statisticV2 history as external statistics."""

from __future__ import annotations

import datetime as dt
import json
import struct
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.exceptions import ServiceValidationError

from custom_components.loxone.miniserver import statistics as si

FIXTURE = Path(__file__).parent / "fixtures" / "LoxAPP3_harness.json"
UUID = "5a000000-0000-0000-ffff000000000001"
STATISTIC = {"groups": [
    {"id": "1", "mode": 1, "dataPoints": [{"title": "Current", "format": "%.3f kW", "output": "actual"}]},
    {"id": "2", "mode": 2, "accumulated": True, "dataPoints": [
        {"title": "Grid export", "format": "%.3f kWh", "output": "totalNeg"},
        {"title": "Grid import", "format": "%.3f kWh", "output": "total"}]},
]}
UTC = dt.UTC


def _binary(*entries):
    return b"".join(struct.pack("<Id", ts, value) for ts, value in entries)


def test_parse_binary():
    data = _binary((1661983200, 0.0), (1661986800, 6.5))
    assert si.parse_binary(data) == [(1661983200, [0.0]), (1661986800, [6.5])]
    two = struct.pack("<Idd", 10, 1.0, 2.0)
    assert si.parse_binary(two, outputs=2) == [(10, [1.0, 2.0])]
    assert si.parse_binary(b"\x00\x01") == []  # incomplete


def test_accumulated_outputs_and_ids():
    outputs = si.accumulated_outputs({"statisticV2": STATISTIC})
    assert outputs == [
        {"group": "2", "output": "totalNeg", "title": "Grid export", "unit": "kWh"},
        {"group": "2", "output": "total", "title": "Grid import", "unit": "kWh"},
    ]
    assert si.accumulated_outputs({}) == []
    assert si.statistic_id(UUID, "totalNeg") == "loxone:5a000000_0000_0000_ffff000000000001_totalneg"


def test_hourly_sums_and_months():
    rows = si.hourly_sums([(7200, [2.0]), (3600, [1.5]), (10900, [0.5])])
    assert [(r["start"].hour, r["sum"]) for r in rows] == [(1, 1.5), (2, 3.5), (3, 4.0)]
    ranges = si.month_ranges(dt.datetime(2026, 11, 15, tzinfo=UTC), dt.datetime(2027, 1, 3, tzinfo=UTC))
    assert [dt.datetime.fromtimestamp(a, UTC).date().isoformat() for a, _ in ranges] == [
        "2026-11-15", "2026-12-01", "2027-01-01"]
    assert dt.datetime.fromtimestamp(ranges[0][1], UTC) == dt.datetime(2026, 11, 30, 23, 59, 59, tzinfo=UTC)


@pytest.fixture
def loxapp3() -> dict:
    structure = json.loads(FIXTURE.read_text(encoding="utf-8"))
    structure["controls"][UUID] = {"name": "Grid", "type": "Meter", "uuidAction": UUID, "room": "", "cat": "",
                                   "details": {"type": "bidirectional"}, "statisticV2": STATISTIC,
                                   "states": {"actual": f"{UUID}-actual", "total": f"{UUID}-total"}}
    return structure


async def test_import_action(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    hass.config.components.add("recorder")
    since = int(dt.datetime(2026, 12, 1, tzinfo=UTC).timestamp())
    requests = []

    async def get(self, command):
        requests.append(command)
        if "getStatisticInfo" in command:
            return json.dumps({"LL": {"control": command, "value": [{"id": 2, "activeSince": since}],
                                      "Code": "200"}}).encode()
        if command.endswith("/totalNeg"):
            return _binary((since, 1.0), (since + 3600, 2.0))
        return _binary((since, 0.5))

    mock_connection_api = mock_entry.runtime_data.api
    mock_connection_api.scheme = "https"
    with patch.object(si.StatisticsClient, "get", get), \
            patch("homeassistant.components.recorder.statistics.async_add_external_statistics") as add:
        result = await hass.services.async_call("loxone", "import_statistics", {"uuid": UUID}, blocking=True,
                                                return_response=True)
    assert result == {"imported": {"loxone:5a000000_0000_0000_ffff000000000001_totalneg": 2,
                                   "loxone:5a000000_0000_0000_ffff000000000001_total": 1}}
    assert requests[0] == f"jdev/sps/getStatisticInfo/{UUID}"
    assert any(f"getStatistic/{UUID}/diff/{since}/" in r and r.endswith("/hour/2/total") for r in requests)
    metadata, rows = add.call_args_list[0].args[1:]
    assert metadata["name"] == "Grid Grid export" and metadata["unit_of_measurement"] == "kWh"
    assert metadata["has_sum"] is True and metadata["source"] == "loxone"
    assert [r["sum"] for r in rows] == [1.0, 3.0]


async def test_unencrypted_is_refused(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    hass.config.components.add("recorder")
    mock_entry.runtime_data.api.scheme = "http"
    with pytest.raises(ServiceValidationError, match="allow_unencrypted"):
        await hass.services.async_call("loxone", "import_statistics", {"uuid": UUID}, blocking=True,
                                       return_response=True)


async def test_control_without_statistics(hass, mock_connection, mock_entry, setup_loxone_entry):
    await setup_loxone_entry(mock_entry)
    hass.config.components.add("recorder")
    other = next(uuid for uuid in mock_entry.runtime_data.api.structure_file["controls"]
                 if uuid != UUID)
    with pytest.raises(ServiceValidationError, match="no accumulated statistics"):
        await hass.services.async_call("loxone", "import_statistics", {"uuid": other}, blocking=True,
                                       return_response=True)


async def _call(hass, data):
    return await hass.services.async_call("loxone", "import_statistics", data, blocking=True, return_response=True)


async def test_the_control_has_to_be_found(hass, mock_connection, mock_entry, setup_loxone_entry):
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er

    await setup_loxone_entry(mock_entry)
    with pytest.raises(HomeAssistantError, match="recorder"):
        await _call(hass, {"uuid": UUID})
    hass.config.components.add("recorder")
    er.async_get(hass).async_get_or_create("sensor", "other", "x", suggested_object_id="foreign")
    with pytest.raises(ServiceValidationError, match="not a Loxone entity"):
        await _call(hass, {"entity_id": "sensor.foreign"})
    with pytest.raises(ServiceValidationError, match="Give entity_id or uuid"):
        await _call(hass, {})
    with pytest.raises(ServiceValidationError, match="No Loxone control"):
        await _call(hass, {"uuid": "0f000000-0000-0000-ffff000000000099"})
    with pytest.raises(ServiceValidationError, match="No Loxone control"):
        await _call(hass, {"uuid": UUID, "config_entry_id": "other"})


async def test_import_by_entity_and_empty_or_failing_answers(hass, mock_connection, mock_entry, setup_loxone_entry):
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er

    await setup_loxone_entry(mock_entry)
    hass.config.components.add("recorder")
    mock_entry.runtime_data.api.scheme = "https"
    entity_id = next(e.entity_id for e in er.async_get(hass).entities.values() if e.unique_id.startswith(UUID))
    since = int(dt.datetime(2026, 12, 1, tzinfo=UTC).timestamp())

    async def get(self, command):
        if "getStatisticInfo" in command:
            return json.dumps({"LL": {"control": command, "value": [{"id": 2, "activeSince": since},
                                                                     {"id": 3, "activeSince": 0}],
                                      "Code": "200"}}).encode()
        # An LL error instead of binary data: no rows.
        return json.dumps({"LL": {"control": command, "value": "", "Code": "200"}}).encode()

    with patch.object(si.StatisticsClient, "get", get):
        assert await _call(hass, {"entity_id": entity_id}) == {"imported": {}}

    class FailingClient:
        def get(self, path):
            raise OSError("refused")

    client = si.StatisticsClient.__new__(si.StatisticsClient)
    client._client = FailingClient()
    with pytest.raises(HomeAssistantError, match="getStatisticInfo failed"):
        await client.get(f"jdev/sps/getStatisticInfo/{UUID}")


def test_unit_classes():
    assert si._unit_class("kWh") == "energy"
    assert si._unit_class("m³") == "volume"
    assert si._unit_class("kW") == "power"
    assert si._unit_class("lx") is None
