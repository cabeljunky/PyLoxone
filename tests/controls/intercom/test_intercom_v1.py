"""Intercom (V1): bell, missed bells, dismiss, and the camera from the secured details."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from homeassistant.const import Platform
from homeassistant.helpers import entity_registry as er

from custom_components.loxone import entry_platforms
from custom_components.loxone.controls.intercom import bell_events, bell_time, first_jpeg, stream_url
from tests.spec_helpers import build, make_control, push

FIXTURE = Path(__file__).parents[2] / "fixtures" / "LoxAPP3_harness.json"
UUID = "1c000000-0000-0000-ffff000000000001"
JPEG = b"\xff\xd8jpegdata\xff\xd9"


def test_helpers():
    assert bell_time("20151001074904").replace(tzinfo=None) == dt.datetime(2015, 10, 1, 7, 49, 4)
    assert bell_time("0") is None and bell_time("") is None
    assert len(bell_events("20151001074904|20151001075008|nonsense")) == 2
    assert stream_url("http://cloudDNS/mjpg/video.mjpg", "192.168.1.10", 8080) == "http://192.168.1.10/mjpg/video.mjpg"
    assert stream_url("http://cloudDNS:81/x.jpg", "192.168.1.10", None) == "http://192.168.1.10:81/x.jpg"
    assert stream_url("http://remoteConnect/x.jpg", "ms.example", 443) == "https://ms.example:443/x.jpg"
    assert stream_url("http://10.0.0.5/x.jpg", "ms", 80) == "http://10.0.0.5/x.jpg"
    assert first_jpeg(b"--boundary\r\n" + JPEG + b"\r\n") == JPEG
    assert first_jpeg(b"\xff\xd8 incomplete") is None


async def test_bell_entities():
    control = make_control("Intercom", UUID, ["bell", "lastBellEvents", "lastBellTimestamp", "version"],
                           name="Door")
    binary = build(Platform.BINARY_SENSOR, control).by_key()
    sensors = build(Platform.SENSOR, control).by_key()
    buttons = build(Platform.BUTTON, control)
    await push([*binary.values(), *sensors.values()], bell=1, lastBellEvents="20261224180000|20261225090000",
               lastBellTimestamp="20261225090000", version="13.1")
    assert binary["bell"].is_on is True
    assert sensors["missed-bells"].native_value == 2
    assert len(sensors["missed-bells"].extra_state_attributes["events"]) == 2
    assert sensors["last-bell"].native_value.replace(tzinfo=None) == dt.datetime(2026, 12, 25, 9)
    assert sensors["version"].native_value == "13.1"
    await buttons.by_key()["answer"].async_press()
    assert buttons.sent == ["answer"]


def test_camera_platform_only_with_an_intercom_camera():
    assert Platform.CAMERA not in entry_platforms({"controls": {UUID: {"type": "Intercom"}}})
    assert Platform.CAMERA in entry_platforms({"controls": {UUID: {"type": "Intercom", "securedDetails": True}}})


@pytest.fixture
def loxapp3() -> dict:
    structure = json.loads(FIXTURE.read_text(encoding="utf-8"))
    structure["controls"][UUID] = {"name": "Door", "type": "Intercom", "uuidAction": UUID, "room": "", "cat": "",
                                   "securedDetails": True, "details": {"deviceType": 1},
                                   "states": {"bell": f"{UUID}-bell"}}
    return structure


async def test_camera(hass, monkeypatch, mock_connection, mock_entry, setup_loxone_entry, aioclient_mock):
    from homeassistant.components.camera import async_get_image
    from pyloxone_api.connection import LoxoneConnection

    details = {"videoInfo": {"streamUrl": "http://cloudDNS/jpg/image.jpg", "user": "cam", "pass": "secret"}}

    async def reply(command, matcher, timeout):
        assert command == f"jdev/sps/io/{UUID}/securedDetails"
        assert matcher.match(json.dumps({"LL": {"control": f"dev/sps/io/{UUID}/securedDetails"}}))
        return json.dumps({"LL": {"control": f"dev/sps/io/{UUID}/securedDetails", "value": json.dumps(details),
                                  "Code": "200"}})

    monkeypatch.setattr(LoxoneConnection, "_request_bare_reply", AsyncMock(side_effect=reply), raising=True)
    monkeypatch.setattr(LoxoneConnection, "is_connected", property(lambda self: True), raising=False)
    await setup_loxone_entry(mock_entry)
    await hass.async_block_till_done()
    api = mock_entry.runtime_data.api
    host = api.url.split(":")[0]
    aioclient_mock.get(f"http://{host}/jpg/image.jpg", content=JPEG, headers={"Content-Type": "image/jpeg"})
    camera = er.async_get(hass).async_get_entity_id("camera", "loxone", f"{UUID}-camera")
    image = await async_get_image(hass, camera)
    assert image.content == JPEG
    entity = hass.data["entity_components"]["camera"].get_entity(camera)
    assert (entity._auth.login, entity._auth.password) == ("cam", "secret")
    # The password is not in the state.
    assert "secret" not in str(hass.states.get(camera).attributes)


async def _camera_entity(hass, monkeypatch, mock_entry, setup_loxone_entry, reply):
    from pyloxone_api.connection import LoxoneConnection

    monkeypatch.setattr(LoxoneConnection, "_request_bare_reply", AsyncMock(side_effect=reply), raising=True)
    monkeypatch.setattr(LoxoneConnection, "is_connected", property(lambda self: True), raising=False)
    await setup_loxone_entry(mock_entry)
    await hass.async_block_till_done()
    camera = er.async_get(hass).async_get_entity_id("camera", "loxone", f"{UUID}-camera")
    return hass.data["entity_components"]["camera"].get_entity(camera)


def _details_reply(details):
    async def reply(command, matcher, timeout):
        return json.dumps({"LL": {"control": f"dev/sps/io/{UUID}/securedDetails", "value": json.dumps(details),
                                  "Code": "200"}})

    return reply


@pytest.mark.parametrize("details", [{"videoInfo": {}}, {"other": 1}])
async def test_camera_without_a_stream_is_unavailable(hass, monkeypatch, mock_connection, mock_entry,
                                                     setup_loxone_entry, details):
    entity = await _camera_entity(hass, monkeypatch, mock_entry, setup_loxone_entry, _details_reply(details))
    assert entity._url is None
    assert not entity.available
    assert await entity.async_camera_image() is None


async def test_camera_details_that_fail_are_asked_again_on_reconnect(hass, monkeypatch, mock_connection, mock_entry,
                                                                     setup_loxone_entry):
    calls = []
    failing = [True]

    async def reply(command, matcher, timeout):
        calls.append(command)
        if failing[0]:
            raise TimeoutError
        return await _details_reply({"videoInfo": {"streamUrl": "http://cloudDNS/mjpg/video.mjpg"}})(
            command, matcher, timeout)

    entity = await _camera_entity(hass, monkeypatch, mock_entry, setup_loxone_entry, reply)
    assert entity._url is None
    failing[0] = False
    entity._connection_changed()
    await hass.async_block_till_done()
    assert entity._url is not None
    assert entity._auth is None
    asked = len(calls)
    entity._connection_changed()  # with a stream known: nothing asked
    await hass.async_block_till_done()
    assert len(calls) == asked


async def test_camera_image_from_an_mjpeg_stream_and_failures(hass, monkeypatch, mock_connection, mock_entry,
                                                              setup_loxone_entry, aioclient_mock):
    import aiohttp

    entity = await _camera_entity(hass, monkeypatch, mock_entry, setup_loxone_entry,
                                  _details_reply({"videoInfo": {"streamUrl": "http://cloudDNS/mjpg/video.mjpg"}}))
    url = entity._url
    aioclient_mock.get(url, content=b"--frame\r\n" + JPEG + b"\r\n",
                       headers={"Content-Type": "multipart/x-mixed-replace; boundary=frame"})
    assert await entity.async_camera_image() == JPEG
    assert entity._mjpeg is True

    aioclient_mock.clear_requests()
    aioclient_mock.get(url, status=401)
    assert await entity.async_camera_image() is None

    aioclient_mock.clear_requests()
    aioclient_mock.get(url, exc=aiohttp.ClientError("refused"))
    assert await entity.async_camera_image() is None

    aioclient_mock.clear_requests()
    monkeypatch.setattr("custom_components.loxone.controls.intercom.camera.MAX_FRAME", 4)
    aioclient_mock.get(url, content=b"no frame here at all",
                       headers={"Content-Type": "multipart/x-mixed-replace; boundary=frame"})
    assert await entity.async_camera_image() is None


async def test_camera_details_need_a_connection(hass, monkeypatch, mock_connection, mock_entry, setup_loxone_entry):
    entity = await _camera_entity(hass, monkeypatch, mock_entry, setup_loxone_entry, _details_reply({}))
    monkeypatch.setattr(entity, "_api", lambda: None)
    entity._url = None
    await entity._async_load_details()
    assert entity._url is None
