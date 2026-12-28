"""Devices that are no longer in the structure file (rule stale-devices).

Every device of the integration is identified by something of the
structure file: a control's ``uuidAction`` (also as ``<uuid>/<suffix>``
for the parts of a control), the Miniserver's serial number, or
``<serial>_<uuid>`` for an Intercom. A device none of whose identifiers
leads back to the structure file of its entry is gone from the Loxone
configuration: it is removed at setup, and the user may delete it.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

_PARTS = re.compile(r"[/_]")


def configuration_changed(old: dict[str, Any] | None, new: dict[str, Any] | None) -> bool:
    """Whether a new structure file has other controls than the old one (rule dynamic-devices).

    ``lastModified`` changes whenever the Loxone configuration is saved; a
    file without it is compared by its controls (type and name).
    """
    if not old or not new or old is new:
        return False
    if old.get("lastModified") and new.get("lastModified"):
        return old["lastModified"] != new["lastModified"]

    def controls(structure: dict[str, Any]) -> dict[str, tuple]:
        return {
            uuid: (control.get("type"), control.get("name"), sorted(control.get("subControls") or {}))
            for uuid, control in (structure.get("controls") or {}).items()
            if isinstance(control, dict)
        }

    return controls(old) != controls(new)


def structure_strings(structure: dict[str, Any]) -> set[str]:
    """Every key and string value of the structure file."""
    found: set[str] = set()
    stack: list[Any] = [structure]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            for key, value in item.items():
                found.add(str(key))
                stack.append(value)
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, str):
            found.add(item)
    return found


def is_current(identifier: str, known: set[str], serials: set[str]) -> bool:
    """True when the device identifier leads back to the structure file."""
    if identifier in known or identifier in serials:
        return True
    parts = [part for part in _PARTS.split(identifier) if part]
    # <serial>_<uuid>: the Intercom of this Miniserver; <uuid>/<suffix>: a part of a control.
    return any(part in known for part in parts if part not in serials)


def _loxone_identifiers(device: dr.DeviceEntry) -> list[str]:
    return [value for domain, value in device.identifiers if domain == DOMAIN]


def device_is_current(device: dr.DeviceEntry, structure: dict[str, Any], serials: set[str]) -> bool:
    """True when the device is still in the structure file (or not one of ours)."""
    identifiers = _loxone_identifiers(device)
    if not identifiers:
        return True
    known = structure_strings(structure)
    return any(is_current(identifier, known, serials) for identifier in identifiers)


@callback
def async_remove_stale_devices(
    hass: HomeAssistant, config_entry: ConfigEntry, structure: dict[str, Any], serials: set[str]
) -> list[str]:
    """Remove the entry's devices that are no longer in the structure file.

    Returns the names of the removed devices. Their entities go with them.
    """
    if not isinstance(structure, dict) or not structure.get("controls"):
        # No structure file (yet): nothing can be told apart, so nothing goes.
        return []
    registry = dr.async_get(hass)
    known = structure_strings(structure)
    removed = []
    for device in dr.async_entries_for_config_entry(registry, config_entry.entry_id):
        identifiers = _loxone_identifiers(device)
        if not identifiers or any(is_current(identifier, known, serials) for identifier in identifiers):
            continue
        registry.async_remove_device(device.id)
        removed.append(device.name_by_user or device.name or device.id)
    if removed:
        _LOGGER.info("Removed %d devices that are no longer in the Loxone configuration: %s",
                     len(removed), ", ".join(sorted(map(str, removed))))
    return removed
