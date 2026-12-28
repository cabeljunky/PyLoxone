"""Config entries for tests that run without the Home Assistant harness.

The integration finds a coordinator in ``entry.runtime_data`` through
``hass.config_entries`` (``core/entry.py``); ``fake_hass`` gives a plain
namespace that does the same for the coordinators of a test.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from custom_components.loxone.core.const import DOMAIN


class FakeEntries:
    """``hass.config_entries`` with one loaded Loxone entry per coordinator.

    ``base`` is the test's own config entries object; everything else is
    asked from it.
    """

    def __init__(self, coordinators: dict[str, Any] | None = None, base: Any = None) -> None:
        self.coordinators = dict(coordinators or {})
        self._base = base

    def _entry(self, entry_id: str) -> SimpleNamespace:
        return SimpleNamespace(entry_id=entry_id, domain=DOMAIN, runtime_data=self.coordinators[entry_id])

    def async_get_entry(self, entry_id: str):
        if entry_id in self.coordinators:
            return self._entry(entry_id)
        getter = getattr(self._base, "async_get_entry", None)
        return getter(entry_id) if getter else None

    def async_entries(self, domain: str | None = None, *args, **kwargs):
        if domain not in (None, DOMAIN):
            return []
        return [self._entry(entry_id) for entry_id in self.coordinators]

    def __getattr__(self, name: str):
        if self._base is None:
            raise AttributeError(name)
        return getattr(self._base, name)


def fake_hass(coordinators: dict[str, Any] | None = None, base_entries: Any = None, **attributes) -> SimpleNamespace:
    """A namespace standing in for ``hass``, with the coordinators loaded."""
    attributes.setdefault("data", {})
    return SimpleNamespace(config_entries=FakeEntries(coordinators, base_entries), **attributes)
