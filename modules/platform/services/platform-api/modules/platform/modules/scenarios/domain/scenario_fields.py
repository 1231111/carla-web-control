"""Scenario §11 field derivation/migration (stage-6 extraction from app.main).

Pure helpers: no IO, no global state. app.main re-exports these names so
call sites and tests keep resolving the same objects.
"""
from __future__ import annotations

import re


# P16: scenario code derivation (§11 — code is unique within a project).
# Slug of the name; falls back to a short id-based code when the name
# yields nothing usable.
SCENARIO_STATUSES = ("draft", "active", "archived")


def _derive_scenario_code(name: str | None, scenario_id: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or f"sc-{str(scenario_id)[:8]}"


def _migrate_scenario_fields(sc: dict) -> bool:
    """P16: give a pre-P16 scenario its §11 fields (in place).

    projectId None (unassigned), code derived from the name, status
    active. Returns True when anything was added (caller re-persists).
    """
    changed = False
    if "projectId" not in sc:
        sc["projectId"] = None
        changed = True
    if not sc.get("code"):
        sc["code"] = _derive_scenario_code(sc.get("name"), sc.get("id", ""))
        changed = True
    if sc.get("status") not in SCENARIO_STATUSES:
        sc["status"] = "active"
        changed = True
    if "resourceIds" not in sc:
        sc["resourceIds"] = []
        changed = True
    return changed
