"""Read a field of a ``DeviceInfo``: a mapping up to Home Assistant 2026.10,
a dataclass since (where reading it as a mapping is deprecated and stops
working in 2027.12, and an unset field is ``Undefined``). An unset field
reads as ``None`` in both."""


def field(info, name):
    if isinstance(info, dict):
        return info.get(name)
    value = getattr(info, name, None)
    return None if type(value).__name__ in ("UndefinedType", "Undefined") or repr(value) == "Undefined" else value


def parent_of(info):
    """The parent device's identifier, as ``with_parent_device`` will link it.

    The device info itself carries no ``via_device`` any more (deprecated in
    Home Assistant 2026.12): the entity resolves the parent's registry id.
    """
    from custom_components.loxone.core.const import DOMAIN
    from custom_components.loxone.core.helpers import parent_devices

    uuid = next((value for domain, value in field(info, "identifiers") or () if domain == DOMAIN), None)
    parent = parent_devices.get(uuid)
    return (DOMAIN, parent) if parent else None
