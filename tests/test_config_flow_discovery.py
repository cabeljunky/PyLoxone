"""Unique ID, reconfigure flow and DHCP discovery of the config flow.

Quality scale rules unique-config-entry, reconfiguration-flow, discovery
and discovery-update-info. The entry's unique ID is the Miniserver's
serial number, which is also its MAC address (Loxone's prefix 504F94).
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from pyloxone_api.exceptions import LoxoneTwoStepError, LoxoneUnauthorisedError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.loxone.core.const import DOMAIN
from custom_components.loxone.core.helpers import normalized_serial
from custom_components.loxone.platforms import config_flow
from custom_components.loxone.platforms.config_flow import host_with_address

SERIAL = "504F94A00001"
TOKEN = {"token": "token-value", "hash_alg": "SHA256", "valid_until": 2_000_000_000}
OPTIONS = {"host": "192.0.2.10", "port": 80, "username": "user", "verify_ssl": False}


class FakeConnection:
    serial = "50:4F:94:A0:00:01"
    instances: list = []
    # Errors the next logins raise, in order; a callable gets the code.
    errors: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.miniserver_serial = FakeConnection.serial
        self.structure_file = None
        FakeConnection.instances.append(self)

    async def open(self, session=None, connect_websocket=True, max_tries=5):
        if FakeConnection.errors:
            error = FakeConnection.errors.pop(0)
            if error is not None:
                raise error
        self.kwargs["token_store"].save(dict(TOKEN))

    async def close(self):
        pass


@pytest.fixture(autouse=True)
def _fake_connection(monkeypatch, enable_custom_integrations):
    FakeConnection.serial = "50:4F:94:A0:00:01"
    FakeConnection.instances = []
    FakeConnection.errors = []
    monkeypatch.setattr(config_flow, "LoxoneConnection", FakeConnection)
    monkeypatch.setattr(config_flow, "async_get_clientsession", lambda hass: "SESSION")
    with patch("custom_components.loxone.async_setup_entry", return_value=True):
        yield


def _entry(hass, host="192.0.2.10", unique_id=SERIAL):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=unique_id, data=dict(TOKEN),
                            options={**OPTIONS, "host": host}, version=5)
    entry.add_to_hass(hass)
    return entry


def _suggested(result, key):
    for marker in result["data_schema"].schema:
        if str(marker) == key:
            return (marker.description or {}).get("suggested_value")
    return None


def test_serial_forms():
    assert normalized_serial("50:4f:94:a0:00:01") == SERIAL
    assert normalized_serial("504F94A00001") == SERIAL
    assert normalized_serial("") is None
    assert normalized_serial(None) is None


@pytest.mark.parametrize(("host", "expected"), [
    ("192.0.2.10", "192.0.2.20"),
    ("192.0.2.10:8080", "192.0.2.20:8080"),
    ("https://192.0.2.10:443/", "https://192.0.2.20:443/"),
    ("http://192.0.2.10", "http://192.0.2.20"),
    ("192.0.2.20", "192.0.2.20"),
    ("loxone.local", None),
    ("connect.loxonecloud.com/504F94A00001", None),
    ("https://dns.example.invalid", None),
])
def test_only_a_plain_address_follows_dhcp(host, expected):
    assert host_with_address(host, "192.0.2.20") == expected


async def test_setup_uses_the_serial_and_refuses_the_same_miniserver_twice(hass):
    user_input = {"username": "user", "password": "pw", "host": "192.0.2.10", "port": 80, "verify_ssl": False}
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == SERIAL
    assert "password" not in result["result"].options

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**user_input, "host": "192.0.2.11"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_changes_the_address_and_the_login(hass):
    entry = _entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert _suggested(result, "host") == "192.0.2.10"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "192.0.2.30", "port": 443, "verify_ssl": True, "username": "other", "password": "pw"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.options["host"] == "192.0.2.30"
    assert entry.options["port"] == 443
    assert entry.options["username"] == "other"
    assert "password" not in entry.options
    assert entry.data["token"] == "token-value"
    assert FakeConnection.instances[-1].kwargs["password"] == "pw"


async def test_reconfigure_to_another_miniserver_is_refused(hass):
    entry = _entry(hass)
    FakeConnection.serial = "50:4F:94:A0:00:99"
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": "192.0.2.30", "port": 80, "verify_ssl": False, "username": "user", "password": "pw"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_miniserver"
    assert entry.options["host"] == "192.0.2.10"


async def test_dhcp_offers_an_unknown_miniserver_for_setup(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip="192.0.2.40", hostname="loxone", macaddress="504f94a00002"),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert _suggested(result, "host") == "192.0.2.40"


async def test_dhcp_moves_a_known_miniserver_to_its_new_address(hass):
    entry = _entry(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip="192.0.2.20", hostname="loxone", macaddress="504f94a00001"),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.options["host"] == "192.0.2.20"


async def test_dhcp_leaves_a_host_name_alone(hass):
    entry = _entry(hass, host="loxone.local")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip="192.0.2.20", hostname="loxone", macaddress="504f94a00001"),
    )
    assert result["type"] is FlowResultType.ABORT
    assert entry.options["host"] == "loxone.local"


RECONFIGURE = {"host": "192.0.2.30", "port": 80, "verify_ssl": False, "username": "user", "password": "pw"}


async def test_a_username_that_is_not_latin_1_is_refused(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**OPTIONS, "username": "用户", "password": "pw"})
    assert result["errors"] == {"base": "invalid_credentials_encoding"}

    entry = _entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**RECONFIGURE, "username": "用户"})
    assert result["errors"] == {"base": "invalid_credentials_encoding"}
    assert FakeConnection.instances == []


async def test_reconfigure_with_a_two_step_code(hass):
    entry = _entry(hass)
    FakeConnection.errors = [LoxoneTwoStepError("code needed", code=460, methods=["totp"], length=6)]
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], RECONFIGURE)
    assert result["step_id"] == "reconfigure_otp"

    # No digits: asked again without a login.
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"otp": "abc"})
    assert result["errors"] == {"base": "otp_required"}

    # A refused code, then one that needs a new code again.
    FakeConnection.errors = [LoxoneTwoStepError("wrong", code=463),
                             LoxoneTwoStepError("again", code=460, methods=["totp"], length=6)]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"otp": "111111"})
    assert result["errors"] == {"base": "otp_invalid"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"otp": "222222"})
    assert result["errors"] == {"base": "otp_required"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"otp": "333333"})
    assert result["reason"] == "reconfigure_successful"
    assert FakeConnection.instances[-1].kwargs["otp"] == "333333"
    assert entry.options["host"] == "192.0.2.30"


async def test_reconfigure_with_a_wrong_password_after_the_code(hass):
    entry = _entry(hass)
    FakeConnection.errors = [LoxoneTwoStepError("code needed", code=460, methods=["totp"], length=6),
                             LoxoneUnauthorisedError("wrong password")]
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], RECONFIGURE)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"otp": "123456"})
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"base": "invalid_auth"}
    assert _suggested(result, "host") == "192.0.2.30"


@pytest.mark.parametrize(("error", "key"), [
    (LoxoneTwoStepError("blocked", code=466), "otp_blocked"),
    (LoxoneUnauthorisedError("wrong password"), "invalid_auth"),
])
async def test_reconfigure_shows_the_login_error(hass, error, key):
    entry = _entry(hass)
    FakeConnection.errors = [error]
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], RECONFIGURE)
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"base": key}
    assert entry.options["host"] == "192.0.2.10"


async def test_reauth_with_another_miniserver_is_refused(hass):
    entry = _entry(hass)
    FakeConnection.serial = "50:4F:94:A0:00:99"
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"username": "user", "password": "pw"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_miniserver"


async def test_dhcp_skips_the_entries_of_other_miniservers(hass):
    other = _entry(hass, unique_id="504F94A00009")
    entry = _entry(hass, host="192.0.2.11")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip="192.0.2.21", hostname="loxone", macaddress="504f94a00001"),
    )
    assert result["reason"] == "already_configured"
    assert entry.options["host"] == "192.0.2.21"
    assert other.options["host"] == "192.0.2.10"
