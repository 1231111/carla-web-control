"""Business-loop head/tail: requirements, defects, acceptance.

Pure logic only (no store, no HTTP): the platform wires persistence and
routes in main.py. Chain: requirement -> plan case -> task -> run ->
evaluation -> defect -> remediation -> retest -> acceptance sign-off.
"""
from __future__ import annotations

import copy
import uuid

REQUIREMENT_STATUSES = ("draft", "approved", "verified", "rejected")
DEFECT_SEVERITIES = ("critical", "major", "minor")
# Defect lifecycle: open -> fixing -> fixed -> retesting -> closed;
# retest failure returns to open; wontfix is terminal with a reason.
DEFECT_TRANSITIONS = {
    "open": {"fixing", "wontfix"},
    "fixing": {"fixed", "open", "wontfix"},
    "fixed": {"retesting", "open"},
    "retesting": {"closed", "open"},
    "closed": set(),
    "wontfix": set(),
}
OPEN_DEFECT_STATUSES = ("open", "fixing", "fixed", "retesting")


def normalize_plan_cases(cases):
    """Give every plan case a stable identity and preserve expectations.

    Returns (normalized_cases, issues). Existing caseId / expected /
    checkpoints / requirementIds are kept verbatim; missing caseId is
    minted once here so generation can freeze the same identity.
    """
    issues = []
    if cases is None:
        return [], issues
    if not isinstance(cases, list):
        return [], ["cases: must be an array"]
    seen = set()
    out = []
    for i, case in enumerate(cases):
        if not isinstance(case, dict):
            issues.append(f"cases[{i}]: must be an object")
            continue
        rec = copy.deepcopy(case)
        case_id = rec.get("caseId") or str(uuid.uuid4())
        if not isinstance(case_id, str) or not case_id.strip():
            issues.append(f"cases[{i}].caseId: must be a non-empty string")
            continue
        if case_id in seen:
            issues.append(f"cases[{i}].caseId: duplicate case identity {case_id}")
            continue
        seen.add(case_id)
        rec["caseId"] = case_id
        req_ids = rec.get("requirementIds") or []
        if not isinstance(req_ids, list) or not all(
                isinstance(r, str) and r for r in req_ids):
            issues.append(f"cases[{i}].requirementIds: must be an array of ids")
            continue
        rec["requirementIds"] = list(dict.fromkeys(req_ids))
        expected = rec.get("expected")
        if expected is not None and not isinstance(expected, dict):
            issues.append(f"cases[{i}].expected: must be an object")
            continue
        rec["expected"] = copy.deepcopy(expected) if expected else {}
        checkpoints = rec.get("checkpoints")
        if checkpoints is not None and not isinstance(checkpoints, list):
            issues.append(f"cases[{i}].checkpoints: must be an array")
            continue
        rec["checkpoints"] = copy.deepcopy(checkpoints) if checkpoints else []
        out.append(rec)
    return out, issues


def plan_case_identity(plan, case):
    """Frozen identity of one generated task's origin case."""
    return {
        "testPlanId": plan.get("id"),
        "planVersion": plan.get("version", 1),
        "caseId": case.get("caseId"),
        "caseName": case.get("name"),
        "requirementIds": list(case.get("requirementIds") or []),
        "expected": copy.deepcopy(case.get("expected") or {}),
        "checkpoints": copy.deepcopy(case.get("checkpoints") or []),
        "scenarioVersionId": case.get("scenarioVersionId"),
    }


def defect_transition(current, target, *, retest_verdict=None, reason=None):
    """Validate a defect status move; returns error text or None."""
    if target not in DEFECT_TRANSITIONS:
        return f"status: must be one of {', '.join(DEFECT_TRANSITIONS)}"
    if target == current:
        return None
    if target not in DEFECT_TRANSITIONS.get(current, set()):
        return f"缺陷状态不能从 {current} 直接变为 {target}"
    if target == "closed" and retest_verdict != "passed":
        return "缺陷关闭须有复测通过结论（retestVerdict=passed）"
    if target == "wontfix" and not (reason or "").strip():
        return "wontfix 须填写原因"
    return None


def acceptance_blockers(requirements, defects):
    """Gate for acceptance sign-off over one project's loop state."""
    blockers = []
    for req in requirements:
        if req.get("status") != "verified":
            blockers.append(
                f"需求未验证：{req.get('code') or req.get('id')}（{req.get('status')}）")
    for defect in defects:
        if defect.get("status") in OPEN_DEFECT_STATUSES:
            blockers.append(
                f"缺陷未关闭：{defect.get('title') or defect.get('id')}"
                f"（{defect.get('severity')}/{defect.get('status')}）")
    if not requirements:
        blockers.append("项目没有需求实体，不能验收")
    return blockers


def traceability(requirement, plans, tasks, defects):
    """Requirement -> cases -> tasks -> defects chain for one requirement."""
    rid = requirement.get("id")
    cases = []
    for plan in plans:
        for case in plan.get("cases") or []:
            if rid in (case.get("requirementIds") or []):
                cases.append({"testPlanId": plan.get("id"),
                              "planVersion": plan.get("version", 1),
                              "caseId": case.get("caseId"),
                              "caseName": case.get("name"),
                              "expected": copy.deepcopy(case.get("expected") or {}),
                              "checkpoints": copy.deepcopy(case.get("checkpoints") or [])})
    case_ids = {c["caseId"] for c in cases}
    linked_tasks = []
    for task in tasks:
        identity = task.get("planCase") or {}
        if identity.get("caseId") in case_ids or rid in (task.get("requirementIds") or []):
            linked_tasks.append({"id": task.get("id"), "name": task.get("name"),
                                 "status": task.get("status"),
                                 "caseId": identity.get("caseId"),
                                 "runIds": list(task.get("runIds") or [])})
    linked_defects = [{"id": d.get("id"), "title": d.get("title"),
                       "severity": d.get("severity"), "status": d.get("status"),
                       "taskId": d.get("taskId"), "runId": d.get("runId"),
                       "retestTaskId": d.get("retestTaskId"),
                       "retestVerdict": d.get("retestVerdict")}
                      for d in defects if rid in (d.get("requirementIds") or [])]
    return {"requirement": copy.deepcopy(requirement), "cases": cases,
            "tasks": linked_tasks, "defects": linked_defects}
