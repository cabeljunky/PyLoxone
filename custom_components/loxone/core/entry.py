"""The coordinator of a config entry, kept in ``entry.runtime_data``.

Home Assistant keeps the runtime object of an entry there and removes it
when the entry is unloaded. Every lookup of a coordinator goes through
the two functions here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import LoxoneCoordinator

type LoxoneConfigEntry = ConfigEntry[LoxoneCoordinator]


def entry_coordinator(hass: HomeAssistant, entry_id: str | None) -> LoxoneCoordinator | None:
    """The coordinator of the Loxone entry ``entry_id``, or None when it is not loaded."""
    if not entry_id or hass is None:
        return None
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        return None
    return getattr(entry, "runtime_data", None)


def loaded_coordinators(hass: HomeAssistant) -> list[LoxoneCoordinator]:
    """The coordinators of all loaded Loxone entries."""
    return [
        coordinator
        for entry in hass.config_entries.async_entries(DOMAIN)
        if (coordinator := getattr(entry, "runtime_data", None)) is not None
    ]
