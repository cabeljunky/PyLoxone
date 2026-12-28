# Developer guide

PyLoxone is a Home Assistant custom integration. The code lives in `custom_components/loxone/`; the connection to the Miniserver is handled by the separate [`pyloxone-api`](pyloxone-api.md) package, which is pinned in `requirements.txt`.

## Repository layout

| Path | Content |
|---|---|
| `custom_components/loxone/` | Only what Home Assistant looks for: `__init__.py` (entry setup and the integration-wide actions), `manifest.json`, `services.yaml`, `icons.json`, `quality_scale.yaml` (the state of each rule of the [quality scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/); `tests/test_contracts.py` checks that it names every rule), `translations/`, and one stub per platform (`light.py`, `cover.py`, …) and per integration module (`config_flow.py`, `diagnostics.py`, `repairs.py`, `system_health.py`) that re-exports its module in `platforms/` |
| `custom_components/loxone/platforms/` | The Home Assistant platforms, one module per platform (the setup from the control registry, the platform's actions and the entity classes several control types share), and the config flow, diagnostics, repairs and system health |
| `custom_components/loxone/core/` | The integration's own plumbing: `const.py`, `helpers.py`, `coordinator.py` (connection), `entry.py` (the coordinator of an entry, kept in `entry.runtime_data`; `LoxoneConfigEntry`), `entity.py` (the base entity `LoxoneEntity`), `router.py` (message delivery), `issues.py` (repairs issues), `unique_id_migration.py` |
| `custom_components/loxone/miniserver/` | The Miniserver (`__init__.py`) and what it offers besides the controls: its settings, the statistics import, the heating and cooling period, the operating mode schedule and its actions |
| `custom_components/loxone/controls/<type>/` | One package per control type of the structure file, named after it (`jalousie/`, `i_room_controller_v2/`, `audio_zone_v2/`, …): its registry entry (`__init__.py`), its entity classes (named after their platform: `cover.py`, `climate.py`, …) and its helpers. See [Adding a control type](adding-a-control-type.md) |
| `tests/` | Offline test suite; runs the integration inside the Home Assistant test harness against the structure files in `tests/fixtures/`, no Miniserver needed. The tests of one control type are in `tests/controls/<type>/`, named like its package; tests of the integration and of several types are in `tests/` |
| `blueprints/` | Home Assistant blueprints shipped with the integration |
| `config/` | Home Assistant configuration used by the dev container (git-ignored except `configuration.yaml`) |
| `scripts/` | Helper scripts, see below |
| `docs/` | Internal notes |
| `site-docs/` | Source of this documentation site |

## Getting started

The recommended setup is the [dev container](devcontainer.md). It contains Python 3.14, all dependencies and a Home Assistant instance that loads the integration from this repository.

## Scripts

| Script | Purpose |
|---|---|
| `scripts/setup` | Installs system packages and dependencies, links the integration into `config/`; runs automatically when the dev container is created |
| `scripts/test` | Runs the test suite in its own virtualenv `.venv-test` |
| `scripts/lint` | Formats the code with `ruff format` |
| `scripts/docs` | Live preview of this documentation |

## Running the tests

```bash
./scripts/test                                  # whole suite
./scripts/test -q                               # quiet
./scripts/test tests/controls/light_controller_v2/test_light_commands.py -x  # one file, stop at first failure
./scripts/test -q --cov=custom_components/loxone --cov-report=term-missing:skip-covered  # coverage
```

The quality scale rule `test-coverage` asks for more than 95 % coverage in every module; keep new code at that level.

The test virtualenv is created on first use. It is separate from `.venv` on purpose: the test requirements pin a specific Home Assistant version.

## Working on the documentation

```bash
./scripts/docs            # live preview on http://127.0.0.1:8000/PyLoxone/
./scripts/docs --build    # strict build, fails on broken links
```

Pages are Markdown files in `site-docs/`; the navigation is defined in `mkdocs.yml`. Pushes to `master` that touch the docs are published to GitHub Pages by the `Docs` workflow.

!!! note
    `site-docs/blueprints.md` is generated from `BLUEPRINTS.md` and `site-docs/developer/devcontainer.md` and `connection-flow.md` are copies of `docs/DEVCONTAINER.md` and `docs/CONNECTION_FLOW.md`. `implemented-control-types.md` is maintained by hand and condensed from `docs/IMPLEMENTED_CONTROL_TYPES_EN.md`. Update the originals and copy the changes over.

## Further reading

- [pyloxone-api](pyloxone-api.md): the library that talks to the Miniserver, versioning and local development
- [Loxone Structure File](https://www.loxone.com/wp-content/uploads/datasheets/StructureFile.pdf) (Loxone): format of `LoxAPP3.json` and the control types, the basis for the entity mapping
- [Implemented control types](implemented-control-types.md): current state per control type and the gaps that are still open
- [Adding a control type](adding-a-control-type.md): how a control type is described in `controls/` and how to test it
- [Connection flow](connection-flow.md): HTTP bootstrap → WebSocket → authentication → operation → reconnect
