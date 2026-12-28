"""Diagnostics support for Pyloxone."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from ..core.entry import entry_coordinator


# Keys of the structure file that identify the Miniserver, its place or a
# person; their values are replaced at any depth. ``caller`` (phone numbers),
# ``mailer`` (mail addresses), ``partnerInfo`` (the installer) and
# ``currentUser`` go as a whole; the controls keep their names and states.
STRUCTURE_FILE_REDACT = {
    "serialNr", "serial", "projectName", "localUrl", "remoteUrl", "hostname", "location", "latitude",
    "longitude", "altitude", "currentUser", "partnerInfo", "caller", "mailer", "phoneNumber", "eMailAddress",
    "host", "mac", "address", "lastuser", "lastcode",
}
# Keys of the config entry: the address and the credentials.
ENTRY_REDACT = {CONF_HOST, CONF_USERNAME, CONF_PASSWORD, "token", "unsecure_password", "audioserver_host"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, config_entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    # The structure file of *this* entry: with several Miniservers the
    # first loaded one used to be returned for every entry.
    coordinator = entry_coordinator(hass, config_entry.entry_id)
    miniserver = getattr(coordinator, "miniserver", None)
    if miniserver is None:
        return {"error": "Config entry is not loaded"}
    result: dict[str, Any] = {
        "entry": {
            "data": async_redact_data(dict(getattr(config_entry, "data", None) or {}), ENTRY_REDACT),
            "options": async_redact_data(dict(getattr(config_entry, "options", None) or {}), ENTRY_REDACT),
        },
        "LoxAPP3.json": async_redact_data(miniserver.lox_config.json, STRUCTURE_FILE_REDACT),
    }
    # Audio diagnostics (opt-in, see controls/audio_zone_v2/diagnostics.py): only while the
    # collector runs. Its own limits are listed with it.
    diagnostics = getattr(coordinator, "audio_diagnostics", None)
    if diagnostics is not None and not diagnostics.closed:
        from importlib.metadata import PackageNotFoundError, version

        from homeassistant.const import __version__ as ha_version

        def _version(package: str) -> str | None:
            try:
                return version(package)
            except PackageNotFoundError:
                return None

        result["audio"] = {
            "evidence": await diagnostics.async_export(),
            "environment": {"home_assistant": ha_version, "pyloxone_api": _version("pyloxone-api"),
                            "pyloxone_audio": _version("PyLoxone-Audio")},
            "evidence_limits": ["No commands from before opt-in", "Socket send is not device execution",
                                "Numeric position replies are echoes, not physical movement",
                                "No audio, titles or private announcement text"],
        }
    return result
