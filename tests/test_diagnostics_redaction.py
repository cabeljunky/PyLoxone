"""Diagnostics leave out what identifies the Miniserver, its place or a person.

Rule diagnostics of the Home Assistant quality scale: a downloaded
diagnostics file is shared in issues, so the credentials, the addresses,
the location, the serial number, phone numbers and mail addresses of the
structure file are redacted; control names and states stay for debugging.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from custom_components.loxone.platforms.diagnostics import async_get_config_entry_diagnostics
from tests.fake_entries import fake_hass

REDACTED = "**REDACTED**"

STRUCTURE = {
    "msInfo": {
        "serialNr": "504F94A00001",
        "msName": "Miniserver",
        "projectName": "Example Street 1",
        "localUrl": "192.0.2.10",
        "remoteUrl": "dns.example.invalid",
        "hostname": "loxone-example",
        "location": "Example Town",
        "latitude": 50.1,
        "longitude": 8.6,
        "altitude": 100,
        "currentUser": {"name": "someone", "uuid": "u-1", "isAdmin": True},
    },
    "partnerInfo": {"name": "Installer", "details": "phone"},
    "caller": {"c1": {"id": 1, "name": "Mobile", "phoneNumber": "+10000000000"}},
    "mailer": {"m1": {"id": 1, "name": "Me", "eMailAddress": "someone@example.invalid"}},
    "mediaServer": {"s1": {"name": "Audioserver", "host": "192.0.2.11", "mac": "504F94A00002"}},
    "controls": {
        "c-1": {"name": "Kitchen light", "type": "Switch", "uuidAction": "c-1", "states": {"active": "s-1"},
                "details": {"serialNr": "B0000001", "address": "1A2B"}},
    },
}


async def test_diagnostics_redact_the_personal_parts():
    coordinator = SimpleNamespace(miniserver=SimpleNamespace(lox_config=SimpleNamespace(json=STRUCTURE)),
                                  audio_diagnostics=None)
    entry = SimpleNamespace(
        entry_id="a",
        data={"host": "192.0.2.10", "port": 443, "username": "someone", "password": "secret", "token": "token-value-1"},
        options={"host": "192.0.2.10", "port": 443, "username": "someone", "unsecure_password": "x",
                 "scene_gen": True},
    )
    result = await async_get_config_entry_diagnostics(fake_hass({"a": coordinator}), entry)
    text = json.dumps(result)
    for secret in ("504F94A00001", "Example Street 1", "192.0.2.10", "192.0.2.11", "dns.example.invalid",
                   "Example Town", "50.1", "+10000000000", "someone", "secret", "token-value-1", "Installer",
                   "B0000001", "1A2B", "504F94A00002"):
        assert secret not in text, secret
    structure = result["LoxAPP3.json"]
    assert structure["msInfo"]["serialNr"] == REDACTED
    assert structure["msInfo"]["msName"] == "Miniserver"
    assert structure["controls"]["c-1"]["name"] == "Kitchen light"
    assert structure["controls"]["c-1"]["states"] == {"active": "s-1"}
    assert result["entry"]["options"]["scene_gen"] is True
    assert result["entry"]["data"]["port"] == 443
    # The structure file of the Miniserver itself is not changed.
    assert STRUCTURE["msInfo"]["serialNr"] == "504F94A00001"


async def test_running_audio_diagnostics_are_added(monkeypatch):
    """Only while the opt-in collector runs; a missing package version is None."""
    import importlib.metadata

    async def export():
        return {"events": [1]}

    real_version = importlib.metadata.version

    def version(package):
        if package == "PyLoxone-Audio":
            raise importlib.metadata.PackageNotFoundError(package)
        return real_version(package) if package != "pyloxone-api" else "1.0"

    monkeypatch.setattr(importlib.metadata, "version", version)
    collector = SimpleNamespace(closed=False, async_export=export)
    coordinator = SimpleNamespace(miniserver=SimpleNamespace(lox_config=SimpleNamespace(json=STRUCTURE)),
                                  audio_diagnostics=collector)
    entry = SimpleNamespace(entry_id="a", data={}, options={})
    result = await async_get_config_entry_diagnostics(fake_hass({"a": coordinator}), entry)
    assert result["audio"]["evidence"] == {"events": [1]}
    assert result["audio"]["environment"]["pyloxone_api"] == "1.0"
    assert result["audio"]["environment"]["pyloxone_audio"] is None

    collector.closed = True
    assert "audio" not in await async_get_config_entry_diagnostics(fake_hass({"a": coordinator}), entry)
