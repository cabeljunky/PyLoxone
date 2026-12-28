"""The opt-in audio diagnostics: the bounded on-disk journal and the
collector of one config entry (preference, events, export, failures).

The journal keeps only pseudonymised, validated records: nothing a user
could recognise (room names, uuids, tokens) reaches the disk.
"""

from __future__ import annotations

import datetime as dt
import json
import os

import pytest
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.helpers import entity_registry as er
from pyloxone_audio.diagnostic_events import DiagnosticEmitter
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.loxone.controls.audio_zone_v2 import diagnostics as module
from custom_components.loxone.controls.audio_zone_v2.diagnostics import (
    EntryAudioDiagnostics,
    RollingJournal,
    _safe_event,
)

ZONE = "a2000000-0000-0000-ffff000000000002"
STRUCTURE = {"controls": {
    ZONE: {"type": "AudioZoneV2", "uuidAction": ZONE, "details": {"playerid": 3},
           "states": {"volume": "s-volume", "playState": "s-play", "power": 5}},
    "no-player": {"type": "AudioZoneV2", "details": {"playerid": "x"}},
    "light": {"type": "Switch"},
    "odd": "not a control",
}}


def _rows(count=1, stage="feedback", **fields):
    rows = []
    emitter = DiagnosticEmitter(b"k" * 32, rows.append)
    emitter.enabled = True
    for _ in range(count):
        emitter.emit(stage, player=3, volume=20, transport="miniserver", **fields)
    return rows


def _shifted(row, **delta):
    return {**row, "utc": (dt.datetime.fromisoformat(row["utc"]) + dt.timedelta(**delta)).isoformat()}


# --- record validation ----------------------------------------------------------


def test_emitted_records_are_valid():
    (row,) = _rows()
    assert _safe_event(row)
    route = DiagnosticEmitter(b"k" * 32, lambda r: None).route("audio/3/play")
    assert _safe_event({**row, "route": route, "operation": "play", "shuffle": True})


@pytest.mark.parametrize("change", [
    {"schema": 2}, {"stage": "unknown"}, {"utc": "2026-01-01T00:00:00"}, {"utc": "yesterday"},
    {"sequence": -1}, {"sequence": True}, {"monotonic": float("inf")}, {"monotonic": "1"},
    {"player": "Kitchen"}, {"volume": -1}, {"shuffle": "yes"}, {"operation": "explode"},
    {"route": "jdev/sps/io/x/on"}, {"secret": "token"}, {"route": "audio/player-" + "0" * 20 + "/play" + "x" * 3000},
])
def test_records_with_odd_fields_are_refused(change):
    (row,) = _rows()
    assert not _safe_event({**row, **change})


def test_a_record_without_a_time_is_refused():
    (row,) = _rows()
    del row["utc"]
    assert not _safe_event(row)
    assert not _safe_event(["not", "a", "record"])


# --- the journal ----------------------------------------------------------------


def test_records_are_kept_read_back_and_exported(tmp_path):
    journal = RollingJournal(tmp_path / "audio")
    rows = _rows(3)
    journal.maintain(rows)
    assert oct((tmp_path / "audio").stat().st_mode & 0o777) == "0o700"
    report = journal.export()
    assert [r["sequence"] for r in report["events"]] == [1, 2, 3]
    assert report["coverage_oldest_utc"] == rows[0]["utc"]
    assert report["export_omitted_records"] == 0

    again = RollingJournal(tmp_path / "audio")
    assert len(again.export()["events"]) == 3
    assert again.stats["invalid_records"] == 0


def test_an_empty_journal_writes_nothing(tmp_path):
    journal = RollingJournal(tmp_path / "audio")
    journal.maintain([])
    assert not (tmp_path / "audio").exists()
    assert journal.export()["events"] == []


def test_segments_rotate_and_the_oldest_go_past_the_cap(tmp_path):
    journal = RollingJournal(tmp_path / "audio", disk_bytes=1200, segment_bytes=400)
    journal.maintain(_rows(12))
    names = sorted(p.name for p in (tmp_path / "audio").glob("events-*.jsonl"))
    assert len(names) >= 2
    assert journal.stats["rotated_records"] > 0
    assert sum((tmp_path / "audio" / n).stat().st_size for n in names) <= 1200
    # An append rewrites only the newest segment: the others keep name and content.
    before = {n: (tmp_path / "audio" / n).read_bytes() for n in names[:-1]}
    journal.maintain(_rows(1))
    for name, data in before.items():
        path = tmp_path / "audio" / name
        assert not path.exists() or path.read_bytes() == data


def test_expired_future_and_invalid_records(tmp_path):
    now = [dt.datetime.now(dt.UTC).timestamp()]
    journal = RollingJournal(tmp_path / "audio", clock=lambda: now[0])
    (row,) = _rows()
    journal.maintain([row, _shifted(row, days=-2), _shifted(row, hours=1), {"schema": 1}])
    assert journal.stats["expired_records"] == 1
    assert journal.stats["invalid_records"] == 2
    huge = RollingJournal(tmp_path / "small", segment_bytes=10)
    huge.maintain([row])
    assert huge.stats["invalid_records"] == 1

    now[0] += 2 * 86400
    assert journal.export()["events"] == []
    assert journal.stats["expired_records"] == 2
    assert not list((tmp_path / "audio").glob("events-*.jsonl"))


def test_a_record_from_the_future_on_disk_is_dropped(tmp_path):
    (row,) = _rows()
    RollingJournal(tmp_path / "audio").maintain([row])
    journal = RollingJournal(tmp_path / "audio", clock=lambda: dt.datetime.fromisoformat(row["utc"]).timestamp() - 3600)
    journal.maintain([])
    assert journal.stats["invalid_records"] == 1


def test_damaged_files_and_counters_are_read_safely(tmp_path):
    folder = tmp_path / "audio"
    RollingJournal(folder).maintain(_rows(2))
    (segment,) = folder.glob("events-*.jsonl")
    segment.write_bytes(segment.read_bytes() + b"{not json}\n" + b'{"partial": 1')
    (folder / "state.json").write_text(json.dumps({"expired_records": 4, "rotated_records": -1, "x": 1}))
    journal = RollingJournal(folder)
    assert len(journal.export()["events"]) == 2
    assert journal.stats["expired_records"] == 4
    assert journal.stats["rotated_records"] == 0
    assert journal.stats["invalid_records"] == 2

    (folder / "state.json").write_text("[1, 2]")
    assert RollingJournal(folder).export()["expired_records"] == 0


def test_abandoned_temporary_files_are_removed(tmp_path):
    folder = tmp_path / "audio"
    RollingJournal(folder).maintain(_rows())
    (folder / "state.json.tmp").write_text("x")
    (folder / "events-0000000000000009.jsonl.tmp").write_text("x")
    (folder / "notes.txt").write_text("kept")
    RollingJournal(folder).maintain([])
    assert sorted(p.name for p in folder.iterdir() if p.suffix == ".tmp") == []
    assert (folder / "notes.txt").exists()

    (folder / "state.json.tmp").mkdir()
    with pytest.raises(OSError, match="temporary file"):
        RollingJournal(folder).maintain([])


@pytest.mark.parametrize("make", ["file", "symlink", "crowded", "temporaries", "segments", "big"])
def test_an_unexpected_folder_is_refused(tmp_path, make):
    folder = tmp_path / "audio"
    if make == "file":
        folder.write_text("x")
    elif make == "symlink":
        (tmp_path / "elsewhere").mkdir()
        folder.symlink_to(tmp_path / "elsewhere")
    else:
        folder.mkdir()
        if make == "crowded":
            for i in range(257):
                (folder / f"f{i}").write_text("")
        elif make == "temporaries":
            for i in range(65):
                (folder / f"events-{i:016d}.jsonl.tmp").write_text("")
        elif make == "segments":
            for i in range(65):
                (folder / f"events-{i:016d}.jsonl").write_text("")
        else:
            (folder / "events-0000000000000000.jsonl").write_bytes(b"x" * 600)
    journal = RollingJournal(folder, disk_bytes=1000, segment_bytes=500)
    with pytest.raises(OSError):
        journal.maintain([])


def test_the_payload_cap_is_checked_when_reading(tmp_path):
    folder = tmp_path / "audio"
    folder.mkdir()
    for i in range(3):
        (folder / f"events-{i:016d}.jsonl").write_bytes(b"x" * 400)
    with pytest.raises(OSError, match="exceeds"):
        RollingJournal(folder, disk_bytes=1000, segment_bytes=500).maintain([])


def test_a_symlinked_segment_is_not_followed(tmp_path):
    folder = tmp_path / "audio"
    folder.mkdir()
    (tmp_path / "target").write_text("")
    (folder / "events-0000000000000000.jsonl").symlink_to(tmp_path / "target")
    with pytest.raises(OSError):
        RollingJournal(folder).maintain([])
    journal = RollingJournal(tmp_path / "other")
    journal.maintain(_rows())
    (segment,) = (tmp_path / "other").glob("events-*.jsonl")
    segment.unlink()
    segment.symlink_to(tmp_path / "target")
    with pytest.raises(OSError):
        journal._atomic(segment.name, b"")


def test_a_failed_write_leaves_the_disk_as_it_was(tmp_path, monkeypatch):
    folder = tmp_path / "audio"
    journal = RollingJournal(folder)
    journal.maintain(_rows(1))

    def broken(name, data):
        raise OSError("disk full")

    monkeypatch.setattr(journal, "_atomic", broken)
    with pytest.raises(OSError):
        journal.maintain(_rows(2))
    monkeypatch.undo()
    assert len(RollingJournal(folder).export()["events"]) == 1
    assert len(journal.export()["events"]) == 1


def test_a_partial_write_is_an_error(tmp_path, monkeypatch):
    journal = RollingJournal(tmp_path)
    real_fdopen = os.fdopen

    class Short:
        def __init__(self, fd, mode):
            self.file = real_fdopen(fd, mode)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.file.close()

        def fileno(self):
            return self.file.fileno()

        def write(self, data):
            return 0

    monkeypatch.setattr(module.os, "fdopen", Short)
    with pytest.raises(OSError, match="Partial"):
        journal._atomic("state.json", b"{}")
    assert not (tmp_path / "state.json.tmp").exists()


def test_the_export_keeps_the_newest_records_within_its_limit(tmp_path):
    journal = RollingJournal(tmp_path / "audio", export_bytes=1500)
    journal.maintain(_rows(20))
    report = journal.export()
    assert 0 < len(report["events"]) < 20
    assert report["export_omitted_records"] == 20 - len(report["events"])
    assert report["events"][-1]["sequence"] == 20


# --- the collector of an entry ----------------------------------------------------


@pytest.fixture
async def collector(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    entry = MockConfigEntry(domain="loxone", entry_id="entry-audio")
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("media_player", "loxone", ZONE, config_entry=entry,
                                           suggested_object_id="kitchen")
    diagnostics = EntryAudioDiagnostics(hass, entry, STRUCTURE)
    yield diagnostics
    await diagnostics.async_close()


async def test_zones_are_found_in_the_structure(collector):
    assert collector.players == {3: ZONE}
    assert collector.controls == {ZONE: 3}
    assert collector.states == {"s-volume": (3, "volume"), "s-play": (3, "playState")}


async def test_off_until_switched_on_then_everything_is_collected(hass, collector):
    changes = []
    collector.on_change = lambda: changes.append(collector.status)
    await collector.async_start()
    assert (collector.enabled, collector.status) == (False, "off")
    collector.emit("feedback", player=3)
    collector.miniserver_feedback({"s-volume": 30})
    assert collector.queue.empty()

    await collector.async_set_enabled(True)
    assert (collector.enabled, collector.status, collector.confirmed_preference) == (True, "collecting", True)
    assert collector.pending_preference is None and not collector.preference_restart_risk
    collector.emit("request", route="audio/3/play")
    collector.miniserver_feedback({"s-volume": 30, "s-play": 2, "s-other": 1, "s-volume-text": "x"})
    collector.miniserver_feedback("not a message")
    fields = collector.prepare_miniserver(f"jdev/sps/io/{ZONE}/volume/25")
    assert fields["volume"] == 25.0 and fields["player"] == 3
    collector.emit("send_attempt", **fields)
    for command in ("jdev/sps/io/other/play", f"jdev/sps/io/{ZONE}/on", "jdev/sps", 5, "x" * 600):
        assert collector.prepare_miniserver(command) is None
    hass.bus.async_fire(EVENT_CALL_SERVICE, {"domain": "media_player", "service": "volume_set",
                                             "service_data": {"entity_id": "media_player.kitchen",
                                                              "volume_level": 0.4}})
    hass.bus.async_fire(EVENT_CALL_SERVICE, {"domain": "media_player", "service": "media_seek",
                                             "service_data": {"entity_id": ["media_player.kitchen",
                                                                            "media_player.other"],
                                                              "seek_position": 12}})
    hass.bus.async_fire(EVENT_CALL_SERVICE, {"domain": "light", "service": "turn_on"})
    await hass.async_block_till_done()

    report = await collector.async_export()
    stages = [row["stage"] for row in report["events"]]
    assert stages[0] == "collection_started"
    assert {"request", "feedback", "send_attempt", "ha_service_request"} <= set(stages)
    assert stages.count("feedback") == 2
    services = [row for row in report["events"] if row["stage"] == "ha_service_request"]
    assert [(row["operation"], row.get("volume"), row.get("position")) for row in services] == [
        ("volume_set", 40.0, None), ("media_seek", None, 12)]  # media_player.other is not a Loxone zone
    assert report["enabled"] is True and report["status"] == "collecting"
    assert report["mapped_rooms"] == 1 and report["rooms"][0]["room"].startswith("room-")
    text = json.dumps(report)
    assert ZONE not in text and "entry-audio" not in text

    await collector.async_set_enabled(False)
    assert (collector.enabled, collector.status) == (False, "off")
    assert "off" in changes and "collecting" in changes


async def test_the_preference_and_its_key_survive_a_restart(hass, collector):
    await collector.async_start()
    await collector.async_set_enabled(True)
    await collector.async_close()
    again = EntryAudioDiagnostics(hass, collector.entry, STRUCTURE)
    await again.async_start()
    try:
        assert again.enabled
        assert again.emitter.alias("room", ZONE) == collector.emitter.alias("room", ZONE)
    finally:
        await again.async_close()


async def test_a_damaged_preference_gets_a_new_key(hass, collector, hass_storage):
    hass_storage["loxone_audio_diagnostics.entry-audio"] = {"version": 1, "data": {"key": "short", "enabled": True}}
    await collector.async_start()
    assert not collector.enabled
    assert len(collector._key) == 64


async def test_a_full_queue_drops_the_oldest(collector):
    await collector.async_start()
    await collector.async_set_enabled(True)
    collector._task.cancel()
    for _ in range(module.QUEUE_EVENTS + 5):
        collector.emit("feedback", player=3, volume=1)
    assert collector.dropped_queue >= 5
    assert collector.queue.qsize() == module.QUEUE_EVENTS


async def test_storage_failures_never_reach_playback(hass, collector, monkeypatch, caplog):
    def broken(*args):
        raise OSError("read only")

    monkeypatch.setattr(collector.journal, "maintain", broken)
    monkeypatch.setattr(collector.journal, "export", broken)
    await collector.async_start()
    assert collector.status == "storage_unavailable"
    await collector.async_set_enabled(True)
    collector.emit("feedback", player=3, volume=1)
    report = await collector.async_export()
    assert report["events"] == [] and report["storage_failures"] >= 2
    assert report["dropped_storage"] >= 1
    assert caplog.text.count("Audio diagnostics storage unavailable") == 1


async def test_a_preference_that_cannot_be_saved_is_retried(hass, collector, monkeypatch):
    await collector.async_start()

    async def refuse(data):
        raise OSError("disk")

    monkeypatch.setattr(collector.store, "async_save", refuse)
    await collector.async_set_enabled(True)
    assert collector.preference_restart_risk and collector.status == "storage_unavailable"
    monkeypatch.undo()
    await collector._retry_preference()
    assert collector.preference_restart_risk  # not before the retry interval
    collector._preference_retry_at = 0
    await collector._retry_preference()
    assert not collector.preference_restart_risk and collector.status == "collecting"


async def test_a_loading_failure_is_a_storage_failure(hass, collector, monkeypatch):
    async def broken():
        raise OSError("disk")

    monkeypatch.setattr(collector.store, "async_load", broken)
    await collector.async_start()
    assert collector.status == "storage_unavailable"


async def test_nothing_changes_after_closing(collector):
    await collector.async_start()
    await collector.async_close()
    await collector.async_set_enabled(True)
    assert not collector.enabled


def test_the_export_fits_the_diagnostics_download():
    row = _rows()[0]
    rows = [{**row, "sequence": i} for i in range(6000)]
    report = EntryAudioDiagnostics._bound_export({"events": rows, "export_omitted_records": 2})
    assert 0 < len(report["events"]) < 6000
    assert report["export_omitted_records"] == 2 + 6000 - len(report["events"])
    assert report["export_oldest_utc"] == report["events"][0]["utc"]
    assert EntryAudioDiagnostics._bound_export({"events": []})["export_oldest_utc"] is None
