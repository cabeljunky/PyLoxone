"""Source and metadata consistency checks (no Home Assistant runtime).

Each test pins one thing that is easy to break by editing a single file:
platform modules vs the platform list, manifest requirements vs imports,
translation parity, services vs translations, the version string.  A test
marked ``xfail(strict=True)`` documents a mismatch that exists today; once it
is fixed the test starts passing and the marker must be removed.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "loxone"
TRANSLATIONS = INTEGRATION / "translations"

NOT_PLATFORMS = {
    "__init__",
    "config_flow",
    "diagnostics",
    "repairs",
    "system_health",
}
# The integration modules Home Assistant loads by name, and what it reads from them.
INTEGRATION_MODULES = {
    "config_flow": ("LoxoneFlowHandler",),
    "diagnostics": ("async_get_config_entry_diagnostics",),
    "repairs": ("async_create_fix_flow",),
    "system_health": ("async_register",),
}
# The only files in the integration's root: what Home Assistant looks for there.
ROOT_DATA = {"manifest.json", "services.yaml", "icons.json", "quality_scale.yaml"}
ROOT_DIRS = {"controls", "core", "miniserver", "platforms", "translations"}


def _platform_modules() -> set[str]:
    """Module names in ``platforms/`` that define ``async_setup_entry``."""
    found = set()
    for path in (INTEGRATION / "platforms").glob("*.py"):
        if path.stem in NOT_PLATFORMS:
            continue
        tree = ast.parse(path.read_text())
        if any(isinstance(node, ast.AsyncFunctionDef) and node.name == "async_setup_entry" for node in tree.body):
            found.add(path.stem)
    return found


def _manifest() -> dict:
    return json.loads((INTEGRATION / "manifest.json").read_text())


def _translation(lang: str) -> dict:
    return json.loads((TRANSLATIONS / f"{lang}.json").read_text())


def _missing_keys(reference: dict, other: dict, path: str = "") -> list[str]:
    missing = []
    for key, value in reference.items():
        here = f"{path}.{key}" if path else key
        if key not in other:
            missing.append(here)
        elif isinstance(value, dict) and isinstance(other[key], dict):
            missing.extend(_missing_keys(value, other[key], here))
    return missing


def test_platform_modules_match_loxone_platforms():
    from custom_components.loxone.core.const import LOXONE_PLATFORMS

    listed = {platform.value for platform in LOXONE_PLATFORMS}
    assert _platform_modules() == listed


def test_every_manifest_requirement_is_imported():
    """A requirement nobody imports is dead weight on every install."""
    import_names = {"pycryptodome": "Crypto", "pyloxone-api": "pyloxone_api", "PyLoxone-Audio": "pyloxone_audio"}
    source = "\n".join(path.read_text() for path in INTEGRATION.rglob("*.py"))
    for requirement in _manifest()["requirements"]:
        name = re.split(r"[<>=!~\[]", requirement, maxsplit=1)[0].strip()
        module = import_names.get(name, name)
        assert re.search(rf"^\s*(import|from)\s+{re.escape(module)}\b", source, re.MULTILINE), (
            f"manifest requires {requirement!r} but nothing imports {module!r}"
        )


def test_manifest_keys_are_sorted():
    """hassfest: domain, name, then the other keys in alphabetical order."""
    keys = list(_manifest())
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])


def test_manifest_does_not_list_home_assistant_requirements():
    """hassfest: a package Home Assistant itself requires must not be in the manifest."""
    from importlib.metadata import requires

    def name(requirement):
        return re.split(r"[<>=!~\[; ]", requirement, maxsplit=1)[0].strip().lower().replace("_", "-")

    core = {name(r) for r in requires("homeassistant") or [] if "extra ==" not in r}
    listed = {name(r) for r in _manifest()["requirements"]}
    assert not listed & core, f"listed by Home Assistant already: {sorted(listed & core)}"


def test_manifest_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", _manifest()["version"])


@pytest.mark.xfail(strict=True, reason="de.json lacks services.sync_areas")
def test_de_translations_cover_en():
    assert _missing_keys(_translation("en"), _translation("de")) == []


def test_nl_translations_match_en():
    """The Dutch translation has every English key, and no key English lacks."""
    en, nl = _translation("en"), _translation("nl")
    assert _missing_keys(en, nl) == []
    assert _missing_keys(nl, en) == []


def _strings(node: dict, path: str = ""):
    for key, value in node.items():
        here = f"{path}.{key}" if path else key
        if isinstance(value, dict):
            yield from _strings(value, here)
        elif isinstance(value, str):
            yield here, value


def test_nl_translations_keep_the_placeholders():
    """``{title}`` and the like must survive the translation."""
    nl = dict(_strings(_translation("nl")))
    placeholder = re.compile(r"\{[a-z_]+\}")
    wrong = [path for path, text in _strings(_translation("en"))
             if sorted(placeholder.findall(text)) != sorted(placeholder.findall(nl.get(path, "")))]
    assert wrong == []


def test_services_yaml_keys_have_en_translations():
    keys = [
        match.group(1)
        for line in (INTEGRATION / "services.yaml").read_text().splitlines()
        if (match := re.match(r"^([A-Za-z_]\w*):", line))
    ]
    assert keys, "services.yaml parsed to zero services"
    assert set(keys) <= set(_translation("en")["services"]), (
        f"services without an en.json entry: {set(keys) - set(_translation('en')['services'])}"
    )


@pytest.mark.parametrize("module", sorted(_platform_modules()))
def test_platform_module_imports(module, enable_custom_integrations, hass):
    """Every platform module imports cleanly (a SyntaxError or a bad import
    would otherwise only surface when Home Assistant loads that platform)."""
    import importlib

    importlib.import_module(f"custom_components.loxone.{module}")


# What Home Assistant reads from a platform module.
HA_PLATFORM_NAMES = ("async_setup_entry", "async_setup_platform", "async_unload_entry", "PARALLEL_UPDATES",
                     "PLATFORM_SCHEMA", "SCAN_INTERVAL")


@pytest.mark.parametrize("module", sorted(_platform_modules()))
def test_root_platform_file_re_exports_its_platform_module(module, enable_custom_integrations, hass):
    """Home Assistant loads ``custom_components/loxone/<platform>.py``: it must hand
    on everything Home Assistant reads from ``platforms/<platform>.py``, and no more."""
    import importlib

    root = importlib.import_module(f"custom_components.loxone.{module}")
    platform = importlib.import_module(f"custom_components.loxone.platforms.{module}")
    for name in HA_PLATFORM_NAMES:
        assert getattr(root, name, None) is getattr(platform, name, None), f"{module}.py: {name}"
    tree = ast.parse((INTEGRATION / f"{module}.py").read_text())
    assert all(isinstance(node, (ast.Expr, ast.ImportFrom)) for node in tree.body), f"{module}.py is no stub"


@pytest.mark.parametrize("module", sorted(INTEGRATION_MODULES))
def test_root_integration_module_re_exports_its_module(module, enable_custom_integrations, hass):
    import importlib

    root = importlib.import_module(f"custom_components.loxone.{module}")
    real = importlib.import_module(f"custom_components.loxone.platforms.{module}")
    for name in INTEGRATION_MODULES[module]:
        assert getattr(root, name) is getattr(real, name), f"{module}.py: {name}"
    tree = ast.parse((INTEGRATION / f"{module}.py").read_text())
    assert all(isinstance(node, (ast.Expr, ast.ImportFrom)) for node in tree.body), f"{module}.py is no stub"


def test_the_root_holds_only_what_home_assistant_looks_for():
    """__init__.py, the stubs of the platforms and integration modules, the data files
    and the packages; the code lives in the packages."""
    stubs = {f"{name}.py" for name in _platform_modules() | set(INTEGRATION_MODULES)}
    files = {p.name for p in INTEGRATION.iterdir() if p.is_file()}
    dirs = {p.name for p in INTEGRATION.iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert files == {"__init__.py"} | stubs | ROOT_DATA
    assert dirs == ROOT_DIRS


@pytest.mark.parametrize("module", sorted(_platform_modules()))
def test_platform_sets_parallel_updates(module):
    """Rule parallel-updates: every platform says how many updates run at once."""
    tree = ast.parse((INTEGRATION / "platforms" / f"{module}.py").read_text())
    assert any(isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "PARALLEL_UPDATES" for t in node.targets)
               for node in tree.body), f"platforms/{module}.py sets no PARALLEL_UPDATES"



def _raised_errors():
    """(path, line, key, placeholders) of every HomeAssistantError / ServiceValidationError raised."""
    found = []
    for path in sorted(INTEGRATION.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
                continue
            func = node.exc.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name not in {"HomeAssistantError", "ServiceValidationError"}:
                continue
            kwargs = {k.arg: k.value for k in node.exc.keywords if k.arg}
            key = kwargs.get("translation_key")
            placeholders = kwargs.get("translation_placeholders")
            found.append((
                f"{path.relative_to(INTEGRATION)}:{node.lineno}",
                key.value if isinstance(key, ast.Constant) else None,
                sorted(k.value for k in placeholders.keys) if isinstance(placeholders, ast.Dict) else [],
            ))
    return found


def test_every_raised_error_is_translated():
    """Rule exception-translations: the frontend shows the error in the user's language."""
    messages = _translation("en")["exceptions"]
    problems = []
    for where, key, placeholders in _raised_errors():
        if key is None:
            problems.append(f"{where}: no translation_key")
        elif key not in messages:
            problems.append(f"{where}: {key} not in en.json exceptions")
        elif sorted(re.findall(r"\{(\w+)\}", messages[key]["message"])) != placeholders:
            problems.append(f"{where}: placeholders of {key} differ from en.json")
    assert problems == []


QUALITY_SCALE_RULES = {
    "bronze": {"action-setup", "appropriate-polling", "brands", "common-modules", "config-flow",
               "config-flow-test-coverage", "dependency-transparency", "docs-actions",
               "docs-high-level-description", "docs-installation-instructions", "docs-removal-instructions",
               "entity-event-setup", "entity-unique-id", "has-entity-name", "runtime-data",
               "test-before-configure", "test-before-setup", "unique-config-entry"},
    "silver": {"action-exceptions", "config-entry-unloading", "docs-configuration-parameters",
               "docs-installation-parameters", "entity-unavailable", "integration-owner",
               "log-when-unavailable", "parallel-updates", "reauthentication-flow", "test-coverage"},
    "gold": {"devices", "diagnostics", "discovery", "discovery-update-info", "docs-data-update",
             "docs-examples", "docs-known-limitations", "docs-supported-devices", "docs-supported-functions",
             "docs-troubleshooting", "docs-use-cases", "dynamic-devices", "entity-category",
             "entity-device-class", "entity-disabled-by-default", "entity-translations",
             "exception-translations", "icon-translations", "reconfiguration-flow", "repair-issues",
             "stale-devices"},
    "platinum": {"async-dependency", "inject-websession", "strict-typing"},
}


def test_quality_scale_lists_every_rule():
    """quality_scale.yaml names every rule once, with done, todo or exempt (exempt with a reason)."""
    import yaml

    rules = yaml.safe_load((INTEGRATION / "quality_scale.yaml").read_text())["rules"]
    assert set(rules) == set().union(*QUALITY_SCALE_RULES.values())
    for name, value in rules.items():
        status = value if isinstance(value, str) else value["status"]
        assert status in {"done", "todo", "exempt"}, name
        if status == "exempt":
            assert value.get("comment"), name
