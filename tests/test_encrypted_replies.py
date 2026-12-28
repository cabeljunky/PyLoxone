"""Replies to encrypted commands.

pyloxone-api sends the operating mode, settings and wallbox manager
commands encrypted (``jdev/sys/enc/<cipher>``); the Miniserver's reply
names that encrypted command in ``control``, not the plain command. A
matcher that only knew the plain command never saw its reply and the
request ended with "No reply to calendargetheatperiod" (and ntp, ...).
"""

from __future__ import annotations

import json
from urllib.parse import unquote

import pytest
from pyloxone_api.connection import LoxoneConnection

from custom_components.loxone.miniserver import operating_modes as oms


@pytest.fixture
def api():
    connection = LoxoneConnection.__new__(LoxoneConnection)
    connection._aes_key = bytes(range(32))
    connection._iv = bytes(range(16))
    return connection


def _reply(api, sent: str, value="10-15/04-15", escaped=False) -> str:
    # The Miniserver echoes the cipher without the %-encoding.
    control = unquote(api._encrypt_command(sent))
    body = json.dumps({"LL": {"control": control, "value": value, "Code": "200"}})
    return body.replace("/", "\\/") if escaped else body


@pytest.mark.parametrize("escaped", [False, True])
@pytest.mark.parametrize("sent", ["salt/0a1b/jdev/sps/calendargetheatperiod\x00",
                                  "nextSalt/0a1b/2c3d/jdev/sps/calendargetheatperiod\x00"])
def test_the_echo_of_the_encrypted_command_is_the_reply(api, sent, escaped):
    matcher = oms.reply_matcher(api, "jdev/sps/calendargetheatperiod")
    assert matcher.match(_reply(api, sent, escaped=escaped))


def test_the_reply_to_another_command_is_not(api):
    matcher = oms.reply_matcher(api, "jdev/sps/calendargetheatperiod")
    assert not matcher.match(_reply(api, "salt/0a1b/jdev/sps/calendargetcoolperiod\x00"))
    assert not matcher.match(_reply(api, "salt/0a1b/jdev/sps/calendargetheatperiodx\x00"))
    assert not matcher.match('{"LL": {"control": "jdev/sys/enc/not-base64!", "Code": "200"}}')
    # Without a session key nothing is decrypted.
    assert not oms.reply_matcher(object(), "jdev/sps/calendargetheatperiod").match(
        _reply(api, "salt/0a1b/jdev/sps/calendargetheatperiod\x00"))


def test_the_plain_echo_still_is(api):
    matcher = oms.reply_matcher(api, "jdev/cfg/ntp")
    assert matcher.match('{"LL": {"control": "dev/cfg/ntp", "value": "pool.ntp.org", "Code": "200"}}')
    assert not matcher.match('{"LL": {"control": "dev/sps/ntp", "Code": "200"}}')


async def test_a_request_reads_the_encrypted_reply(api):
    seen = []

    async def bare_reply(command, matcher, timeout):
        body = _reply(api, f"salt/0a1b/{command}\x00", value="pool.ntp.org")
        seen.append(bool(matcher.match(body)))
        return body

    api._request_bare_reply = bare_reply
    assert await oms.async_request(api, "jdev/cfg/ntp") == "pool.ntp.org"
    assert seen == [True]


def test_the_wallbox_manager_poll_matches_its_encrypted_reply(api):
    import re

    uuid = "aa000000-0000-0000-ffff000000000001"
    matcher = oms.ReplyMatcher(
        api, re.compile(r"$^"), re.compile(r"(?:^|/)j?dev/sps/io/" + re.escape(uuid) + r"/getNodeValue(?:/|$)"))
    assert matcher.match(_reply(api, f"salt/0a1b/jdev/sps/io/{uuid}/getNodeValue/n1;n2\x00", value="{}"))
