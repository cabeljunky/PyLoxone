# Setup and configuration

Add the recorder exclusion before you use the integration, then choose a local or cloud connection.

## Recorder configuration (important)

!!! warning "Add this before you use the integration"
    A Loxone system generates a few thousand events per day. Without this exclusion, Home Assistant records all of them and the database can grow very quickly. Add it to your `configuration.yaml`.

```yaml
recorder:
  exclude:
    event_types:
      - loxone_event
```

Without it the recorder also logs `Event data for loxone_event exceed maximum size of 32768 bytes` after every connect: the first event holds the values of all states. The recorder leaves that event out; entities and automations still get it.

## Setup parameters

Asked when you add the integration (**Settings → Devices & Services → Add Integration → PyLoxone**):

| Field | Meaning |
| --- | --- |
| **Miniserver Ip** | Local IP address or host name of the Miniserver; `https://…` for TLS; `connect.loxonecloud.com/<serial>` for Loxone Remote Connect. A Miniserver found on the network is filled in for you. |
| **Port** | 8080 by default; usually 80 for a Miniserver on the local network, 443 for TLS. |
| **User** and **Password** | A Miniserver user. The password is only used for the first login; afterwards the integration keeps a token, see [Token storage](#token-storage). A user with only the rights Home Assistant needs is best. |
| **Verify the Miniserver TLS certificate** | On by default. Off only for a Miniserver with a certificate Home Assistant cannot check. |
| **Two-step code** | Only asked when the user has two-step verification, see [Two-step verification](#two-step-verification-totp). |

The other fields of the form are the options below; they can be changed later.

## Options

**Settings → Devices & Services → PyLoxone → Configure.** A change reloads the integration.

| Option | Default | Meaning |
| --- | --- | --- |
| **Generate scenes** | on | Makes a Home Assistant scene of every mood of a lighting controller. |
| **Delay for the scene generation** | 3 s | Waits this long after the start before the scenes are made. |
| **Enable LightControllerV2 subcontrols by default** | off | The light circuits of a lighting controller are made as entities, disabled unless this is on, see [LightControllerV2 Sub-Controls](#lightcontrollerv2-sub-controls). |
| **Show schedules and alarm clocks as calendars** | off | See [Schedules and alarm clocks as calendars](#schedules-and-alarm-clocks-as-calendars). |
| **Room controller: set temperature as** / **manual override length** | comfort adjustment / 4 h | See [Room controller: set temperature](#room-controller-set-temperature). |
| **Sensors: extra device class keywords** | empty | See [Own keywords](sensors.md#own-keywords). |
| **Audioserver** options | on / on / empty | See [Audioserver](#audioserver-pyloxone-audio). |

Address, port, user and password are changed with **Reconfigure** (see below) and not in the options.

## Config for the gen2 miniserver
If you have the gen2 miniserver you should connect via local access. It is more reliable and faster than a cloud connection.

### Config for cloud connection
Please use this only in case local access is not possible.

Example:
- Miniserver Ip: https://dns.loxonecloud.com/123456789ABC
- Port: 443

Change 123456789ABC to your miniserver Serial Number.

For Loxone Remote Connect use `connect.loxonecloud.com/123456789ABC` as the Miniserver Ip. If Loxone refuses to give out the address, the form shows the reason. An integration that is already set up stops connecting and shows Loxone's message as a repair issue. Connect over the local network or a VPN instead, then reload the integration.

### HTTPS hints
The integration shows a repair issue when:

- the Miniserver supports HTTPS but the integration connects over plain HTTP (the issue names the host to use for TLS),
- the TLS certificate of the Miniserver has expired.

## Discovery, a new address and reconfiguring

- **Discovery**: when a Miniserver gets an address from the DHCP server of your network, Home Assistant offers it under **Settings → Devices & services → Discovered**, with its address filled in. Loxone gives its devices MAC addresses that start with `50:4F:94`.
- **One entry per Miniserver**: the serial number of the Miniserver is the entry's unique ID. A second entry for the same Miniserver (also under another address) is refused. Entries made before this version get the serial number at their next start.
- **A new address**: when DHCP gives a configured Miniserver another address, the entry follows it and reloads, if the entry has a plain IP address as host (also as `https://192.0.2.10/`). A host name or a Remote Connect address stays as you entered it.
- **Reconfigure**: **Settings → Devices & services → PyLoxone → ⋮ → Reconfigure** changes the address, port, certificate check, user and password of the entry. The integration logs in with them first, and refuses an address that leads to another Miniserver (another serial number). The password is not stored; the new token is.

## Changes in Loxone Config

After you save a changed configuration to the Miniserver, it restarts and the integration connects again. When the configuration differs, the integration reloads itself: new controls appear in Home Assistant, renamed ones get their new name and the devices of deleted controls are removed. Nothing has to be reloaded by hand. While the Miniserver restarts its entities are unavailable; the log shows one line when the connection is lost and one when it is back.

## LightControllerV2 Sub-Controls

Each `LightControllerV2` in Loxone groups individual lighting outputs (dimmers, color pickers, switches) as sub-controls. These are registered in the Home Assistant entity registry but **disabled by default** to keep the UI clean.

To access individual light outputs:

1. Open **Settings → Devices & Services → Entities**
2. Filter by your LightControllerV2 device
3. Enable the sub-control entities you want to use (dimmer, color picker, etc.)

The integration option **"Generate sub-controls for LightControllerV2"** controls the default enabled state for newly created sub-control entities. When enabled, new sub-controls start as enabled; when disabled (the default), they start as disabled but remain visible in the entity registry for manual activation.

## Schedules and alarm clocks as calendars

The integration option **"Show schedules and alarm clocks as calendars"** (off by default) adds a calendar to every schedule and alarm clock, see [Schedule calendars](advanced.md#schedule-calendars). Every schedule gets its own calendar, so with many schedules the calendar view gets full; the option keeps them out unless you want them.

## Room controller: set temperature

These two integration options control what happens when a temperature is set on an `IRoomControllerV2` while it runs in an automatic mode, for example from the thermostat card or by voice ("Alexa, set the kitchen to 22 degrees").

- **Room controller: set temperature as**
    - **Comfort temperature adjustment** (default): adjusts the comfort temperature until the scheduled comfort period ends. This is the behaviour of earlier versions.
    - **Manual override (fixed setpoint)**: starts the Loxone manual override timer at the requested temperature, as the Loxone app does. The controller stays in its automatic mode and returns to the schedule when the timer ends. A new temperature while an override runs replaces it.
- **Room controller: manual override length in hours**: how long the manual override lasts. Default 4, minimum 0.5. The Miniserver needs an end time, so an override without one is not possible.
- While an override runs, the climate entity shows its end in the attribute `override_until` (local time, taken from the Miniserver's override timer). It is empty when no timer runs.

Manual operating modes and heat/cool ranges are not affected by these options. Voice assistants cannot pass a duration with the temperature, so voice commands always use the configured length.

### Temporary temperature for a chosen time

The service `loxone.set_temporary_temperature` holds an `IRoomControllerV2` at a fixed temperature for a duration you choose, for automations and scripts. It starts the same Loxone manual override timer (`override/3/{until}/{temp}`), whatever the option above is set to. When the time is up, the Miniserver itself returns the room controller to the mode its schedule asks for, so this also works if Home Assistant restarts in between. A new call while an override runs replaces it; the **Schedule** preset ends it early.

```yaml
action: loxone.set_temporary_temperature
target:
  entity_id: climate.kitchen
data:
  temperature: 23
  duration: "01:30:00"  # optional, default: the override length option above
```

The room controller must be in an automatic operating mode; in a manual mode or when it is off there is no schedule to return to, and the call fails. The duration must be between one minute and 24 hours.

## Audioserver (PyLoxone-Audio)

Every `AudioZoneV2` is a full media player built on [PyLoxone-Audio](https://github.com/davehocking/PyLoxone-Audio) (0.1.1, installed with the integration). The integration finds the Audioservers in the structure file (`mediaServer`, also the Miniserver Compact and Loxone's wireless speakers) and connects each zone to its own one (`details.server`; a zone without a known server uses the only Audioserver, if there is just one). Nothing has to be entered. A zone shows the track title, artist, album, cover art, position, shuffle and repeat from the Audioserver; play and pause go to the Audioserver; and the zone has announcements of a media file or URL (`media_player.play_media` with `announce: true`), radio and catalogue browsing and search, the last sources as **Source**, seek, shuffle and repeat. Next/previous are hidden while a radio stream plays. It logs in with the Miniserver user's token. A request whose outcome is not confirmed is not retried and does not fall back to the Miniserver.

The integration options can change this:

- **"Audioserver: use it for the Audio zones"** (on by default): off, no Audioserver is contacted and the zones work through the Miniserver only.
- **"Audioserver: play, browse, announcements and source"** (on by default): off, the zones only show what plays; play and pause go to the Miniserver.
- **"Audioserver address"** (optional; a bare host name or IP address, no port, URL or credentials; port 7091 is used): used instead of the address in the structure file, for every zone. For an Audioserver the Miniserver lists with an address Home Assistant cannot reach, or one that is not in the structure file.

An Audioserver listed on another port than 7091 is skipped (logged as a warning): PyLoxone-Audio always uses 7091.

Favourites and texts to speak (`favorite`, `tts`) always go through the Miniserver.

With playback, each zone also has the switch **Loudness** in its configuration section (Audioserver 18.1 or newer; unavailable on an older one). The zone's volume settings (default, maximum, alarm, bell, buzzer and TTS volume) are numbers in the same section and go through the Miniserver, also without an Audioserver.

The Audioserver connection is not encrypted (`ws://`, port 7091 on the local network; the Audioserver has no TLS port) and its API is not published by Loxone, see [Audioserver connection](advanced.md#audioserver-connection).

The hidden diagnostic switch **Audio diagnostics** (off by default) records Audioserver commands and feedback on the Home Assistant host for 24 hours, without audio, titles or announcement texts. While it is on, the entry's diagnostics download contains this record next to the structure file.

## Mood scenes

With the integration option **"Generate scenes"** turned on, the integration creates a scene for every mood of every `LightControllerV2`, named `<controller>-<mood>` (for example `Kitchen-Evening`). Activating the scene switches the controller to that mood. The scenes are created after a short delay, set by **"Delay for the scene generation if enabled"**, so that the light entities exist first.

The option is set per Miniserver: each integration entry creates scenes only for the light controllers of its own Miniserver. Controllers with the same name on different Miniservers get separate scenes with the same name, so rename them if you expose them to a voice assistant.

## Groups (Gen 1 Miniserver)

For a Gen 1 Miniserver the integration makes [groups](https://www.home-assistant.io/integrations/group/) of its entities, sorted by kind: `group.loxone_analog`, `group.loxone_digital`, `group.loxone_switches`, `group.loxone_buttons`, `group.loxone_covers`, `group.loxone_lights` (light controllers), `group.loxone_dimmers`, `group.loxone_climates`, `group.loxone_ventilations`, `group.loxone_accontrollers`, `group.loxone_numbers` and `group.loxone_texts`, and `group.loxone_group` with the main groups. They are made once Home Assistant has started, or right after the setup or a reload when it runs already. A Gen 2 Miniserver gets no groups.

## Miniserver firmware update

The Miniserver's device has a **Firmware** update entity. It is **disabled by default**, because it contacts Loxone's update server. To turn it on:

1. Open **Settings → Devices & services → PyLoxone** and click your Miniserver device.
2. Open the disabled **Firmware** entity. If it is not listed, show disabled entities first.
3. Click the gear icon, switch **Enabled** on, and click **Update**.

After a few seconds the entity appears. Once enabled, it shows the installed firmware and the latest release Loxone has published.

If the available version is newer than the installed one, the update is listed under **Settings → System → Updates**, next to updates from other integrations.  Open it to see the installed and the latest version and a **Release notes** link to Loxone's changelog. There is no  "Update" button, because updates have to be installed with Loxone Config or the Loxone app.

The latest version is read from Loxone's public update check (`https://update.loxone.com/updatecheck.xml`) every 6 hours, and only while the entity is enabled. The check lists a release for each kind of Miniserver. Loxone does not document which entry belongs to which hardware, so the entity assumes they are for Gen 1, Gen 2 and Compact and uses the one for your Miniserver's type; if the type is not known, it uses the lowest of them. The request carries no serial number or any other information about your Miniserver. As long as the entity stays disabled, Home Assistant never contacts Loxone; disabling it again stops the check.

## Log Configuration
Use the following settings if you paste a log into a issue:

```yaml
logger:
  default: warning
  logs:
    homeassistant: warning
    homeassistant.helpers: warning
    custom_components.loxone: debug
    pyloxone_api.connection: debug
```

The Loxone communication lives in the [pyloxone-api](https://github.com/JoDehli/pyloxone-api) package, which is a separate package (logger name `pyloxone_api`, not `custom_components.loxone`). Use `pyloxone_api.connection: debug` to see the login steps (`authwithtoken`, `gettoken`, ...).

## Token storage

After a successful login the integration saves the Loxone token in its config entry (`.storage/core.config_entries` in your Home Assistant config folder). The token is bound to the host, port and user of the entry. It is used for later starts so that no password login is needed. A token for a different host, port or user is ignored.

- The password is only needed for the first login. Once the token is stored, the password is removed from the config entry. On update from an older version, the password is removed only if the stored token is one the integration can use (it has the binding written by this version). Tokens from older versions are ignored, so the password is kept until the first login succeeds.
- A user with two-step verification (TOTP) needs a one-time code for the first login: see [Two-step verification](#two-step-verification-totp).
- Without a token, the integration asks for the password again (reauth). This happens after the token was rejected, or after a host, port or user change.
- The token lifetime is set by the Miniserver; the integration does not store an expiry of its own. After a long downtime the token may have expired, and then the reauth prompt appears.
- The password is kept in the config entry only until the first successful login. The `password` line in `configuration.yaml` (YAML import) is not affected by this and is still plain text.
- A token reset keeps the host/port/user binding, the pinned public key and the client id. The integration stays the same client ("Home Assistant") in the Miniserver's token list.
- If the Miniserver later presents a different public key (for example after it was replaced or reset), the integration stops connecting and shows a repair issue under **Settings > System > Repairs**. Confirm it only if you know why the key changed: the integration then forgets the old key, reloads and pins the new one. Token, binding and client id stay.
- Treat the `.storage` folder as sensitive: the stored token logs in as your Loxone user.
- Downgrading is not supported: once an entry has been migrated to version 5 by this version, older releases (0.10.2 and before) refuse it with `migration_error`. Take a Home Assistant backup before you update if you may need to go back.
- Removing the integration tries to invalidate the token on the Miniserver. This only works while the connection is still open; otherwise the token expires on its own.

## Two-step verification (TOTP)

Loxone Config 17.3 can protect a Miniserver user with a one-time code from an authenticator app. The integration supports this for **TOTP** only (firmware 17.3.11.18 or later). E-mail codes and passkeys are not supported.

1. Add the integration as usual, with that user's name and password.
2. In the next step, enter the current 6-digit code from the authenticator app in **Two-step code**. Enter the code just before you submit it: it is only valid for about 30 seconds.
3. The integration logs in with the code and saves the token. The password and the code are not kept.

If Home Assistant needs a new code later, it shows **Re-authenticate Loxone**: enter the user and password, then the code.

After that first login the integration reconnects and renews the token without a code. The token lasts about 90 days and is renewed while Home Assistant runs. You only enter a code again if the token is lost or the Miniserver revokes it (for example if you delete the token in Loxone Config).

If the form says the code is wrong, check that the clocks of the Miniserver and the phone are right. After several wrong codes the Miniserver blocks the user for a while.

## Removing the integration

1. **Settings → Devices & Services → PyLoxone**, open the menu (⋮) of the Miniserver and choose **Delete**.
2. Home Assistant removes its devices and entities. While the connection is open, the integration also invalidates its token on the Miniserver; otherwise the token expires on its own.
3. Installed with HACS: in HACS, open PyLoxone and choose **Remove**; manually: delete the folder `custom_components/loxone`. Restart Home Assistant.

The Miniserver user is not changed; delete it in Loxone Config if you made it only for Home Assistant. A single device can be deleted on its device page once its control is no longer in the Loxone configuration.
