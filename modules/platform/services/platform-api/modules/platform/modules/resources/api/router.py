"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/resources/monitoring')
    async def resources_monitoring():
        connected, _, reason = await _runtime._engine_view()
        derived = [_runtime._task_derived_status(t) for t in _runtime.test_tasks.values()]
        return _runtime.ok({'node': _runtime._node_info(), 'engine': {'adapter': 'carla-gateway', 'status': _runtime.manager.status, 'connected': connected, 'reason': reason, 'runState': _runtime.manager.run_record['state'] if _runtime.manager.run_record else None}, 'queue': {'submittedTestTasks': sum((1 for s in derived if s == 'submitted')), 'runningTestTasks': sum((1 for s in derived if s in ('running', 'paused'))), 'totalTestTasks': len(_runtime.test_tasks), 'legacyTasks': 0}, 'gpu': _runtime._gpu_info()})
    _runtime.resources_monitoring = resources_monitoring
    return router
