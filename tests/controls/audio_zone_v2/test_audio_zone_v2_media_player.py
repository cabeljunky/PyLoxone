"""The AudioZoneV2 media player with an Audioserver: metadata, cover art,
playback commands, modes, sources, browse, search, seek and announcements.

The Audioserver (PyLoxone-Audio) is replaced by fakes; the source selection,
seek and announcement algorithms of PyLoxone-Audio have their own tests.
These tests cover what the entity decides: when a control is offered, which
request is sent, and that a failure becomes a translated Home Assistant error
without a retry.
"""

from __future__ import annotations

import logging

import asyncio
import datetime as dt
from dataclasses import replace
from types import SimpleNamespace

import pytest
from homeassistant.components.media_player import BrowseError, MediaPlayerState, RepeatMode, SearchError
from homeassistant.components.media_player import MediaPlayerEntityFeature as F
from homeassistant.components.media_player import SearchMediaQuery
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pyloxone_audio import selection as audio_selection
from pyloxone_audio.catalogue import CatalogueTarget
from pyloxone_audio.models import MediaNode, SearchResult
from pyloxone_audio.native import AudioCommandError, AudioRepeatMode, AudioZoneMetadata
from pyloxone_audio.radio import RadioTarget

from custom_components.loxone.controls.audio_zone_v2 import announcement as audio_announcement
from custom_components.loxone.controls.audio_zone_v2 import media_player as module
from custom_components.loxone.controls.audio_zone_v2 import sources as audio_sources
from custom_components.loxone.controls.audio_zone_v2.media_player import (
    LoxoneAudioZoneV2,
    audio_zone_play_media_command,
    disabled_features,
    play_state_to_media_player_state,
)
from custom_components.loxone.controls.audio_zone_v2.radio import RADIO_MEDIA_TYPE

UUID = "a2000000-0000-0000-ffff000000000002"
STATES = {name: f"s-{name}" for name in ("playState", "power", "volume", "volumeStep")}
NOW = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC)
# Native permission bits: seek 32, shuffle 2048, repeat 4096 | 8192.
ALL_PERMISSIONS = 32 | 2048 | 4096 | 8192


def _track(**changes) -> AudioZoneMetadata:
    row = AudioZoneMetadata(
        player_id=3, title="Song", artist="Artist", album="Album", cover_url="http://as/cover.jpg",
        audio_path="spotify:track:1", source="Spotify", event_active=False, event_idle=True,
        position=10.0, duration=200.0, position_updated_at=NOW, playback_mode="play", received_at=NOW,
        playback_restrictions=ALL_PERMISSIONS, native_mode="play", shuffle=False, repeat=AudioRepeatMode.OFF,
        shuffle_switch_supported=True,
    )
    return replace(row, **changes)


class FakeMetadata:
    def __init__(self, row: AudioZoneMetadata | None = None) -> None:
        self.rows = {3: row} if row is not None else {}
        self.listeners: list = []
        self.ensured = 0

    def get(self, player):
        return self.rows.get(player)

    def async_add_listener(self, player, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    def artwork_url(self, url):
        return url

    async def async_ensure_snapshot(self, commands, player, *, is_current):
        self.ensured += 1
        assert is_current()

    def push(self, row):
        self.rows[3] = row
        for listener in list(self.listeners):
            listener()


class FakeCommands:
    def __init__(self) -> None:
        self.source_fences: dict = {}
        self.announcement_fences: dict = {}
        self.calls: list = []
        self.error: Exception | None = None
        self.favourites: object = []

    async def _call(self, *call, is_current=None):
        self.calls.append(call)
        if is_current is not None:
            assert is_current()
        if self.error is not None:
            raise self.error

    async def async_execute(self, player, action, *, is_current):
        await self._call(action, is_current=is_current)

    async def async_set_shuffle(self, player, value, *, is_current):
        await self._call("shuffle", value, is_current=is_current)

    async def async_set_repeat(self, player, value, *, is_current):
        await self._call("repeat", value, is_current=is_current)

    async def async_room_favourites(self, player):
        if self.error is not None:
            raise self.error
        return self.favourites


def _node(content_id="radio/1", thumbnail="http://as/art.png", children=None):
    return MediaNode(media_class="directory", media_content_id=content_id, media_content_type=RADIO_MEDIA_TYPE,
                     title="Radio", can_play=False, can_expand=True, children=children, thumbnail=thumbnail)


class FakeCatalogue:
    def __init__(self) -> None:
        self.previous_source_labels = ["Spotify"]
        self.source_inventory_complete = True
        self.source_choices = {"Spotify": object()}
        self.source_descriptors = {"Radio": SimpleNamespace(service="tunein")}
        self.favourites = None
        self.error: Exception | None = None
        self.remembered: list = []
        self.playable = True
        self.target: RadioTarget = RadioTarget(kind="station", label="Station", service="tunein",
                                              audio_path="tunein:station:1")

    async def async_refresh_sources(self):
        if self.error is not None:
            raise self.error

    async def async_browse(self, content_id):
        if self.error is not None:
            raise self.error
        return _node(children=[_node("radio/2", children=[_node("radio/3", thumbnail=None)])])

    async def async_search(self, query, content_id, *, media_filter_classes=None):
        if self.error is not None:
            raise self.error
        return SearchResult(result=[_node("radio/9")])

    def artwork(self, content_id):
        if content_id == "unknown":
            raise ValueError(content_id)
        return {"radio/1": "http://as/art.png", "radio/2": "folder", "radio/3": "file.png"}.get(content_id)

    def resolve(self, media_id):
        if media_id == "unknown":
            raise ValueError(media_id)
        return self.target

    def _item(self, target):
        return SimpleNamespace(can_play=self.playable)

    def remember_source(self, metadata, *, intent=None, accept=True, position_confirmed=False):
        self.remembered.append((metadata, intent, accept, position_confirmed))
        return "Spotify" if metadata is not None else None

    def source_session(self, label):
        return None


@pytest.fixture
def zone(hass):
    """A zone with an Audioserver that allows playback, outside the entity platform."""
    metadata, commands = FakeMetadata(_track()), FakeCommands()
    sent: list = []
    hass.bus.async_listen("loxone_send", lambda event: sent.append(event.data["value"]))
    player = LoxoneAudioZoneV2(metadata, audio_commands=commands, audio_commands_enabled=True, name="Kitchen",
                               uuidAction=UUID, type="AudioZoneV2", room="Kitchen", cat="",
                               details={"playerid": 3}, states=STATES, hass=hass)
    player.entity_id = "media_player.kitchen"
    player.async_schedule_update_ha_state = lambda *a, **k: None
    player.async_write_ha_state = lambda *a, **k: None
    player._radio_catalogue = FakeCatalogue()
    metadata.async_add_listener(3, player._update_audio_metadata)  # as async_added_to_hass does
    player.metadata, player.commands, player.sent = metadata, commands, sent
    return player


# --- module helpers ------------------------------------------------------------


def test_helpers():
    assert play_state_to_media_player_state(7) is MediaPlayerState.IDLE
    assert disabled_features(True) is None
    assert disabled_features(0b101) == ["spotify", "bluetooth"]
    with pytest.raises(ServiceValidationError):
        audio_zone_play_media_command("tts", " ")
    with pytest.raises(ServiceValidationError):
        audio_zone_play_media_command("tts", "Hi", volume="loud")
    with pytest.raises(ServiceValidationError):
        audio_zone_play_media_command("tts", "Hi", volume=150)


async def test_the_miniserver_zone(hass):
    sent = []
    plain = LoxoneAudioZoneV2(name="Kitchen", uuidAction=UUID, type="AudioZoneV2", room="Kitchen", cat="",
                              details={"playerid": 3, "groupObjects": [{"uuid": "other-zone"}]}, states=STATES,
                              hass=SimpleNamespace(data={}, bus=SimpleNamespace(
                                  async_fire=lambda domain, data: sent.append(data["value"]))))
    plain.async_schedule_update_ha_state = lambda *a, **k: None
    plain.entity_id = "media_player.kitchen"
    assert plain.group_members is None  # no entity registry on this hass
    await plain.event_handler(SimpleNamespace(data={"s-volumeStep": "x"}))
    assert plain.volume_step == 0.1  # Home Assistant's default
    await plain.async_media_play()
    await plain.async_media_stop()
    await plain.async_volume_down()
    assert sent == ["play", "pause", "volDown"]
    assert "audio_track_id" not in plain.extra_state_attributes


# --- metadata, cover art and clock ------------------------------------------------------


async def test_metadata_follows_the_audioserver(zone):
    zone._update_audio_metadata()
    assert (zone.media_title, zone.media_artist, zone.source) == ("Song", "Artist", "Spotify")
    assert zone.media_position == 10.0 and zone.shuffle is False and zone.repeat == RepeatMode.OFF
    first_hash = zone.media_image_hash
    attributes = zone.extra_state_attributes
    assert attributes["audio_track_id"] and attributes["audio_position_frozen"] is False

    # A zero placeholder of the same track keeps the clock running from the last anchor.
    zone.metadata.push(_track(position=0, received_at=NOW + dt.timedelta(seconds=5)))
    assert zone.media_position > 0
    # A new track: a new clock, a new artwork generation.
    zone.metadata.push(_track(title="Other", position=0, cover_url="http://as/other.jpg"))
    assert zone.media_position == 0 and zone.media_image_hash != first_hash
    # Stream lost: everything unknown.
    zone.metadata.push(None)
    zone.metadata.rows.clear()
    zone._update_audio_metadata()
    assert zone.media_title is None and zone.media_position is None and zone.media_content_type is None

    zone._audio_removed = True
    zone._update_audio_metadata()


async def test_radio_has_no_skips_and_features_follow_the_permissions(zone):
    features = zone.supported_features
    for feature in (F.SELECT_SOURCE, F.BROWSE_MEDIA, F.SEARCH_MEDIA, F.MEDIA_ANNOUNCE, F.SEEK, F.SHUFFLE_SET,
                    F.REPEAT_SET, F.NEXT_TRACK):
        assert features & feature, feature
    zone.metadata.rows[3] = _track(source="TuneIn", playback_restrictions=0)
    features = zone.supported_features
    for feature in (F.NEXT_TRACK, F.SEEK, F.SHUFFLE_SET, F.REPEAT_SET):
        assert not features & feature, feature


async def test_cover_art_is_cached_and_retried_once(hass, zone, monkeypatch):
    zone._update_audio_metadata()
    fetched = []

    async def fetch(url):
        fetched.append(url)
        if len(fetched) == 1:
            raise TimeoutError
        return b"image", "image/jpeg"

    monkeypatch.setattr(zone, "_async_fetch_image", fetch)
    monkeypatch.setattr(module, "decoded_cover", lambda content: (content, "image/png"))
    monkeypatch.setattr(module, "music_placeholder", lambda: (b"placeholder", "image/svg+xml"))
    assert await zone.async_get_media_image() == (b"placeholder", "image/svg+xml")
    assert zone._cover_retry_cancel is not None
    zone._schedule_cover_retry(("other", "key"))  # one retry at a time
    old_hash = zone.media_image_hash
    assert await zone.async_get_media_image() == (b"image", "image/png")
    assert zone.media_image_hash != old_hash and zone._cover_retry_cancel is None
    assert await zone.async_get_media_image() == (b"image", "image/png")
    assert len(fetched) == 2


async def test_a_failed_cover_gets_a_new_url_after_the_retry_time(hass, zone, monkeypatch):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    zone._update_audio_metadata()

    async def fail(url):
        raise TimeoutError

    monkeypatch.setattr(zone, "_async_fetch_image", fail)
    monkeypatch.setattr(module, "music_placeholder", lambda: (b"placeholder", "image/svg+xml"))
    await zone.async_get_media_image()
    old_hash = zone.media_image_hash
    async_fire_time_changed(hass, dt.datetime.now(dt.UTC) + dt.timedelta(seconds=module.ARTWORK_RETRY_SECONDS + 1))
    await hass.async_block_till_done()
    assert zone.media_image_hash != old_hash and zone._cover_retry_cancel is None


async def test_a_cover_of_an_old_track_is_not_shown(zone, monkeypatch):
    zone._update_audio_metadata()

    async def fetch(url):
        zone.metadata.push(_track(title="Next", cover_url="http://as/next.jpg"))
        return b"image", "image/jpeg"

    monkeypatch.setattr(zone, "_async_fetch_image", fetch)
    monkeypatch.setattr(module, "decoded_cover", lambda content: (content, "image/png"))
    monkeypatch.setattr(module, "music_placeholder", lambda: (b"placeholder", "image/svg+xml"))
    assert await zone.async_get_media_image() == (b"placeholder", "image/svg+xml")


async def test_the_clock_stops_when_the_zone_stops(zone):
    zone._update_audio_metadata()
    await zone.event_handler(SimpleNamespace(data={"s-playState": 2, "s-power": 1}))
    assert zone._audio_timing_mode == "play"
    zone._attr_media_position_updated_at = dt_now = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=5)
    await zone.event_handler(SimpleNamespace(data={"s-playState": 1}))
    assert zone._audio_timing_mode == "stop"
    assert zone.media_position >= 14 and zone.media_position_updated_at > dt_now
    assert zone.extra_state_attributes["audio_position_frozen"] is True


# --- playback commands ------------------------------------------------------------


async def test_play_and_pause_go_to_the_audioserver(zone):
    await zone.async_media_play()
    await zone.async_media_pause()
    assert zone.commands.calls == [("play",), ("pause",)]
    assert zone.sent == []
    zone.commands.error = AudioCommandError("refused")
    with pytest.raises(HomeAssistantError):
        await zone.async_media_play()


async def test_without_the_playback_option_commands_go_to_the_miniserver(hass, zone):
    zone._audio_commands_enabled = False
    await zone.async_media_play()
    await zone.async_media_pause()
    await zone.async_media_stop()
    await zone.async_media_next_track()
    await zone.async_media_previous_track()
    await hass.async_block_till_done()
    assert zone.sent == ["play", "pause", "pause", "next", "prev"]
    assert zone.commands.calls == []


async def test_controls_wait_for_a_running_action(zone):
    zone._announcement_task = object()
    for command in (zone.async_media_play, zone.async_media_next_track, zone.async_media_previous_track):
        with pytest.raises(HomeAssistantError):
            await command()
    zone._announcement_task = None
    zone._audio_removed = True
    with pytest.raises(HomeAssistantError):
        await zone.async_media_stop()
    zone._audio_removed = False
    zone._audio_commands = None
    with pytest.raises(HomeAssistantError):
        await zone.async_media_play()


async def test_shuffle_and_repeat(zone):
    await zone.async_set_shuffle(True)
    await zone.async_set_repeat(RepeatMode.ALL)
    assert zone.commands.calls == [("shuffle", True), ("repeat", AudioRepeatMode.ALL)]
    with pytest.raises(HomeAssistantError):
        await zone.async_set_shuffle("yes")
    with pytest.raises(HomeAssistantError):
        await zone.async_set_repeat("twice")
    zone.commands.error = TimeoutError()
    with pytest.raises(HomeAssistantError):
        await zone.async_set_shuffle(False)
    zone.commands.source_fences[3] = lambda: None
    with pytest.raises(HomeAssistantError):
        await zone.async_set_repeat(RepeatMode.OFF)


# --- sources, browse and search ---------------------------------------------------


async def test_startup_discovery(zone, caplog):
    await zone._async_refresh_audio_sources_safely()
    assert zone.source_list == ["Spotify"] and zone._audio_sources_ready
    zone._radio_catalogue.error = AudioCommandError("x")
    zone.commands.error = AudioCommandError("x")
    caplog.set_level(logging.DEBUG, logger="custom_components.loxone")
    await zone._async_refresh_audio_sources()
    assert not zone._audio_sources_ready and zone.source_list == ["Spotify"]
    # Optional and read again with the next browse: debug, with the zone and the reason.
    optional = [r for r in caplog.records if "unavailable" in r.getMessage()]
    assert {"favourites" in r.getMessage() for r in optional} == {True, False}
    assert all(r.levelno == logging.DEBUG for r in optional)
    assert all("media_player.kitchen" in r.getMessage() for r in optional)
    zone._audio_removed = True
    await zone._async_refresh_audio_sources_safely()  # unavailable: logged, not raised


async def test_browse_and_search(zone):
    zone._audio_sources_ready = False
    zone._radio_catalogue.favourites = ("fav",)
    zone.get_browse_image_url = lambda kind, content_id: f"/proxy/{content_id}"
    result = await zone.async_browse_media()
    assert result.thumbnail == "/proxy/radio/1"
    assert result.children[0].thumbnail == "/proxy/radio/2"
    assert result.children[0].children[0].thumbnail is None
    assert zone._source_favourites == ("fav",)
    found = await zone.async_search_media(SearchMediaQuery(search_query="jazz"))
    assert found.result[0].thumbnail == "/proxy/radio/9"

    with pytest.raises(BrowseError):
        await zone.async_browse_media("music", "x")
    with pytest.raises(SearchError):
        await zone.async_search_media(SearchMediaQuery(search_query="x", media_content_type="music"))
    zone._radio_catalogue.error = ValueError()
    with pytest.raises(BrowseError):
        await zone.async_browse_media()
    with pytest.raises(SearchError):
        await zone.async_search_media(SearchMediaQuery(search_query="x"))
    zone._radio_catalogue = None
    with pytest.raises(HomeAssistantError):
        await zone.async_browse_media()
    with pytest.raises(HomeAssistantError):
        await zone.async_search_media(SearchMediaQuery(search_query="x"))


async def test_browse_artwork(zone, monkeypatch):
    async def fetch(url):
        return b"png", "image/png"

    monkeypatch.setattr(zone, "_async_fetch_image", fetch)
    assert await zone.async_get_browse_image(RADIO_MEDIA_TYPE, "radio/1") == (b"png", "image/png")
    assert await zone.async_get_browse_image(RADIO_MEDIA_TYPE, "radio/3") == (None, None)
    assert await zone.async_get_browse_image(RADIO_MEDIA_TYPE, "unknown") == (None, None)
    assert await zone.async_get_browse_image("music", "radio/1") == (None, None)
    monkeypatch.setattr(module, "BROWSE_ARTWORK", {"folder": b"<svg/>"})
    assert await zone.async_get_browse_image(RADIO_MEDIA_TYPE, "radio/2") == (b"<svg/>", "image/svg+xml")


async def test_selecting_a_source(zone, monkeypatch):
    routes = []

    async def route(commands, metadata, catalogue, player, source, **kwargs):
        routes.append(source)
        assert kwargs["is_current"]() and kwargs["native_is_available"]()
        await kwargs["ensure_snapshot"]()
        kwargs["on_target"](zone._radio_catalogue.target)
        if source == "Radio":
            raise audio_selection.SourceContentRequiredError
        if source == "Broken":
            raise TimeoutError
        return SimpleNamespace(media_id=None, original=None)

    monkeypatch.setattr(audio_selection, "async_source_route", route)
    await zone.async_select_source("Spotify")
    assert routes == ["Spotify"] and zone._source_task is None
    with pytest.raises(HomeAssistantError, match="Browse media > Radio"):
        await zone.async_select_source("Radio")
    zone._radio_catalogue.source_choices["Broken"] = object()
    with pytest.raises(HomeAssistantError):
        await zone.async_select_source("Broken")
    with pytest.raises(HomeAssistantError):
        await zone.async_select_source("Nothing")


async def test_a_source_without_metadata_gets_a_snapshot_first(zone, monkeypatch):
    zone.metadata.rows.clear()
    await zone._async_ensure_source_snapshot(zone._source_generation)
    assert zone.metadata.ensured == 1


@pytest.mark.parametrize("kind", ["favourite", "station", "catalogue", "other"])
async def test_playing_radio(zone, monkeypatch, kind):
    selected = []

    async def select(*args, on_confirmed, is_available, **kwargs):
        assert is_available()
        on_confirmed(_track(source="TuneIn"))
        selected.append(kind)

    for name in ("async_select_favourite", "async_select_radio_station", "async_select_catalogue"):
        monkeypatch.setattr(audio_sources, name, select)
    catalogue = zone._radio_catalogue
    if kind == "favourite":
        catalogue.target = RadioTarget(kind="favourite", label="Fav", favourite=object())
    elif kind == "catalogue":
        catalogue.target = CatalogueTarget(kind="item", label="Album", service="spotify", audio_path="spotify:a")
    elif kind == "other":
        catalogue.target = RadioTarget(kind="odd", label="Odd")
    zone._source_return_rejection = (_track(source="TuneIn"), None)
    if kind == "other":
        with pytest.raises(HomeAssistantError):
            await zone.async_play_media(RADIO_MEDIA_TYPE, "radio/1")
        return
    await zone.async_play_media(RADIO_MEDIA_TYPE, "radio/1")
    assert selected == [kind]
    assert catalogue.remembered and zone._source_return_rejection is None


async def test_radio_that_cannot_be_played(zone):
    with pytest.raises(HomeAssistantError):
        await zone.async_play_media(RADIO_MEDIA_TYPE, "unknown")
    zone._radio_catalogue.playable = False
    with pytest.raises(HomeAssistantError):
        await zone.async_play_media(RADIO_MEDIA_TYPE, "radio/1")
    with pytest.raises(HomeAssistantError):
        await zone.async_play_media(RADIO_MEDIA_TYPE, "radio/1", announce=True)
    zone._radio_catalogue.playable = True
    zone.metadata.rows.clear()
    zone.metadata.async_ensure_snapshot = lambda *a, **k: asyncio.sleep(0)
    with pytest.raises(HomeAssistantError):
        await zone.async_play_media(RADIO_MEDIA_TYPE, "radio/1")
    zone._announcement_task = object()
    with pytest.raises(HomeAssistantError):
        await zone.async_play_media(RADIO_MEDIA_TYPE, "radio/1")


# --- announcements and seek --------------------------------------------------------


async def test_an_announcement_of_a_media_file(zone, monkeypatch):
    sent = []

    async def prepare(hass, media_id, entity_id):
        return b"wav", 2.5

    async def send(hass, commands, metadata, player, data, duration, volume):
        sent.append((player, data, duration, volume))

    monkeypatch.setattr(audio_announcement, "async_prepare_announcement", prepare)
    monkeypatch.setattr(audio_announcement, "async_send_announcement", send)
    await zone.async_play_media("music", "http://ha/doorbell.mp3", announce=True, extra={"volume": 0.5})
    assert sent == [(3, b"wav", 2.5, 50)] and zone._announcement_task is None

    async def broken(*args):
        raise OSError("no file")

    monkeypatch.setattr(audio_announcement, "async_prepare_announcement", broken)
    with pytest.raises(HomeAssistantError):
        await zone.async_play_media("music", "http://ha/doorbell.mp3", announce=True)
    with pytest.raises(HomeAssistantError):
        await zone.async_play_media("music", "http://ha/doorbell.mp3", announce=True, extra={"volume": 2})


async def test_seek(zone, monkeypatch):
    zone._update_audio_metadata()

    async def seek(commands, metadata, player, position, *, is_available):
        assert is_available()
        return replace(metadata.get(player), position=position, position_updated_at=NOW)

    monkeypatch.setattr(audio_sources, "async_seek_track", seek)
    await zone.async_media_seek(500)
    assert zone.media_position == 199  # never past the end: that would skip the track
    assert zone._radio_catalogue.remembered[-1][3] is True
    with pytest.raises(HomeAssistantError):
        await zone.async_media_seek(-1)

    async def failed(*args, **kwargs):
        raise AudioCommandError("x")

    monkeypatch.setattr(audio_sources, "async_seek_track", failed)
    with pytest.raises(HomeAssistantError):
        await zone.async_media_seek(5)

    async def overtaken(commands, metadata, player, position, *, is_available):
        zone._source_generation += 1
        return metadata.get(player)

    monkeypatch.setattr(audio_sources, "async_seek_track", overtaken)
    with pytest.raises(HomeAssistantError):
        await zone.async_media_seek(5)
    zone._audio_removed = True
    with pytest.raises(HomeAssistantError):
        await zone.async_media_seek(5)


# --- removal ------------------------------------------------------------------------


async def test_removal_cancels_running_requests(hass, zone):
    started = asyncio.Event()

    async def waiting():
        started.set()
        await asyncio.sleep(3600)

    task = asyncio.create_task(waiting())
    await started.wait()
    zone._transport_tasks.add(task)
    await zone.async_will_remove_from_hass()
    assert task.cancelled() and zone._audio_removed
    with pytest.raises(HomeAssistantError):
        async with zone._async_discovery():
            pass


async def test_a_request_that_outlives_the_entity_fails(zone):
    with pytest.raises(HomeAssistantError):
        async with zone._async_discovery():
            zone._audio_removed = True


async def test_the_miniserver_base_commands(hass, zone):
    from custom_components.loxone.controls.audio_zone_v2.media_player import _MiniserverAudioZone

    for command in ("async_media_play", "async_media_pause", "async_media_stop", "async_media_next_track",
                    "async_media_previous_track"):
        await getattr(_MiniserverAudioZone, command)(zone)
    await hass.async_block_till_done()
    assert zone.sent == ["play", "pause", "pause", "next", "prev"]


async def test_added_to_home_assistant_with_an_audioserver(hass, zone, monkeypatch):
    discovered = []

    async def refresh():
        discovered.append(True)

    monkeypatch.setattr(zone, "_async_refresh_audio_sources_safely", refresh)
    monkeypatch.setattr(LoxoneAudioZoneV2.__mro__[2], "async_added_to_hass", lambda self: asyncio.sleep(0))
    monkeypatch.setattr(zone, "async_on_remove", lambda remove: None)
    await zone.async_added_to_hass()
    await hass.async_block_till_done()
    assert discovered == [True] and zone.media_title == "Song"


async def test_a_rejected_source_return_is_not_saved_as_the_new_selection(zone):
    saved = _track(audio_path="spotify:playlist:saved", source_name="Account")
    zone._source_return_rejection = (saved, None)
    # The household keeps playing something else of that account: shown, not remembered.
    zone.metadata.push(_track(audio_path="spotify:track:other", source_name="Account"))
    assert zone._source_return_rejection == (saved, "spotify:track:other")
    assert zone._radio_catalogue.remembered[-1][2] is False
    # The same item again stays rejected; another item may qualify by the passive rule.
    zone.metadata.push(_track(audio_path="spotify:track:other", source_name="Account", position=20.0))
    assert zone._radio_catalogue.remembered[-1][2] is False
    zone.metadata.push(_track(audio_path="spotify:track:third", source_name="Account"))
    zone.metadata.push(_track(audio_path="spotify:track:third", source_name="Account", position=30.0))
    zone.metadata.push(saved)
    zone.metadata.push(replace(saved, position=40.0))
    assert zone._source_return_rejection is None


async def test_an_unconfirmed_return_is_carried_to_the_next_action(zone):
    saved = _track(audio_path="spotify:playlist:saved", source_name="Account")
    released = []
    zone.commands.source_fences[3] = lambda: released.append(True)
    # The return was sent, but the room now plays another track of that account.
    zone.metadata.rows[3] = _track(audio_path="spotify:track:now", source_name="Account")
    zone._source_target = CatalogueTarget(kind="item", label="Saved", return_session=saved)
    generation, owner = await zone._async_begin_source_action()
    assert owner and released == [True]
    assert zone._source_return_rejection == (saved, "spotify:track:now")
    zone._finish_source_action(owner)
