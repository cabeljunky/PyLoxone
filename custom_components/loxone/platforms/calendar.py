"""The operating mode schedule of the Miniserver as a calendar.

The calendars of the schedules (daytimers) and alarm clocks are made in
``controls/daytimer/__init__.py`` and ``controls/alarm_clock/__init__.py``; they use the
entries read here. They are only made with the option
``generate_schedule_calendars`` (off by default).

Each entry of the schedule (Loxone document "Operating Mode Schedule")
becomes all-day events on the days its operating mode is active. Read
only: the entries are changed with the ``loxone.*_operating_mode_entry``
actions or in Loxone Config. The Miniserver gives the entries to users
with administrative rights only.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import TYPE_CHECKING

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.const import Platform
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity, DataUpdateCoordinator, UpdateFailed)
from homeassistant.util import dt as dt_util
from pyloxone_api.exceptions import (LoxoneCommandError, LoxoneConnectionError,
                                     LoxoneTimeOutError)

from ..core.entity import connection_state_signal
from ..miniserver import operating_modes as oms
from ..core.const import CONF_SCHEDULE_CALENDARS, DEFAULT_SCHEDULE_CALENDARS
from ..controls import SetupContext, build_control_entities
from ..controls.daytimer import OPERATING_MODE_SCHEDULE
from ..miniserver import get_miniserver_from_hass
from ..core.entity import TranslatedName

# Values are pushed over the Miniserver's websocket and commands share that
# one connection, which pyloxone-api serialises: no limit is needed here.
PARALLEL_UPDATES = 0

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from ..miniserver import MiniServer

_LOGGER = logging.getLogger(__name__)

REFRESH_INTERVAL = dt.timedelta(hours=1)
# Not connected yet (the websocket opens after the platforms are set up).
RETRY_INTERVAL = dt.timedelta(minutes=1)
# Refused (no administrative rights): ask again now and then.
REFUSED_INTERVAL = dt.timedelta(hours=24)
# How far ahead the current / next event is looked for.
LOOKAHEAD = dt.timedelta(days=400)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the operating mode schedule calendar and the schedule calendars."""
    miniserver = get_miniserver_from_hass(hass, config_entry)
    entities: list = []
    coordinator = None
    if miniserver.serial or miniserver.miniserver_id:
        coordinator = OperatingModeScheduleCoordinator(hass, config_entry)
        entities.append(LoxoneOperatingModeCalendar(coordinator, miniserver))
    loxconfig = miniserver.lox_config.json
    if not config_entry.options.get(CONF_SCHEDULE_CALENDARS, DEFAULT_SCHEDULE_CALENDARS):
        # Switched off: also forget the calendars of an earlier setup.
        _async_remove_schedule_calendars(hass, config_entry)
    elif loxconfig is not None:
        ctx = SetupContext(hass, config_entry, miniserver, loxconfig, async_add_entities)
        # The schedules read the operating mode schedule through the same coordinator.
        ctx.cache[OPERATING_MODE_SCHEDULE] = coordinator
        entities.extend(build_control_entities(Platform.CALENDAR, ctx))
    async_add_entities(entities)


def _async_remove_schedule_calendars(hass: HomeAssistant, config_entry: ConfigEntry) -> None:
    """Remove the schedule and alarm clock calendars from the entity registry."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, config_entry.entry_id):
        if entity.domain == Platform.CALENDAR and str(entity.unique_id).endswith("-calendar"):
            registry.async_remove(entity.entity_id)


class OperatingModeScheduleCoordinator(DataUpdateCoordinator[list[dict]]):
    """Reads the entries of the schedule from the Miniserver."""

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name="Loxone operating mode schedule",
            update_interval=REFRESH_INTERVAL,
        )
        self._refused_logged = False

    @property
    def api(self):
        loxone = getattr(self.config_entry, "runtime_data", None)
        return getattr(loxone, "api", None)

    @property
    def session_ready(self) -> bool:
        """Connected and logged in, so the Miniserver can answer."""
        return bool(getattr(getattr(self.config_entry, "runtime_data", None), "session_ready", False))

    @property
    def operating_modes(self) -> dict[int, str]:
        return oms.operating_mode_names(getattr(self.api, "structure_file", None))

    async def _async_update_data(self) -> list[dict]:
        api = self.api
        if api is None:
            self.update_interval = RETRY_INTERVAL
            raise UpdateFailed("The Miniserver is not loaded")
        if not self.session_ready:
            # Not logged in (yet), e.g. Home Assistant's update when the
            # entity is added: keep what was read; "connected" reads again.
            self.update_interval = RETRY_INTERVAL
            return self.data
        try:
            entries = await oms.async_get_entries(api)
        except (LoxoneConnectionError, LoxoneTimeOutError) as err:
            self.update_interval = RETRY_INTERVAL
            raise UpdateFailed(f"Miniserver not reachable: {err}") from err
        except LoxoneCommandError as err:
            self.update_interval = REFUSED_INTERVAL
            if not self._refused_logged:
                self._refused_logged = True
                _LOGGER.warning(
                    "The Miniserver refused the operating mode schedule (%s); "
                    "it gives it to users with administrative rights only",
                    err,
                )
            raise UpdateFailed(f"Refused: {err}") from err
        except ValueError as err:
            raise UpdateFailed(str(err)) from err
        self.update_interval = REFRESH_INTERVAL
        return entries


class LoxoneOperatingModeCalendar(TranslatedName, CoordinatorEntity[OperatingModeScheduleCoordinator], CalendarEntity):
    """The days on which the schedule switches an operating mode on."""

    _attr_has_entity_name = True
    _relative_name = False
    _attr_name = "Operating mode schedule"
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: OperatingModeScheduleCoordinator, miniserver: MiniServer) -> None:
        super().__init__(coordinator)
        identifier = miniserver.serial or miniserver.miniserver_id
        self._attr_unique_id = f"{identifier}-operating-mode-schedule"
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
        # Before the websocket is up the first refresh waits for it.
        if self.coordinator.session_ready:
            self.coordinator.config_entry.async_create_background_task(
                self.hass, self.coordinator.async_refresh(), name="loxone operating mode schedule"
            )

    @callback
    def _async_connection_state_changed(self) -> None:
        # Connected again: read the entries now instead of after the interval.
        if self.coordinator.session_ready and (
            not self.coordinator.last_update_success or self.coordinator.data is None
        ):
            self.coordinator.config_entry.async_create_background_task(
                self.hass, self.coordinator.async_request_refresh(), name="loxone operating mode schedule"
            )

    def _events(self, start: dt.date, end: dt.date) -> list[CalendarEvent]:
        names = self.coordinator.operating_modes
        events = []
        for entry in self.coordinator.data or []:
            try:
                mode_name = names.get(int(entry.get("operatingMode")))
            except (TypeError, ValueError):
                mode_name = None
            name = str(entry.get("name") or mode_name or "Operating mode")
            summary = f"{name} ({mode_name})" if mode_name and mode_name != name else name
            for first, after_last in oms.occurrences(entry, start, end):
                events.append(
                    CalendarEvent(
                        start=first,
                        end=after_last,
                        summary=summary,
                        description=f"Operating mode: {mode_name}" if mode_name else None,
                        uid=f"{entry.get('uuid')}-{first.isoformat()}",
                    )
                )
        return sorted(events, key=lambda event: (event.start, event.summary))

    @property
    def event(self) -> CalendarEvent | None:
        """The event of today, or else the next one."""
        today = dt_util.now().date()
        events = self._events(today, today + LOOKAHEAD)
        return events[0] if events else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: dt.datetime, end_date: dt.datetime
    ) -> list[CalendarEvent]:
        start = dt_util.as_local(start_date).date()
        # All-day events: a day counts if the range reaches into it.
        end = dt_util.as_local(end_date).date() + dt.timedelta(days=1)
        return [
            event
            for event in self._events(start, end)
            if event.start_datetime_local < end_date and event.end_datetime_local > start_date
        ]
