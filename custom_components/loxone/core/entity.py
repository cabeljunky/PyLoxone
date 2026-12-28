"""The base entity of every Loxone entity, and the connection state signal.

``LoxoneEntity`` takes the fields of a structure file control as keyword
arguments, subscribes to the entry's message router (or the bus), and is
unavailable while the connection to the Miniserver is down.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from functools import cached_property

from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import (
    DOMAIN,
    EVENT,
    cfmt,
    normalize_lox_format,
)
from .entry import entry_coordinator
from .helpers import device_info_fields, with_parent_device
from .router import MessageRouter

_LOGGER = logging.getLogger(__name__)


def _translated_names() -> dict[str, dict[str, str]]:
    """platform -> English entity name -> translation key, from translations/en.json.

    Read once at import (Home Assistant imports the integration outside the
    event loop).
    """
    path = Path(__file__).parents[1] / "translations" / "en.json"
    entity = json.loads(path.read_text(encoding="utf-8")).get("entity", {})
    return {
        platform: {value["name"]: key for key, value in keys.items() if isinstance(value, dict) and "name" in value}
        for platform, keys in entity.items()
    }


def _translated_icons() -> dict[str, set[str]]:
    """platform -> translation keys with an icon in icons.json."""
    path = Path(__file__).parents[1] / "icons.json"
    entity = json.loads(path.read_text(encoding="utf-8")).get("entity", {})
    return {platform: set(keys) for platform, keys in entity.items()}


# Icons of translated entities come from icons.json (rule icon-translations).
TRANSLATED_ICONS = _translated_icons()

# Entity names from the code ("Online", "Position") are translated (rule
# entity-translations): an entity whose name on its device is one of these
# gets that translation key. Names from the structure file are not in it.
TRANSLATED_NAMES = _translated_names()


def name_on_device(name: str, device_name: str | None) -> str | None:
    """``name`` without the device's name in front.

    None when the entity has the device's name (its main entity); the
    remainder when the name starts with it ("Wallbox Charging" on the device
    "Wallbox" is "Charging"); else the name unchanged.
    """
    if not device_name or not isinstance(name, str):
        return name
    if name.strip() == device_name.strip():
        return None
    if name.startswith(device_name + " "):
        rest = name[len(device_name):].strip()
        if rest.startswith("- "):
            rest = rest[2:].strip()
        return rest or None
    return name


class TranslatedName:
    """Name, translation key and icon of an entity of the integration.

    Named relative to the device (rule has-entity-name); a name of the code
    is translated (entity-translations) and its icon is in icons.json
    (icon-translations). Mixed in before the Home Assistant entity class.
    """

    # Named relative to the device (rule has-entity-name): Home Assistant shows
    # "<device> <name>", so the device's name is not repeated in the name.
    # A class that sets ``_attr_has_entity_name`` itself names its entities
    # relative to the device already and sets ``_relative_name = False``.
    _attr_has_entity_name = True
    _relative_name = True

    def _name_on_device(self) -> str | None:
        name = self._attr_name
        if not self._relative_name:
            return name
        return name_on_device(name, device_info_fields(self.device_info).get("name"))

    @property
    def translation_key(self) -> str | None:
        """The class's translation key, or the one of the entity's name on its device."""
        explicit = getattr(self, "_attr_translation_key", None)
        if explicit is not None:
            return explicit
        platform = getattr(self, "platform", None)
        if platform is None or not hasattr(self, "_attr_name"):
            return None
        return TRANSLATED_NAMES.get(platform.domain, {}).get(self._name_on_device())

    def _translated(self, translations: dict[str, str]) -> str | None:
        key = self._name_translation_key if self.translation_key is not None else None
        return translations.get(key) if key else None

    @property
    def name(self):
        """The name on the device: None for the device's main entity.

        Translated when it is a name of the code. Not cached: the name is
        read before the device info is set.
        """
        platform_data = getattr(self, "platform_data", None)
        if platform_data and (translated := self._translated(platform_data.platform_translations)):
            return translated
        return self._name_on_device()

    @property
    def icon(self) -> str | None:
        """None when icons.json has the icon of the entity's translation key."""
        platform = getattr(self, "platform", None)
        key = self.translation_key
        if key and platform is not None and key in TRANSLATED_ICONS.get(platform.domain, ()):
            return None
        return getattr(self, "_attr_icon", None)

    @property
    def suggested_object_id(self) -> str | None:
        """A new entity ID comes from the name in the language Home Assistant uses for entity IDs."""
        platform_data = getattr(self, "platform_data", None)
        if platform_data and (translated := self._translated(platform_data.object_id_platform_translations)):
            return translated
        return self._name_on_device()

    @name.setter
    def name(self, value):
        self._attr_name = value

    @property
    def full_name(self) -> str | None:
        """The name with the device's name, as Home Assistant shows it."""
        return getattr(self, "_attr_name", None)


class LoxoneEntity(TranslatedName, Entity):
    """
    @DynamicAttrs
    """

    def __init__(self, **kwargs):
        for key in kwargs:
            if not hasattr(self, key):
                if key == "name":
                    self._attr_name = kwargs[key]
                else:
                    setattr(self, key, kwargs[key])
            else:
                # A control attribute that cannot be set is skipped, never
                # fatal: one odd control in the structure file must not
                # take down the entity setup (this used to sys.exit the
                # whole Home Assistant process). ``kwargs`` instead of
                # ``self.name``: the name may not be set yet.
                try:
                    setattr(self, key, kwargs[key])
                except AttributeError:
                    _LOGGER.error(
                        "Could not set %s for %s", key, kwargs.get("name")
                    )
                except Exception:
                    _LOGGER.exception(
                        "Could not set %s for %s", key, kwargs.get("name")
                    )

        self.listener = None

        # Initialize base extra state attributes with common Loxone fields
        self._attr_extra_state_attributes = {
            "uuid": kwargs.get("uuidAction", ""),
            "platform": "loxone",
        }

        # Add optional common attributes from Loxone JSON if they exist
        if "room" in kwargs and kwargs["room"]:
            self._attr_extra_state_attributes["room"] = kwargs["room"]
        if "cat" in kwargs and kwargs["cat"]:
            self._attr_extra_state_attributes["category"] = kwargs["cat"]

    async def async_added_to_hass(self):
        """Subscribe to device events."""
        # ``async_on_remove`` unsubscribes when the entity is removed
        # (unload / reload); otherwise every reload would leave one
        # stale ``event_handler`` per entity on the bus.
        router = self._message_router()
        subscribed = (
            router.uuids_for(getattr(self, "uuidAction", None))
            if router is not None and self._message_routing
            else None
        )
        if subscribed is not None:
            # Routed: never also on the bus, or every message arrives twice.
            self.async_on_remove(router.subscribe(self, subscribed))
        else:
            self.listener = self.hass.bus.async_listen(EVENT, self.event_handler)
            self.async_on_remove(self.listener)
        # Rewrite the state when the connection goes up or down, so
        # ``available`` follows it without waiting for the next value.
        registry_entry = getattr(self, "registry_entry", None)
        if registry_entry is not None and registry_entry.config_entry_id:
            self.async_on_remove(
                async_dispatcher_connect(
                    self.hass,
                    connection_state_signal(registry_entry.config_entry_id),
                    self.async_write_ha_state,
                )
            )

    async def async_will_remove_from_hass(self):
        """Disconnect callbacks."""
        self.listener = None

    async def event_handler(self, e):
        pass

    # False: the entity listens to ``loxone_event`` itself, because its handler
    # reads keys the structure file does not list for its control.
    _message_routing = True

    def _message_router(self) -> MessageRouter | None:
        """Return the router of this entity's config entry, or ``None``.

        ``None`` when the entity has no registry entry yet or the entry has
        no coordinator (tests); the entity then stays on the bus.
        """
        try:
            coordinator = entry_coordinator(self.hass, self.registry_entry.config_entry_id)
        except AttributeError:
            return None
        return getattr(coordinator, "router", None)

    def _connection_available(self) -> bool:
        """Return False while the Loxone connection is down.

        Reads the flag the ``run()`` supervisor maintains on the
        coordinator (see ``_on_connection_state`` in ``__init__.py``).
        Returns True when the coordinator cannot be determined (entity
        not yet added, no registry entry) so availability is never
        blocked by a lookup failure.
        """
        try:
            coordinator = entry_coordinator(self.hass, self.registry_entry.config_entry_id)
        except AttributeError:
            # Not added to hass yet (or no registry entry available).
            return True
        if coordinator is None:
            return True
        return coordinator.connection_available

    @property
    def available(self) -> bool:
        """Return True if the entity is available and the connection is up."""
        return self._attr_available and self._connection_available()

    @staticmethod
    def _get_format(lox_format):
        lox_format = normalize_lox_format(lox_format)
        search = re.search(cfmt, lox_format, flags=re.X)
        if search:
            return search.group(0).strip()
        return None

    @property
    def device_info(self):
        """The device; below its parent device (``via_device_id``) once added."""
        info = self._attr_device_info
        platform = getattr(self, "platform", None)
        entry = getattr(platform, "config_entry", None) if platform is not None else None
        if info is None or entry is None:
            return info
        return with_parent_device(self.hass, entry.entry_id, info)

    @device_info.setter
    def device_info(self, info) -> None:
        # Controls pass ``device_info=`` to ``__init__`` (the meters).
        self._attr_device_info = info

    @cached_property
    def unique_id(self) -> str:
        """Return a unique ID."""
        return self.uuidAction

def connection_state_signal(entry_id: str) -> str:
    """Dispatcher signal sent when the entry's connection goes up or down."""
    return f"{DOMAIN}_connection_state_{entry_id}"
