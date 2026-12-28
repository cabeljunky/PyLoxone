"""The small helpers of the Audioserver player: cover art, catalogue
conversion, source environment, legacy Spotify fences and announcements."""

from __future__ import annotations

import io
import json
import wave
from types import SimpleNamespace

import pytest
from PIL import Image
from pyloxone_audio import sources as library_sources
from pyloxone_audio.models import MediaNode, SearchResult

from custom_components.loxone.controls.audio_zone_v2 import announcement, artwork, models, sources
from custom_components.loxone.controls.audio_zone_v2 import spotify_continuity as fences


def _png(size=(2, 2), mode="RGB") -> bytes:
    output = io.BytesIO()
    Image.new(mode, size).save(output, format="PNG")
    return output.getvalue()


# --- cover art ---------------------------------------------------------------

def test_a_valid_cover_is_kept():
    data = _png()
    assert artwork.decoded_cover(data) == (data, "image/png")


@pytest.mark.parametrize("content", [None, b"", b"not an image", b"\0" * (8 * 1024 * 1024 + 1)])
def test_an_empty_corrupt_or_huge_cover_is_refused(content):
    assert artwork.decoded_cover(content) is None


def test_a_cover_with_too_many_pixels_is_refused():
    assert artwork.decoded_cover(_png((4097, 4097), "1")) is None


def test_the_placeholder_is_a_png():
    data, content_type = artwork.music_placeholder()
    assert content_type == "image/png"
    assert artwork.decoded_cover(data) == (data, "image/png")


# --- catalogue -----------------------------------------------------------------

def test_catalogue_nodes_become_browse_media():
    child = MediaNode(media_class="track", media_content_id="track:1", media_content_type="music", title="Song",
                      can_play=True, can_expand=False)
    node = MediaNode(media_class="directory", media_content_id="dir:1", media_content_type="music", title="Radio",
                     can_play=False, can_expand=True, children=[child],
                     children_media_class="track", thumbnail="https://example.invalid/a.png",
                     can_search=True, search_media_classes=["track"])
    browse = models.to_ha_browse(node)
    assert browse.title == "Radio"
    assert browse.children[0].media_content_id == "track:1"
    assert browse.children_media_class == "track"
    assert browse.search_media_classes == ["track"]
    assert models.to_ha_browse(child).children is None

    search = models.to_ha_search(SearchResult(result=[child]))
    assert search.result[0].title == "Song"


# --- source environment --------------------------------------------------------

async def test_the_source_environment_uses_home_assistants_clock(monkeypatch):
    seen = {}

    async def observed(*args, clock, **kwargs):
        seen.update(args=args, clock=clock, kwargs=kwargs)
        return "metadata"

    monkeypatch.setattr(sources, "_async_observed_change", observed)
    assert await sources.environment.async_observed_change(1, allow_noop=False) == "metadata"
    assert seen["args"] == (1,)
    assert seen["clock"]().tzinfo is not None
    assert seen["kwargs"] == {"allow_noop": False}


async def test_source_operations_get_the_environment():
    async def operation(*args, **kwargs):
        return kwargs

    assert (await sources._configured(operation)())["environment"] is sources.environment
    assert sources.SourceEnvironment is library_sources.SourceEnvironment


# --- legacy Spotify fences -------------------------------------------------------

FENCE = {"version": 1, "room": "room_1", "player": 3, "user": "user@example.invalid", "device": "dev1",
         "attempt": "a.1"}


def _write_fence(directory, fence=FENCE, name=None):
    path = directory / name if name else fences._room_fence_path(directory, fence["room"], fence["player"])
    path.write_text(json.dumps(fence))
    return path


def test_no_journal_no_fences(tmp_path):
    assert fences._read_dispatch_fences(str(tmp_path / "missing")) == []


def test_a_valid_fence_is_read(tmp_path):
    _write_fence(tmp_path)
    assert fences._read_dispatch_fences(str(tmp_path)) == [FENCE]


@pytest.mark.parametrize("fence", [
    {**FENCE, "version": 2},
    {**FENCE, "player": 0},
    {**FENCE, "room": "a room"},
    {key: value for key, value in FENCE.items() if key != "attempt"},
])
def test_an_invalid_fence_is_refused(tmp_path, fence):
    _write_fence(tmp_path, fence, name="fence-x.lock" if "room" not in fence or fence["room"] == "a room" else None)
    with pytest.raises(ValueError):
        fences._read_dispatch_fences(str(tmp_path))


def test_a_moved_or_oversized_fence_is_refused(tmp_path):
    _write_fence(tmp_path, name="fence-other.lock")
    with pytest.raises(ValueError, match="room identity"):
        fences._read_dispatch_fences(str(tmp_path))
    (tmp_path / "fence-other.lock").write_text(" " * 4096)
    with pytest.raises(ValueError, match="bound"):
        fences._read_dispatch_fences(str(tmp_path))


def _hass(directory):
    async def executor(func, *args):
        return func(*args)

    return SimpleNamespace(data={}, async_add_executor_job=executor,
                           config=SimpleNamespace(path=lambda *parts: str(directory)))


async def test_restored_fences_make_their_room_uncertain(tmp_path):
    _write_fence(tmp_path)
    hass = _hass(tmp_path)
    await fences.async_restore_dispatch_fences(hass)
    await fences.async_restore_dispatch_fences(hass)  # once only
    assert fences.spotify_room_uncertain(hass, "room_1", 3)
    assert not fences.spotify_room_uncertain(hass, "room_2", 3)


async def test_an_unreadable_journal_makes_every_room_uncertain(tmp_path):
    _write_fence(tmp_path, {**FENCE, "version": 9})
    hass = _hass(tmp_path)
    await fences.async_restore_dispatch_fences(hass)
    assert fences.spotify_room_uncertain(hass, "any", 1)


# --- announcements ---------------------------------------------------------------

async def test_an_announcement_is_sent_with_home_assistants_session(monkeypatch):
    sent = {}

    async def send(session_provider, *args):
        sent.update(session=session_provider(), args=args)

    monkeypatch.setattr(announcement, "async_send_prepared_announcement", send)
    monkeypatch.setattr(announcement.aiohttp_client, "async_get_clientsession", lambda hass: "SESSION")
    await announcement.async_send_announcement("hass", "commands", "metadata", 2, b"wav", 1.5, 40)
    assert sent == {"session": "SESSION", "args": ("commands", "metadata", 2, b"wav", 1.5, 40)}


class FakeProcess:
    def __init__(self, pcm=b"\0\0" * 24000, returncode=0):
        self.pcm, self.final = pcm, returncode
        self.returncode = None
        self.killed = False

    async def communicate(self, data):
        self.returncode = self.final
        return self.pcm, None

    def kill(self):
        self.killed = True

    async def wait(self):
        self.returncode = -9


def _decoder(monkeypatch, process):
    calls = []

    async def create(*args, **kwargs):
        calls.append(args)
        return process

    monkeypatch.setattr(announcement.asyncio, "create_subprocess_exec", create)
    return calls


async def test_audio_is_decoded_to_a_mono_wav(monkeypatch):
    calls = _decoder(monkeypatch, FakeProcess())
    data, seconds = await announcement.async_announcement_wav(SimpleNamespace(data={}), b"mp3")
    assert seconds == 1.0
    with wave.open(io.BytesIO(data)) as audio:
        assert (audio.getnchannels(), audio.getframerate()) == (1, 24000)
    assert "ffmpeg" in calls[0]


@pytest.mark.parametrize("process", [FakeProcess(returncode=1), FakeProcess(pcm=b"\0"), FakeProcess(returncode=None)])
async def test_audio_that_cannot_be_decoded_is_refused(monkeypatch, process):
    _decoder(monkeypatch, process)
    with pytest.raises(ValueError):
        await announcement.async_announcement_wav(SimpleNamespace(data={}), b"mp3")
    assert process.killed is (process.final is None)


async def test_empty_audio_is_refused():
    with pytest.raises(ValueError):
        await announcement.async_announcement_wav(SimpleNamespace(data={}), b"")


class FakeResponse:
    def __init__(self, status=200, headers=None, chunks=(b"abc",)):
        self.status, self.headers = status, headers or {}
        self.content = SimpleNamespace(iter_chunked=lambda size: self._chunks())
        self.chunks = chunks

    async def _chunks(self):
        for chunk in self.chunks:
            yield chunk

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _download(monkeypatch, response, resolved=None):
    requested = []
    session = SimpleNamespace(get=lambda url, **kwargs: requested.append(url) or response)
    monkeypatch.setattr(announcement.aiohttp_client, "async_get_clientsession", lambda hass: session)
    monkeypatch.setattr(announcement.media_player, "async_process_play_media_url", lambda hass, url: url)
    monkeypatch.setattr(announcement.media_source, "is_media_source_id", lambda media_id: resolved is not None)

    async def resolve(hass, media_id, entity_id):
        return SimpleNamespace(url=resolved)

    monkeypatch.setattr(announcement.media_source, "async_resolve_media", resolve)

    async def wav(hass, data):
        return data, 0.5

    monkeypatch.setattr(announcement, "async_announcement_wav", wav)
    return requested


async def test_announcement_audio_is_downloaded_and_decoded(monkeypatch):
    requested = _download(monkeypatch, FakeResponse(chunks=(b"ab", b"c")), resolved="https://example.invalid/tts.mp3")
    assert await announcement.async_prepare_announcement("hass", "media-source://tts/x", "media_player.a") == (b"abc", 0.5)
    assert requested == ["https://example.invalid/tts.mp3"]


@pytest.mark.parametrize(("media_id", "response"), [
    ("file:///etc/passwd", FakeResponse()),
    ("https://example.invalid/a.mp3", FakeResponse(status=404)),
    ("https://example.invalid/a.mp3", FakeResponse(headers={"Content-Encoding": "gzip"})),
    ("https://example.invalid/a.mp3", FakeResponse(chunks=(b"x" * 10, b"x" * 10))),
])
async def test_unusable_announcement_audio_is_refused(monkeypatch, media_id, response):
    _download(monkeypatch, response)
    monkeypatch.setattr(announcement, "MAX_AUDIO_BYTES", 15)
    with pytest.raises(ValueError):
        await announcement.async_prepare_announcement("hass", media_id, "media_player.a")
