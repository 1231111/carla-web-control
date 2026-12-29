"""Management platform API assembled from its internal business modules."""
from fastapi import APIRouter


def build_router(runtime):
    router = APIRouter()
    from ..modules.scenarios.api.router import build_router as build_scenarios
    router.include_router(build_scenarios(runtime))
    from ..modules.resources.api.router import build_router as build_resources
    router.include_router(build_resources(runtime))
    from ..modules.resource_library.api.router import build_router as build_resource_library
    router.include_router(build_resource_library(runtime))
    from ..modules.scene_assets.api.composition import build_router as build_scene_assets
    router.include_router(build_scene_assets(runtime))
    from ..modules.projects.api.router import build_router as build_projects
    router.include_router(build_projects(runtime))
    from ..modules.requirements.api.router import build_router as build_requirements
    router.include_router(build_requirements(runtime))
    from ..modules.tasks.api.router import build_router as build_tasks
    router.include_router(build_tasks(runtime))
    from ..modules.evaluation.api.router import build_router as build_evaluation
    router.include_router(build_evaluation(runtime))
    from ..modules.system.api.router import build_router as build_system
    router.include_router(build_system(runtime))
    from ..modules.agent_memory.api.router import build_router as build_agent_memory
    router.include_router(build_agent_memory(runtime))
    return router
