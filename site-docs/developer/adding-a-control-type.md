# Adding a control type

Every control type has its own package `custom_components/loxone/controls/<type>/`, named after the structure file type in snake case (`Jalousie` → `jalousie/`, `IRoomControllerV2` → `i_room_controller_v2/`; types of one structure file section share a package, for example `Dimmer` and `EIBDimmer` in `dimmer/`). Its `__init__.py` exports `CONTROLS`, a tuple of `ControlDef`. The registry (`controls/__init__.py`) builds an immutable index from the packages listed in `MODULES`. Platform setup asks the index for the controls of its platform.

A package holds everything of its type:

| File | Content |
|---|---|
| `__init__.py` | `CONTROLS`: the factories and specs |
| `<platform>.py` | The entity classes, named after the Home Assistant platform (`cover.py`, `climate.py`, `sensor.py`, …) |
| other modules | Helpers of the type (`actions.py`, `entities.py` for classes of several platforms, …) |

The platform modules (`custom_components/loxone/platforms/<platform>.py`) only set up the platform and register its actions; generic entity classes that several types use stay there (`LoxoneSensor`, `LoxoneDigitalSensor`, `LoxoneNumber`, …). The tests of the type go to `tests/controls/<type>/`. Home Assistant itself loads a platform from `custom_components/loxone/<platform>.py`; those files are stubs that only re-export the setup of `platforms/<platform>.py` (`tests/test_contracts.py` checks it). A new platform needs both.

Every control type of the Loxone structure that the integration supports is registered here. The steps below describe how a new type is added.

## Steps

A control-type module can set `identity` on a `ControlDef`. Controls that return the same identity create their entities once, and a `None` skips the control. Use it when several structure entries share one device (IntercomV2 does this for duplicated entries).

The overlap guard (`tests/test_controls_overlap.py`) and the package scan only see `get_all(...)` calls. A lookup of the same type elsewhere is not caught, so check it in review.

1. **Describe the control.** In `controls/<type>/__init__.py` (a new package for a new type) add:

    ```python
    CONTROLS = (
        ControlDef(types=("MyControl",), platform=Platform.SENSOR, factory=_my_control),
    )
    ```

    One `ControlDef` covers one platform. A type that creates entities on two platforms needs two definitions.

2. **Write the factory.** It receives the control and a `SetupContext`, and returns a list of entities:

    ```python
    def _my_control(control: dict, ctx: SetupContext) -> list:
        from .sensor import MyControlSensor  # import inside the function, see below

        return [MyControlSensor(control)]
    ```

    - Import the entity classes inside the factory, from the package (`from .sensor import ...`) or from a platform module (`from ...platforms.sensor import LoxoneSensor`). The platform modules and the integration package import `controls` at their top, so a module-level import of an entity module is circular. `tests/test_relative_imports.py` checks that every import resolves, also the lazy ones.
    - `control` is a copy with room and category names resolved. Do not change `ctx.loxconfig`; it is shared by all platforms.
    - `ctx` carries `hass`, `config_entry`, `miniserver`, `loxconfig` and `async_add_entities`.
    - A lookup over the whole structure that every control of the type needs (for example all Intercom devices) goes through `ctx.cached(key, compute)`. It is computed once per platform setup instead of once per control.
    - No `try/except` needed: if the factory raises, `build_control_entities` logs the error and skips this control. The other controls of the platform are still created.

3. **Register the package.** Add it to the import block and to `MODULES` in `controls/__init__.py`, one line each, sorted.

    If the platform module (for example `platforms/climate.py`) does not call `build_control_entities` yet, add the call in its `async_setup_entry`, next to the other entities:

    ```python
    entities.extend(
        build_control_entities(
            Platform.CLIMATE,
            SetupContext(hass, config_entry, miniserver, loxconfig, async_add_entities),
        )
    )
    ```

    `tests/test_controls_wiring.py` fails until the call exists.

4. **Keep unique IDs stable.** The main entity uses `{uuidAction}`. Other entities of the control use `{uuidAction}-{key}`. Changing an ID orphans the entity in users' registries. The rules are in [Unique IDs](unique-ids.md).

5. **Remove the legacy loop.** If the type was handled by a `get_all(loxconfig, ...)` loop in a platform module, delete that loop in the same change. The overlap test (`tests/test_controls_overlap.py`) fails while both exist.

6. **Update the docs in the same change.** Add the type to:
    - `site-docs/developer/implemented-control-types.md` (the File column links the package's page),
    - `site-docs/supported-devices.md` (the type links its page).

    A test checks that every registered type appears in backticks in both files. The type's page in `site-docs/controls/<type>.md` is generated from the code, the snapshots and those two rows (`tests/control_pages.py`): write it with `LOXONE_UPDATE_BASELINE=1 ./scripts/test tests/test_control_pages.py`. `tests/test_control_pages.py` fails while a page is out of date.

7. **Check the fixture and the baseline.** `tests/test_controls_baseline.py` records every entity the test structure creates. If the structure has no example of your type, add a minimal control to `tests/fixtures/LoxAPP3_harness.json`. Regenerate the baseline with `LOXONE_UPDATE_BASELINE=1` and check that the diff only adds lines. A migration of an existing type must leave the baseline unchanged. `tests/test_ha_entity_values.py` then checks every entity of the baseline against Home Assistant: a device class only where the domain has them and only one Home Assistant knows (never the Loxone type), a unit that fits the device class, and a possible state class (for example `measurement` for a battery level, never `total_increasing`).

    A type that is in none of the test structure files gets a block in `tests/fixtures/LoxAPP3_spec_types.json` (`tests/test_spec_types_structure.py`, snapshot `controls_spec_types.json`), so its page lists its entities.

    `tests/test_real_structure_shapes.py` does the same over `tests/fixtures/LoxAPP3_real_shapes.json` and `LoxAPP3_real_shapes_2.json`: the controls of two real installations as their Miniservers send them, one of each type (in the second all audio zones and player groups, `--all AudioZoneV2,AudioPlayerGroup`), anonymised by `scripts/anonymise-structure` (uuids, serial numbers, addresses, names and output labels replaced). Prefer its shapes over invented ones; a real structure file is never checked in.

8. **Run the tests.** Use the project venv (`.venv-test`):

    ```bash
    .venv-test/bin/python -m pytest tests -q
    ```

    The duplicate-entity test fails if Home Assistant drops an entity because another one has the same unique ID.

## Blocks that are just states and commands

Many blocks only map states to values and commands to buttons, switches, numbers or selects. Describe them with specs instead of entity classes (`controls/spec.py`):

```python
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import UnitOfTime

from ..spec import BinarySpec, ButtonSpec, SensorSpec, spec_controls

CONTROLS = spec_controls(
    ("Hourcounter",),
    sensors=(
        SensorSpec(key="total", state="total", name="Total",
                   device_class=SensorDeviceClass.DURATION, unit=UnitOfTime.SECONDS),
    ),
    binary_sensors=(BinarySpec(key="overdue", state="overdue", name="Overdue"),),
    buttons=(ButtonSpec(key="reset", command="reset", name="Reset"),),
)
```

- A spec with a `state` creates its entity only when the control has that state. `when=lambda control: ...` adds a condition on the details.
- `key=""` makes the main entity (unique ID `{uuidAction}`), any other key makes `{uuidAction}-{key}`.
- The value helpers `number`, `flag`, `text`, `loxone_time` (seconds since 2009), `unix_time`, `json_value` and `mapped({...})` convert the raw values and return `None` for anything they cannot read.
- `extra={Platform.X: factory}` adds a hand-written factory for entities that do not fit a spec.
- Names: give the full name (control name + suffix, as the specs do). Every `LoxoneEntity` sets `has_entity_name`; its `name` drops the device's name in front (`None` for the device's main entity), so Home Assistant shows the same friendly name and makes the same entity ID. Code that needs the full name reads `self._attr_name` (tests: `entity.full_name`), not `self.name`.
- Translations: a name the code gives ("Online", "Position") is translated when `translations/en.json` has it under `entity.<platform>.<key>.name`; the entity then gets that `translation_key` by itself (`TRANSLATED_NAMES` in `core/entity.py`). A new name needs an entry in `en.json`, `de.json` and `nl.json` (`tests/test_entity_translations.py`). Names from the structure file are not translated, unless one equals a name of the code. A class outside `LoxoneEntity` gets the same behaviour from the `TranslatedName` mixin.
- Icons: the icon of an entity with a translation key is in `icons.json` (`entity.<platform>.<key>.default`, or `state` for icons per state); an `_attr_icon` in the code is then not used (`tests/test_entity_translations.py`). An entity without a translation key (a name from the structure file) keeps the icon of its code.

## Sub-controls

A type that also appears as a sub-control of other blocks (for example a `Tracker` below an `Alarm`, or the daytimer of a room controller) sets `subcontrols=True` on its definition (`spec_controls(..., subcontrols=True)`). The registry then also builds it for every sub-control of that type, whatever the parent's type. The factory gets the sub-control with:

- the parent's room and category when the sub-control has none,
- a `parent` entry (`uuidAction`, `name`, `type`).

`ControlEntity` gives such a sub-control its own device: model = the sub-control's own type, `via_device` = the parent's device, name = parent name + sub-control name. The entities carry `parent_uuid` and `parent_type` as attributes. The parent's own definition must not handle these sub-controls as well.
