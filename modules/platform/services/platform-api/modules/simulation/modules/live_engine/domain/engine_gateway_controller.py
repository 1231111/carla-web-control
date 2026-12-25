"""Read-only management endpoint; execution remains outside R01's scope."""
from fastapi import APIRouter, HTTPException

from modules.simulation.modules.live_engine.domain.engine_gateway import EngineGatewayError, gateway_client


def create_engine_gateway_router(envelope, *, client=None):
    gateway = client if client is not None else gateway_client
    router = APIRouter(prefix="/api/v1/engine", tags=["engine gateway"])

    @router.get("/gateway")
    async def observe_gateway():
        try:
            return envelope(await gateway.observe())
        except EngineGatewayError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None

    return router
