"""The Miniserver's settings, its heating and cooling period and the
operating mode schedule are read once the connection is logged in.

The platforms are set up before the websocket is open; reading earlier
only logged "Error fetching ...: Miniserver not reachable: Not connected".
"""

from __future__ import annotations

import json
import logging
from unittest.mock import AsyncMock

from pytest_homeassistant_custom_component.common import MockConfigEntry

ANSWERS = {"calendargetheatperiod": "10-15/04-15", "calendargetcoolperiod": "06-01/08-31", "calendargetentries": "[]"}


def _reply(command, matcher, timeout):
    name = command.split("/")[2] if command.startswith("jdev/sps/") else command.rsplit("/", 1)[-1]
    return json.dumps({"LL": {"control": command, "value": ANSWERS.get(name, "x"), "Code": "200"}})


async def test_nothing_is_read_before_the_login(hass, monkeypatch, mock_connection, mock_entry, setup_loxone_entry,
                                                caplog):
    from pyloxone_api.connection import LoxoneConnection

    states = []

    async def logging_in(self, on_state=None, callback=None, **kwargs):
        # Up, but the login has not finished: no "connected" yet.
        states.append(on_state)
        await self._fake_closed.wait()

    monkeypatch.setattr(LoxoneConnection, "run", logging_in)
    request = AsyncMock(side_effect=_reply)
    monkeypatch.setattr(LoxoneConnection, "_request_bare_reply", request, raising=True)
    caplog.set_level(logging.ERROR, logger="custom_components.loxone")
    entry = MockConfigEntry(domain="loxone", version=mock_entry.version, data=dict(mock_entry.data),
                            options={**mock_entry.options, "generate_schedule_calendars": True},
                            unique_id=mock_entry.unique_id)
    await setup_loxone_entry(entry)
    await hass.async_block_till_done()
    assert states and request.await_count == 0
    assert "Error fetching" not in caplog.text

    # Logged in: the first "connected" reads them.
    states[0]("connected")
    await hass.async_block_till_done()
    commands = {call.args[0] for call in request.await_args_list}
    assert any("calendargetheatperiod" in command for command in commands)
    assert len(commands) > 2  # the settings too
    assert "Error fetching" not in caplog.text
    heat = next(e for e in hass.data["entity_components"]["binary_sensor"].entities
                if getattr(e, "_key", None) == "heating_period")
    assert heat.extra_state_attributes == {"start": "10-15", "end": "04-15"}
