# Troubleshooting

## Setting up fails

- **Cannot connect**: check the address and port from Home Assistant's host (for example `http://<ip>:<port>/jdev/cfg/api` in a browser on the same network). A Miniserver behind Remote Connect is set up as `connect.loxonecloud.com/<serial>`.
- **Invalid authentication**: user name or password are wrong, or the user is not allowed to log in from the network. Too many wrong logins block the user for a while: wait, then try once more.
- **Two-step code**: the code is asked in an extra step; the clock of the device that makes it must be right.
- **Certificate**: a Miniserver with its own certificate on `https://` needs **Verify the Miniserver TLS certificate** off, or a certificate Home Assistant trusts. The repairs show when a Gen 2 Miniserver could use TLS.

## Entities are unavailable

All entities of a Miniserver are unavailable while there is no connection to it. The log shows `The Miniserver <name> is unavailable` when it is lost and `… is available again` when it is back. The integration reconnects by itself; a restart of the Miniserver (for example after saving in Loxone Config) takes about a minute.

If they stay unavailable:

- The Miniserver may have a new address: Home Assistant updates it when it finds the Miniserver on the network (DHCP), otherwise use **Reconfigure**.
- The user may be disabled in Loxone Config, or its password changed: Home Assistant asks to log in again (**Re-authenticate**).
- Look at **Settings → System → Repairs** for messages of the integration.

## A control is missing

- Check [Supported devices](supported-devices.md): a control type that is not supported does not appear.
- The control has to be visible for the Miniserver user (Loxone Config: user rights and "Use in user interface").
- Light circuits of a lighting controller are disabled by default, see [the option](setup.md#options).
- After a change in Loxone Config the integration reloads itself when the Miniserver connects again ([Changes in Loxone Config](setup.md#changes-in-loxone-config)).

## Values look wrong

- A sensor without a fitting device class can be given one, see [Sensors](sensors.md).
- About a minute after a Miniserver restart, its values are briefly `0`; the integration ignores those, see the developer notes.

## Reporting a problem

1. Turn on debug logging for `custom_components.loxone` and `pyloxone_api` (see [Log Configuration](setup.md#log-configuration)), reproduce the problem and turn it off again.
2. Download the diagnostics: **Settings → Devices & Services → PyLoxone → ⋮ → Download diagnostics**. Passwords, tokens, addresses, serial numbers, location and user names are removed from it.
3. Open an issue on [GitHub](https://github.com/JoDehli/PyLoxone/issues) with both files and what you did.
