"""The integration over a structure file with the block types the other test files miss.

``fixtures/LoxAPP3_spec_types.json`` holds one block of each control type that
is neither in the harness structure file nor in the two real-shape files: the
blocks the tests of those types build (``tests/controls/<type>/``), with fresh
uuids. Its snapshot (``snapshots/controls_spec_types.json``) is what the
integration makes of them; the control type pages (``site-docs/controls/``)
list those entities.

Regenerate the snapshot with ``LOXONE_UPDATE_BASELINE=1`` and review its diff.

It runs in the Home Assistant test harness (``pytest_homeassistant_custom_component``,
through ``real_entry``), so ``scripts/test-ha-latest`` leaves it out.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest
from homeassistant.helpers import entity_registry as er

from tests.test_controls_baseline import _collect
from tests.test_real_structure_shapes import EXPECTED_ERRORS, _types_by_uuid, real_entry  # noqa: F401 (fixture)

HERE = Path(__file__).parent
FIXTURE = HERE / "fixtures" / "LoxAPP3_spec_types.json"
SNAPSHOT = HERE / "snapshots" / "controls_spec_types.json"


@pytest.fixture
def loxapp3() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


async def test_setup_without_errors_and_every_type(hass, real_entry, loxapp3, caplog):  # noqa: F811
    errors = [r.getMessage() for r in caplog.records
              if r.name.startswith("custom_components.loxone") and r.levelno >= logging.ERROR
              and EXPECTED_ERRORS not in r.getMessage()]
    assert errors == []
    types = _types_by_uuid(loxapp3)
    covered = set()
    for entry in er.async_get(hass).entities.values():
        if entry.platform != "loxone":
            continue
        for uuid in sorted(types, key=len, reverse=True):
            if entry.unique_id == uuid or entry.unique_id.startswith((f"{uuid}-", f"{uuid}_")):
                covered.add(types[uuid])
                break
    assert {c["type"] for c in loxapp3["controls"].values()} - covered == set()


async def test_entities_match_the_snapshot(hass, real_entry, loxapp3):  # noqa: F811
    text = json.dumps(_collect(hass), indent=2, sort_keys=True, default=str) + "\n"
    if os.environ.get("LOXONE_UPDATE_BASELINE") == "1":
        SNAPSHOT.write_text(text, encoding="utf-8")
        return
    assert SNAPSHOT.exists(), "no snapshot yet: run with LOXONE_UPDATE_BASELINE=1"
    assert SNAPSHOT.read_text(encoding="utf-8") == text
