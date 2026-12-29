"""The only facade boundary that accepts the host runtime, once at assembly."""
from modules.platform.modules.scenarios.api.catalog_port import ScenarioReadPort, OfficialSceneReadPort
from modules.platform.modules.scenarios.api.official import OfficialScenes
from modules.platform.modules.resource_library.api.catalog_port import ResourceReadPort, ActorAssetReadPort
from starlette.concurrency import run_in_threadpool

from ..application.catalog import SceneAssetCatalog
from .router import build_catalog_router
from .native_map_geometry import build_native_map_router


def providers_from_runtime(runtime):
    # Existing callbacks remain bound to their owners; no writable tables leave this factory.
    official = OfficialScenes(runtime.management_store.base_dir / "exam" / "official-scenes")
    registry = runtime._actor_asset_registry
    return {
        "scenario": ScenarioReadPort(runtime.list_scenarios, runtime.list_scenario_versions,
                                     runtime.get_scenario_version),
        "official-scene": OfficialSceneReadPort(official.list, official.get),
        "resource": ResourceReadPort(runtime.list_resources, runtime.get_resource),
        "actor-asset": ActorAssetReadPort(registry.list, registry.get, registry.public),
    }


def build_router(runtime):
    catalog = SceneAssetCatalog(providers_from_runtime(runtime))
    principal_reader, users = runtime.principal_from_request, runtime.users
    async def principal(request):
        return await run_in_threadpool(principal_reader, request, users)
    router = build_catalog_router(catalog, principal)
    router.include_router(build_native_map_router(runtime.gateway_client.native_map_geometry, principal))
    return router
