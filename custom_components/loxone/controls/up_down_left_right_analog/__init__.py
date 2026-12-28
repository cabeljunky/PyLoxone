"""UpDownLeftRight analog (UpDownAnalog, LeftRightAnalog): details ``format``, ``min``,
``max``, ``step``; states ``value``, ``error``; command ``{value}``. A number
and an error binary sensor.

The JSON types are the ones Loxone structure files carry (``UpDownDigital`` is in
the test structure, the other three are inferred from it).
"""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.const import EntityCategory, Platform

from ..base import SetupContext
from ..spec import BinarySpec, NumberSpec, SpecNumber, build_spec_entities, clean_unit, number, spec_controls


ANALOG = ("UpDownAnalog", "LeftRightAnalog")

def _detail(name: str):
    return lambda control: number((control.get("details") or {}).get(name))

def _number(control: dict, ctx: SetupContext) -> list:
    details = control.get("details") or {}
    unit = clean_unit(details["format"]) if details.get("format") else None
    spec = NumberSpec(key="", state="value", name="", command="{value}", min=0, max=100,
                      step=number(details.get("step")) or 1, min_fn=_detail("min"), max_fn=_detail("max"),
                      unit=unit or None, icon="mdi:arrow-up-down")
    return build_spec_entities(control, (spec,), SpecNumber)


CONTROLS = spec_controls(
    ANALOG,
    binary_sensors=(
        BinarySpec(key="error", state="error", name="Invalid value", device_class=BinarySensorDeviceClass.PROBLEM,
                   category=EntityCategory.DIAGNOSTIC),
    ),
    extra={Platform.NUMBER: _number},
)
