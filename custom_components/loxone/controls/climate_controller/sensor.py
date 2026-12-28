"""ClimateController: the demand sensor (LoxoneClimateController)."""

from __future__ import annotations

import json
import logging

from homeassistant.components.sensor import SensorEntity

from custom_components.loxone.core.entity import LoxoneEntity

from ...core.const import CLIMATE_DEMAND_KEY, CLIMATE_EVENT
from ...core.helpers import get_or_create_device

_LOGGER = logging.getLogger(__name__)


class LoxoneClimateController(LoxoneEntity, SensorEntity):
    """Climate controller sensor that fires demand events for IRoomControllerV2.

    Reads the control list from the ClimateController's state and fires
    CLIMATE_EVENT for each linked room controller with the current demand
    (1 = heating, -1 = cooling, 0 = idle).
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.hass = kwargs["hass"]
        self._stateAttribUuids = kwargs.get("states", {})
        self._stateAttribValues = {}
        self._heat_demand = 0
        self._cool_demand = 0
        # Last demand fired per room controller. The Miniserver resends the
        # whole control list every second or so, mostly unchanged. Shared via
        # hass.data so room controllers added later can read the current value.
        self._last_demand: dict[str, int] = (
            self.hass.data.setdefault(CLIMATE_DEMAND_KEY, {}) if self.hass is not None else {}
        )
        self.type = "ClimateController"

        self._attr_device_info = get_or_create_device(
            self.unique_id, self._attr_name, self.type, self.room
        )

    async def event_handler(self, e):
        update = False

        for key in set(self._stateAttribUuids.values()) & e.data.keys():
            raw = e.data[key]
            # Parse JSON control lists from the Miniserver
            if isinstance(raw, str) and raw.startswith("["):
                try:
                    parsed = json.loads(raw)
                    self._stateAttribValues[key] = parsed
                    # Fire demand events for each control in the list
                    heat_count = 0
                    cool_count = 0
                    for control in parsed:
                        demand = control.get("demand", 0)
                        if demand == 1:
                            heat_count += 1
                        elif demand == -1:
                            cool_count += 1
                        # Only fire when a room's demand changes: every
                        # event is written to the recorder's events table.
                        uuid = control["uuid"]
                        if self._last_demand.get(uuid) != demand:
                            self._last_demand[uuid] = demand
                            self.hass.bus.async_fire(
                                CLIMATE_EVENT,
                                {"uuid": uuid, "value": demand},
                            )
                    self._heat_demand = heat_count
                    self._cool_demand = cool_count
                except (json.JSONDecodeError, TypeError, KeyError) as err:
                    _LOGGER.debug("ClimateController JSON parse error: %s", err)
            else:
                self._stateAttribValues[key] = raw
            update = True

        if update:
            self.schedule_update_ha_state()

    @property
    def native_value(self):
        """Return summary state."""
        if self._heat_demand > 0:
            return f"Heating ({self._heat_demand})"
        if self._cool_demand > 0:
            return f"Cooling ({self._cool_demand})"
        return "Idle"

    @property
    def extra_state_attributes(self):
        """Return detailed demand attributes."""
        return {
            **self._attr_extra_state_attributes,
            "heat_demand": self._heat_demand,
            "cool_demand": self._cool_demand,
            "device_type": self.type,
        }
