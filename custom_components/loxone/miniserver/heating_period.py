"""Heating and cooling period of the Miniserver.

``jdev/sps/calendargetheatperiod`` and ``jdev/sps/calendargetcoolperiod``
(Loxone document "Operating Mode Schedule") return the period as
``MM-DD/MM-DD`` (start / end), for example ``10-15/04-15``. Any user may
ask. Two binary sensors on the Miniserver device are on while today lies
in the period; the attributes ``start`` and ``end`` give the days.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity, DataUpdateCoordinator, UpdateFailed)
from homeassistant.util import dt as dt_util
from pyloxone_api.exceptions import (LoxoneCommandError, LoxoneConnectionError,
                                     LoxoneTimeOutError)

from ..core.entity import connection_state_signal
from . import operating_modes as oms
from ..core.entity import TranslatedName

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from . import MiniServer

_LOGGER = logging.getLogger(__name__)

# The state changes with the day; the period itself rarely.
REFRESH_INTERVAL = dt.timedelta(hours=1)
RETRY_INTERVAL = dt.timedelta(minutes=1)

PERIODS = (
    # key, command, name, icon
    ("heating_period", oms.CMD_HEAT_PERIOD, "Heating period", "mdi:radiator"),
    ("cooling_period", oms.CMD_COOL_PERIOD, "Cooling period", "mdi:snowflake"),
)


def heating_period_entities(hass: HomeAssistant, config_entry: ConfigEntry, miniserver: MiniServer) -> list:
    if not (miniserver.serial or miniserver.miniserver_id):
        return []
    coordinator = PeriodCoordinator(hass, config_entry)
    return [LoxonePeriodSensor(coordinator, miniserver, key, name, icon) for key, _, name, icon in PERIODS]


class PeriodCoordinator(DataUpdateCoordinator[dict[str, str | None]]):
    """Reads both periods (key -> ``MM-DD/MM-DD`` or ``None``)."""

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name="Loxone heating and cooling period",
            update_interval=REFRESH_INTERVAL,
        )

    @property
    def api(self):
        loxone = getattr(self.config_entry, "runtime_data", None)
        return getattr(loxone, "api", None)

    @property
    def session_ready(self) -> bool:
        """Connected and logged in, so the Miniserver can answer."""
        return bool(getattr(getattr(self.config_entry, "runtime_data", None), "session_ready", False))

    async def _async_update_data(self) -> dict[str, str | None]:
        api = self.api
        if api is None:
            self.update_interval = RETRY_INTERVAL
            raise UpdateFailed("The Miniserver is not loaded")
        if not self.session_ready:
            # Not logged in (yet), e.g. Home Assistant's update when the
            # entity is added: keep what was read; "connected" reads again.
            self.update_interval = RETRY_INTERVAL
            return self.data
        data: dict[str, str | None] = {}
        for key, command, _, _ in PERIODS:
            try:
                value = await oms.async_request(api, command)
            except (LoxoneConnectionError, LoxoneTimeOutError) as err:
                self.update_interval = RETRY_INTERVAL
                raise UpdateFailed(f"Miniserver not reachable: {err}") from err
            except LoxoneCommandError as err:
                # An older Miniserver without the command: no period.
                _LOGGER.debug("%s refused: %s", command, err)
                value = None
            except ValueError as err:
                raise UpdateFailed(str(err)) from err
            data[key] = value if isinstance(value, str) and value.strip() else None
        self.update_interval = REFRESH_INTERVAL
        return data


class LoxonePeriodSensor(TranslatedName, CoordinatorEntity[PeriodCoordinator], BinarySensorEntity):
    """On while today lies in the heating (cooling) period."""

    _attr_has_entity_name = True
    _relative_name = False

    def __init__(self, coordinator: PeriodCoordinator, miniserver: MiniServer, key: str, name: str, icon: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_name = name
        self._attr_icon = icon
        identifier = miniserver.serial or miniserver.miniserver_id
        self._attr_unique_id = f"{identifier}-{key.replace('_', '-')}"
        self._attr_device_info = miniserver.device_info

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                connection_state_signal(self.coordinator.config_entry.entry_id),
                self._async_connection_state_changed,
            )
        )
        # One refresh for both sensors; before the websocket is up it waits for it.
        if self._key == PERIODS[0][0] and self.coordinator.session_ready:
            self.coordinator.config_entry.async_create_background_task(
                self.hass, self.coordinator.async_refresh(), name="loxone heating and cooling period"
            )

    @callback
    def _async_connection_state_changed(self) -> None:
        if (
            self._key == PERIODS[0][0]
            and self.coordinator.session_ready
            and (not self.coordinator.last_update_success or self.coordinator.data is None)
        ):
            self.coordinator.config_entry.async_create_background_task(
                self.hass, self.coordinator.async_request_refresh(), name="loxone heating and cooling period"
            )

    @property
    def _period(self):
        return oms.parse_period((self.coordinator.data or {}).get(self._key))

    @property
    def is_on(self) -> bool | None:
        if not self.coordinator.data:
            return None
        period = self._period
        return oms.in_period(period, dt_util.now().date()) if period else False

    @property
    def extra_state_attributes(self) -> dict:
        period = self._period
        if not period:
            return {"start": None, "end": None}
        (sm, sd), (em, ed) = period
        return {"start": f"{sm:02d}-{sd:02d}", "end": f"{em:02d}-{ed:02d}"}
