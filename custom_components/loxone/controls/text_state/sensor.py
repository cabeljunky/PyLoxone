"""TextState: the sensor with the status text, icon and colour (LoxoneTextStateSensor)."""

from __future__ import annotations

import json
import logging
from typing import Any

from ...core.helpers import get_or_create_device

_LOGGER = logging.getLogger(__name__)
from ...platforms.sensor import LoxoneTextSensor

# Home Assistant rejects a state longer than 255 characters.
TEXT_STATE_MAX_LENGTH = 255

def text_state_icon_and_color(raw: Any) -> dict[str, str]:
    """Parse a TextState ``iconAndColor`` payload (#529).

    Spec (Structure File, TextState): a text state holding JSON such as
    ``{"icon": "Icons/xxxx.svg", "color": "#45864A"}``, since 13.1. Older
    firmware has no such state; anything that is not a JSON object with
    string values yields ``{}`` instead of an exception.
    """
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    if not isinstance(raw, dict):
        return {}
    parsed = {}
    for key in ("icon", "color"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            parsed[key] = value.strip()
    return parsed

class LoxoneTextStateSensor(LoxoneTextSensor):
    """The "Status" block (``TextState``, #529): a read-only text sensor.

    The text arrives as a text event on ``textAndIcon``. A text longer
    than Home Assistant's 255-character state limit is cut, with the full
    text in the ``text`` attribute. The block's icon and colour
    (``iconAndColor``) become the ``loxone_icon`` and ``color``
    attributes; the icon is a Loxone SVG path, not an ``mdi:`` name, so
    it is kept out of the ``icon`` attribute the frontend renders.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.type = "TextState"
        states = self.states if isinstance(getattr(self, "states", None), dict) else {}
        self._state_uuid = states.get("textAndIcon") or self.uuidAction
        self._icon_color_uuid = states.get("iconAndColor")
        self._icon_and_color: dict[str, str] = {}
        self._attr_device_info = get_or_create_device(
            self.unique_id, self._attr_name, self.type, kwargs.get("room", "")
        )

    async def event_handler(self, e):
        request_update = False
        if self._icon_color_uuid and self._icon_color_uuid in e.data:
            self._icon_and_color = text_state_icon_and_color(
                e.data[self._icon_color_uuid]
            )
            request_update = True
        if self._state_uuid in e.data:
            self._state = str(e.data[self._state_uuid])
            request_update = True
        if request_update:
            self.async_schedule_update_ha_state()

    @property
    def native_value(self):
        """Return the text, cut to Home Assistant's state length limit."""
        text = self._state
        if isinstance(text, str) and len(text) > TEXT_STATE_MAX_LENGTH:
            return text[: TEXT_STATE_MAX_LENGTH - 1] + "…"
        return text

    async def async_set_value(self, value):
        """The Status block is an output; it takes no value."""
        _LOGGER.warning("Ignoring write to read-only TextState '%s'", self._attr_name)

    @property
    def extra_state_attributes(self):
        """Return device specific state attributes."""
        attributes = {
            **super().extra_state_attributes,
            "state_uuid": self._state_uuid,
        }
        if "icon" in self._icon_and_color:
            attributes["loxone_icon"] = self._icon_and_color["icon"]
        if "color" in self._icon_and_color:
            attributes["color"] = self._icon_and_color["color"]
        if isinstance(self._state, str) and len(self._state) > TEXT_STATE_MAX_LENGTH:
            attributes["text"] = self._state
        return attributes
