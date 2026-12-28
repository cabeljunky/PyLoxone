"""Pushbutton: a button, the binary sensor Active and the diagnostic sensor Button type.
"""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import Platform

from ..base import ControlDef, SetupContext, ZoneDetailSensor
from ..spec import BinarySpec, spec_controls


def _button(control: dict, ctx: SetupContext) -> list:
    from ...platforms.button import LoxoneButton

    return [LoxoneButton(control)]

# Spec (Pushbutton): details.type 511 scene, 71 virtual input shown as a push
# button, missing for the push-button block.
PUSHBUTTON_TYPES = {511: "scene", 71: "virtual_input"}
PUSHBUTTON_BLOCK = "push_button"

def _pushbutton_details(control: dict, ctx: SetupContext) -> list:
    """The details of a Pushbutton as the diagnostic sensor "Button type"; the
    other details (not in the spec) are its attributes."""
    details = control.get("details") or {}
    raw = details.get("type")
    kind = PUSHBUTTON_BLOCK if raw is None else PUSHBUTTON_TYPES.get(_int(raw))
    attributes = {"raw_type": raw, "lockable": details.get("jLockable"),
                  "control_history": details.get("controlHistory"), "has_history": details.get("hasHistory")}
    sensor = ZoneDetailSensor(control, "button-type", "Button type", kind,
                              {k: v for k, v in attributes.items() if v is not None}, "mdi:gesture-tap-button")
    sensor._attr_device_class = SensorDeviceClass.ENUM  # noqa: SLF001
    sensor._attr_options = [PUSHBUTTON_BLOCK, *PUSHBUTTON_TYPES.values()]  # noqa: SLF001
    return [sensor]

def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


CONTROLS = (
    ControlDef(types=("Pushbutton",), platform=Platform.BUTTON, factory=_button),
    # Spec (Pushbutton): "active" is the current state of the button.
    *spec_controls(("Pushbutton",), binary_sensors=(
        BinarySpec(key="active", state="active", name="Active", icon="mdi:gesture-tap-button"),
    ), extra={Platform.SENSOR: _pushbutton_details}),
)
