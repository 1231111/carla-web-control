"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__project_counts(_runtime):
    def _project_counts(project_id: str) -> dict:
        return {'scenarioCount': sum((1 for s in _runtime.scenarios.values() if s.get('projectId') == project_id)), 'testPlanCount': sum((1 for p in _runtime.test_plans.values() if p.get('projectId') == project_id)), 'testTaskCount': sum((1 for t in _runtime.test_tasks.values() if t.get('projectId') == project_id))}
    return _project_counts


