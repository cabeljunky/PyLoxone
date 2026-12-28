"""Coordinator cleanup and token storage: a failing part never stops the rest."""

from __future__ import annotations

from types import SimpleNamespace

from custom_components.loxone.core import coordinator as module
from custom_components.loxone.core.coordinator import LoxoneCoordinator, _ConfigEntryTokenStore


def test_a_token_that_cannot_be_stored_is_logged(caplog):
    def broken(*args, **kwargs):
        raise RuntimeError("registry")

    hass = SimpleNamespace(config_entries=SimpleNamespace(async_update_entry=broken))
    store = _ConfigEntryTokenStore(hass, SimpleNamespace(data={}, options={}, entry_id="e"))
    store.save({"token": "t"})
    assert "Failed to persist Loxone token" in caplog.text
    assert store.load() is None


def test_control_uuids_skip_odd_controls():
    uuids = module._collect_control_uuids({"controls": {"a": "not a control", "b": {"uuidAction": "b"}}})
    assert {"a", "b"} <= uuids


class _Part:
    def __init__(self, fail):
        self.fail, self.calls = fail, []

    async def _call(self, name):
        self.calls.append(name)
        if self.fail:
            raise RuntimeError(name)

    async def async_close(self):
        await self._call("close")

    async def async_stop(self):
        await self._call("stop")

    async def kill_token(self):
        await self._call("kill")

    async def close(self):
        await self._call("close")


async def test_cleanup_goes_on_after_failures():
    coordinator = LoxoneCoordinator.__new__(LoxoneCoordinator)
    metadata, commands = _Part(True), _Part(True)
    pair = (metadata, commands)  # two zones on one Audioserver: closed once
    coordinator.audio_servers = {"a": pair, "b": pair}
    coordinator.audio_diagnostics = None
    coordinator.listeners = []
    coordinator.api = _Part(True)
    await coordinator.async_cleanup(kill_token=True)
    assert commands.calls == ["close"]
    assert metadata.calls == ["stop"]
    assert coordinator.api.calls == ["kill", "close"]
    assert coordinator.audio_servers == {}
